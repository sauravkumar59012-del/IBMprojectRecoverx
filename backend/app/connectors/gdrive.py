"""Read-only Google Drive connector implementing BackupConnector."""

from __future__ import annotations

import logging
import random
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.config import get_settings
from app.connectors.base import (
    BackupConnector,
    BackupItemData,
    Capability,
    ConnectorError,
    ItemNotFoundError,
    PermissionDeniedError,
    RateLimitError,
    TokenExpiredError,
    UnsupportedItemError,
    VersionInfo,
)
from app.core.filename_sanitize import sanitize_filename
from app.core.hashing import CHUNK_SIZE
from app.core.path_safety import PathSafetyError, resolve_safe
from app.services.gdrive_oauth_service import get_valid_access_token

logger = logging.getLogger(__name__)

DRIVE_API_BASE = "https://www.googleapis.com/drive/v3"
GOOGLE_FOLDER_MIME = "application/vnd.google-apps.folder"
GOOGLE_WORKSPACE_MIME_PREFIX = "application/vnd.google-apps."

_DEFAULT_TIMEOUT = httpx.Timeout(120.0, connect=30.0)
_MAX_RETRIES = 5
_MAX_BACKOFF_SECONDS = 60.0
_SAFE_DRIVE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,256}$")


def validate_drive_id(value: str, label: str = "folder_id") -> str:
    """Validate that a Google Drive file/folder ID contains safe characters only."""
    cleaned = value.strip()
    if not cleaned or not _SAFE_DRIVE_ID_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid Google Drive {label}: must match [A-Za-z0-9_-]{{1,256}}")
    return cleaned


def parse_gdrive_root_path(root_path: str) -> str:
    """Extract the Drive folder ID ('root' or explicit folder ID) from Source.root_path."""
    cleaned = (root_path or "").strip()
    if cleaned in ("", "gdrive://", "gdrive://root"):
        return "root"
    prefix = "gdrive://folder/"
    if cleaned.startswith(prefix):
        folder_id = cleaned[len(prefix) :].strip("/")
        return validate_drive_id(folder_id, label="folder_id")
    raise ValueError(
        "Google Drive source root_path must be 'gdrive://root' or 'gdrive://folder/<folder_id>'"
    )


def format_gdrive_root_path(folder_id: str | None) -> str:
    """Format a normalized gdrive:// URI for Source.root_path."""
    if not folder_id or folder_id.strip() in ("", "root"):
        return "gdrive://root"
    validated = validate_drive_id(folder_id, label="folder_id")
    return f"gdrive://folder/{validated}"


def _parse_rfc3339(raw: str | None) -> datetime:
    if not raw:
        return datetime.now(UTC)
    normalized = raw.replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _is_google_workspace_native(mime_type: str | None) -> bool:
    return bool(
        mime_type
        and mime_type.startswith(GOOGLE_WORKSPACE_MIME_PREFIX)
        and mime_type != GOOGLE_FOLDER_MIME
    )


def _sanitize_rel_path(segments: list[str]) -> str:
    safe_segments = [sanitize_filename(seg) for seg in segments if seg]
    if not safe_segments:
        safe_segments = ["untitled_item"]
    return "/".join(safe_segments)


class GoogleDriveConnector(BackupConnector):
    """Read-only connector for Google Drive via Drive v3 REST API."""

    def __init__(
        self,
        source_id: str,
        root_path: str = "gdrive://root",
        *,
        token_provider: Callable[[bool], str] | None = None,
        http_client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        max_file_size_bytes: int | None = None,
    ) -> None:
        self._source_id = source_id
        self._root_path = root_path or "gdrive://root"
        self._folder_id = parse_gdrive_root_path(self._root_path)
        self._token_provider = token_provider or (
            lambda force_refresh: get_valid_access_token(
                force_refresh=force_refresh,
                http_client=self._http_client,
            )
        )
        self._http_client = http_client
        self._sleep = sleep_fn
        self._max_file_size_bytes = (
            max_file_size_bytes
            if max_file_size_bytes is not None
            else get_settings().max_file_size_bytes
        )

    @property
    def capabilities(self) -> frozenset[Capability]:
        return frozenset(
            {
                Capability.LIST_ITEMS,
                Capability.GET_METADATA,
                Capability.DOWNLOAD,
                Capability.GET_VERSIONS,
            }
        )

    def _client(self) -> tuple[httpx.Client, bool]:
        if self._http_client is not None:
            return self._http_client, False
        return httpx.Client(timeout=_DEFAULT_TIMEOUT), True

    @staticmethod
    def _is_retryable_rate_limit(resp: httpx.Response) -> bool:
        if resp.status_code == 429:
            return True
        if resp.status_code == 403:
            try:
                err = resp.json().get("error") or {}
                for detail in err.get("errors") or []:
                    if detail.get("reason") in (
                        "rateLimitExceeded",
                        "userRateLimitExceeded",
                        "quotaExceeded",
                    ):
                        return True
            except Exception:
                return False
        return False

    def _retry_delay(self, resp: httpx.Response | None, attempt: int) -> float:
        if resp is not None:
            retry_after = resp.headers.get("Retry-After")
            if retry_after:
                try:
                    return min(float(retry_after), _MAX_BACKOFF_SECONDS)
                except ValueError:
                    pass
        base = min(float(2**attempt), _MAX_BACKOFF_SECONDS)
        jitter = random.uniform(0.0, 0.5)  # noqa: S311
        return min(base + jitter, _MAX_BACKOFF_SECONDS)

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, str] | None = None,
    ) -> httpx.Response:
        client, owns_client = self._client()
        refreshed_once = False
        try:
            for attempt in range(_MAX_RETRIES + 1):
                token = self._token_provider(refreshed_once)
                try:
                    resp = client.request(
                        method,
                        url,
                        params=params,
                        headers={"Authorization": f"Bearer {token}"},
                    )
                except httpx.TimeoutException as exc:
                    if attempt < _MAX_RETRIES:
                        self._sleep(self._retry_delay(None, attempt))
                        continue
                    raise ConnectorError(f"Google Drive request timed out: {exc}") from exc
                except httpx.RequestError as exc:
                    if attempt < _MAX_RETRIES:
                        self._sleep(self._retry_delay(None, attempt))
                        continue
                    raise ConnectorError(f"Google Drive network error: {exc}") from exc

                if resp.status_code == 401 and not refreshed_once:
                    refreshed_once = True
                    continue
                if resp.status_code == 401:
                    raise TokenExpiredError(
                        "Google Drive access token rejected or revoked. Please reconnect."
                    )

                if self._is_retryable_rate_limit(resp) or resp.status_code >= 500:
                    if attempt < _MAX_RETRIES:
                        self._sleep(self._retry_delay(resp, attempt))
                        continue
                    if self._is_retryable_rate_limit(resp):
                        raise RateLimitError("Google Drive API rate limit exceeded after retries.")
                    raise ConnectorError(
                        f"Google Drive API temporary error (HTTP {resp.status_code})."
                    )

                if resp.status_code == 403:
                    raise PermissionDeniedError(
                        "Google Drive permission denied for the requested resource."
                    )
                if resp.status_code == 404:
                    raise ItemNotFoundError("Requested Google Drive file or folder was not found.")
                if resp.status_code >= 400:
                    raise ConnectorError(
                        f"Google Drive API request failed with HTTP {resp.status_code}."
                    )
                return resp

            raise ConnectorError("Google Drive API request failed after maximum retries.")
        finally:
            if owns_client:
                client.close()

    def validate_config(self) -> None:
        """Verify valid Google Drive OAuth credentials and configured root/folder."""
        try:
            self._token_provider(False)
        except TokenExpiredError as exc:
            raise ValueError(str(exc)) from exc

        if self._folder_id == "root":
            resp = self._request(
                "GET",
                f"{DRIVE_API_BASE}/about",
                params={"fields": "user(emailAddress)"},
            )
            if resp.status_code != 200:
                raise ValueError("Unable to verify Google Drive connection.")
            return

        resp = self._request(
            "GET",
            f"{DRIVE_API_BASE}/files/{self._folder_id}",
            params={
                "fields": "id,name,mimeType,trashed",
                "supportsAllDrives": "true",
            },
        )
        meta = resp.json()
        if meta.get("trashed"):
            raise ValueError("Selected Google Drive folder is in Trash.")
        if meta.get("mimeType") != GOOGLE_FOLDER_MIME:
            raise ValueError("Selected Google Drive ID is not a folder.")

    def _to_backup_item(self, meta: dict[str, Any], relative_path: str) -> BackupItemData:
        mime_type = str(meta.get("mimeType") or "")
        is_native_doc = _is_google_workspace_native(mime_type)
        raw_size = meta.get("size")
        size_bytes = 0 if (is_native_doc or raw_size is None) else int(raw_size)
        version_id = meta.get("headRevisionId") or meta.get("version")
        return BackupItemData(
            source_id=self._source_id,
            provider="gdrive",
            item_id=str(meta["id"]),
            relative_path=relative_path,
            size_bytes=size_bytes,
            modified_at=_parse_rfc3339(meta.get("modifiedTime")),
            version_id=str(version_id) if version_id is not None else None,
            content_available=not is_native_doc,
        )

    def _build_relative_path(
        self,
        file_meta: dict[str, Any],
        folders_by_id: dict[str, dict[str, Any]],
    ) -> str | None:
        """Reconstruct relative forward-slash path under self._folder_id.

        Returns None when self._folder_id != 'root' and the item is not inside
        the configured folder subtree.
        """
        segments = [str(file_meta.get("name") or file_meta["id"])]
        parents: list[str] = list(file_meta.get("parents") or [])
        seen: set[str] = set()
        found_target_root = self._folder_id == "root"

        while parents:
            parent_id = parents[0]
            if parent_id == self._folder_id:
                found_target_root = True
                break
            if parent_id in seen:
                break
            seen.add(parent_id)
            folder = folders_by_id.get(parent_id)
            if folder is None:
                break
            segments.append(str(folder.get("name") or parent_id))
            parents = list(folder.get("parents") or [])

        if not found_target_root:
            return None

        segments.reverse()
        return _sanitize_rel_path(segments)

    def list_items(
        self,
        resume_cursor: str | None = None,
        checkpoint_cb: Callable[[str | None], None] | None = None,
    ) -> list[BackupItemData]:
        """Paginate through Google Drive files with optional resumable cursor checkpoints."""
        raw_entries: list[dict[str, Any]] = []
        folders_by_id: dict[str, dict[str, Any]] = {}
        page_token: str | None = resume_cursor

        while True:
            params: dict[str, str] = {
                "q": "trashed = false",
                "pageSize": "1000",
                "fields": (
                    "nextPageToken,"
                    "files(id,name,mimeType,size,modifiedTime,headRevisionId,version,parents,trashed)"
                ),
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
            if page_token:
                params["pageToken"] = page_token

            resp = self._request("GET", f"{DRIVE_API_BASE}/files", params=params)
            payload = resp.json()

            for entry in payload.get("files") or []:
                if entry.get("trashed"):
                    continue
                if entry.get("mimeType") == GOOGLE_FOLDER_MIME:
                    folders_by_id[str(entry["id"])] = entry
                else:
                    raw_entries.append(entry)

            next_token = payload.get("nextPageToken")
            if checkpoint_cb is not None:
                checkpoint_cb(next_token)

            if not next_token:
                break
            page_token = str(next_token)

        items: list[BackupItemData] = []
        used_paths: set[str] = set()
        for entry in raw_entries:
            rel_path = self._build_relative_path(entry, folders_by_id)
            if rel_path is None:
                continue
            # Disambiguate duplicate Drive filenames within the same folder using short ID suffix.
            if rel_path in used_paths:
                file_id = str(entry["id"])
                p = Path(rel_path)
                disambiguated = f"{p.stem}__{file_id[:8]}{p.suffix}"
                rel_path = (
                    f"{p.parent.as_posix()}/{disambiguated}"
                    if p.parent.as_posix() != "."
                    else disambiguated
                )
            used_paths.add(rel_path)
            items.append(self._to_backup_item(entry, rel_path))

        items.sort(key=lambda it: it.relative_path)
        return items

    def get_item_metadata(self, item_id: str) -> BackupItemData:
        """Fetch live metadata for a single Google Drive file ID."""
        clean_id = validate_drive_id(item_id, label="item_id")
        resp = self._request(
            "GET",
            f"{DRIVE_API_BASE}/files/{clean_id}",
            params={
                "fields": "id,name,mimeType,size,modifiedTime,headRevisionId,version,trashed",
                "supportsAllDrives": "true",
            },
        )
        meta = resp.json()
        if meta.get("trashed"):
            raise ItemNotFoundError(f"Google Drive item '{clean_id}' is in Trash.")
        rel_path = sanitize_filename(str(meta.get("name") or clean_id))
        return self._to_backup_item(meta, rel_path)

    def get_versions(self, item_id: str) -> list[VersionInfo]:
        """List revisions for a Google Drive file via /files/{id}/revisions."""
        clean_id = validate_drive_id(item_id, label="item_id")
        resp = self._request(
            "GET",
            f"{DRIVE_API_BASE}/files/{clean_id}/revisions",
            params={"fields": "revisions(id,modifiedTime,size)"},
        )
        versions: list[VersionInfo] = []
        for rev in resp.json().get("revisions") or []:
            versions.append(
                VersionInfo(
                    version_id=str(rev["id"]),
                    modified_at=_parse_rfc3339(rev.get("modifiedTime")),
                    size_bytes=int(rev.get("size") or 0),
                )
            )
        return versions

    def download_to_test_area(self, item: BackupItemData, dest_dir: Path) -> Path:
        """Stream-download *item* into isolated *dest_dir* with safety & size checks."""
        if not item.content_available:
            raise UnsupportedItemError(
                f"Item '{item.relative_path}' is a native Google Workspace document and "
                "cannot be verified via raw binary SHA-256 download."
            )

        clean_id = validate_drive_id(item.item_id, label="item_id")
        segments = [seg for seg in item.relative_path.replace("\\", "/").split("/") if seg]
        safe_rel = _sanitize_rel_path(segments)

        dest_root = dest_dir.resolve()
        try:
            dest_path = resolve_safe(dest_root / safe_rel, dest_root)
        except PathSafetyError as exc:
            raise ConnectorError(f"Unsafe destination path for Drive item: {exc}") from exc

        dest_path.parent.mkdir(parents=True, exist_ok=True)
        part_path = dest_path.with_name(f".{dest_path.name}.part")

        client, owns_client = self._client()
        refreshed_once = False
        try:
            for attempt in range(_MAX_RETRIES + 1):
                token = self._token_provider(refreshed_once)
                try:
                    with client.stream(
                        "GET",
                        f"{DRIVE_API_BASE}/files/{clean_id}",
                        params={"alt": "media", "supportsAllDrives": "true"},
                        headers={"Authorization": f"Bearer {token}"},
                    ) as resp:
                        if resp.status_code == 401 and not refreshed_once:
                            refreshed_once = True
                            continue
                        if resp.status_code == 401:
                            raise TokenExpiredError(
                                "Google Drive access token rejected during download."
                            )
                        if self._is_retryable_rate_limit(resp) or resp.status_code >= 500:
                            if attempt < _MAX_RETRIES:
                                self._sleep(self._retry_delay(resp, attempt))
                                continue
                            if self._is_retryable_rate_limit(resp):
                                raise RateLimitError(
                                    "Google Drive download rate limit exceeded after retries."
                                )
                            raise ConnectorError(
                                f"Google Drive download failed (HTTP {resp.status_code})."
                            )
                        if resp.status_code == 403:
                            raise PermissionDeniedError(
                                "Permission denied downloading Google Drive file."
                            )
                        if resp.status_code == 404:
                            raise ItemNotFoundError(
                                f"Google Drive file '{safe_rel}' no longer exists."
                            )
                        if resp.status_code >= 400:
                            raise ConnectorError(
                                f"Google Drive download failed with HTTP {resp.status_code}."
                            )

                        total_bytes = 0
                        with part_path.open("wb") as handle:
                            for chunk in resp.iter_bytes(chunk_size=CHUNK_SIZE):
                                if not chunk:
                                    continue
                                total_bytes += len(chunk)
                                if (
                                    self._max_file_size_bytes > 0
                                    and total_bytes > self._max_file_size_bytes
                                ):
                                    raise ConnectorError(
                                        f"File exceeds maximum allowed size "
                                        f"({self._max_file_size_bytes} bytes)."
                                    )
                                handle.write(chunk)

                        part_path.replace(dest_path)
                        return dest_path
                except (httpx.TimeoutException, httpx.RequestError) as exc:
                    if part_path.exists():
                        part_path.unlink(missing_ok=True)
                    if attempt < _MAX_RETRIES:
                        self._sleep(self._retry_delay(None, attempt))
                        continue
                    raise ConnectorError(f"Google Drive download network error: {exc}") from exc
                except Exception:
                    if part_path.exists():
                        part_path.unlink(missing_ok=True)
                    raise

            raise ConnectorError("Google Drive download failed after maximum retries.")
        finally:
            if owns_client:
                client.close()
