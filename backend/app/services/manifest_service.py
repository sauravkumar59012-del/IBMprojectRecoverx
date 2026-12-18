"""
RECOVERX — Manifest service.

Creates, imports, validates and loads trusted reference manifests.

A manifest is a JSON file mapping relative_path → {size_bytes, modified_at,
sha256 (optional)}.  The manifest file itself is hashed (SHA-256) and the
digest stored in the database, so tampering can be detected on load.

Manifest format (JSON):
{
  "created_at": "2026-12-17T10:00:00+00:00",
  "source_id": "uuid",
  "entries": [
    {
      "relative_path": "docs/report.txt",
      "size_bytes": 1234,
      "modified_at": "2026-12-17T09:00:00+00:00",
      "sha256": "abc123..."          // optional — absent means UNKNOWN
    }
  ]
}
"""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import uuid
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.connectors.base import BackupItemData, Capability, ConnectorError
from app.core.hashing import hash_file
from app.core.path_safety import PathSafetyError, assert_no_symlink_escape, resolve_safe
from app.models.orm import BackupItem, Manifest, Scan, Source
from app.schemas.manifest import ManifestEntry
from app.services.audit_service import AuditEventType, record_event
from app.services.source_service import get_connector

MANIFEST_SCHEMA_VERSION = "1"


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
    result: dict = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key detected: '{key}'")
        result[key] = value
    return result


def _load_and_verify_manifest(manifest: Manifest) -> dict:
    """
    Load a manifest from disk and verify its self-digest.

    Raises:
        HTTPException 422: If the manifest file is missing or its digest
                           does not match (tampered).
        HTTPException 422: If the JSON is malformed.
    """
    file_path = Path(manifest.file_path)
    if not file_path.exists():
        raise HTTPException(
            status_code=422,
            detail=f"Manifest file missing from disk: '{file_path.name}'"
        )

    current_digest = hash_file(file_path)
    if current_digest != manifest.self_digest:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Manifest integrity check failed for '{manifest.name}': "
                f"file has been modified since it was created. "
                f"Expected digest {manifest.self_digest[:8]}…, "
                f"got {current_digest[:8]}…"
            )
        )

    try:
        with file_path.open("r", encoding="utf-8") as fh:
            data = json.load(fh, object_pairs_hook=_reject_duplicate_keys)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Manifest JSON is invalid or malformed: {exc}"
        ) from exc
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Manifest file contains non-UTF-8 bytes: {exc}"
        ) from exc

    if not isinstance(data, dict):
        raise HTTPException(status_code=422, detail="Manifest root JSON value must be an object.")

    return data


def get_manifest_entries(manifest: Manifest) -> list[ManifestEntry]:
    """Load and parse manifest entries, verifying self-digest first."""
    data = _load_and_verify_manifest(manifest)
    entries_raw = data.get("entries", [])
    if not isinstance(entries_raw, list):
        raise HTTPException(status_code=422, detail="Manifest 'entries' field must be a list.")

    entries: list[ManifestEntry] = []
    for raw in entries_raw:
        try:
            entry = ManifestEntry(**raw)
        except Exception as exc:
            raise HTTPException(
                status_code=422,
                detail=f"Invalid manifest entry: {exc}"
            ) from exc
        entries.append(entry)

    return entries


def create_manifest_from_scan(
    db: Session,
    source: Source,
    scan_id: str,
    name: str,
) -> Manifest:
    """
    Create a trusted reference manifest from an existing complete scan.

    Hashes every discovered file, writes the manifest JSON, hashes the
    manifest file itself, and stores the self-digest.
    """
    settings = get_settings()
    scan = db.query(Scan).filter(Scan.id == scan_id, Scan.source_id == source.id).first()
    if not scan:
        raise HTTPException(status_code=404, detail=f"Scan '{scan_id}' not found for this source.")
    if scan.status != "COMPLETE":
        raise HTTPException(status_code=422, detail="Scan must be COMPLETE to create a manifest.")

    items = db.query(BackupItem).filter(BackupItem.scan_id == scan_id).all()

    settings.ensure_dirs()
    entries = []
    if source.provider == "local":
        source_root = Path(source.root_path).resolve()
        for item in items:
            sha256: str | None = None
            try:
                abs_path = resolve_safe(source_root / item.relative_path, source_root)
                if abs_path.is_symlink():
                    assert_no_symlink_escape(abs_path, source_root)
                sha256 = hash_file(abs_path)
            except (PathSafetyError, FileNotFoundError, IsADirectoryError, OSError):
                sha256 = None  # file disappeared or unsafe; mark as no hash

            entries.append({
                "relative_path": item.relative_path,
                "size_bytes": item.size_bytes,
                "modified_at": item.modified_at,
                "sha256": sha256,
            })
    else:
        connector = get_connector(source)
        with tempfile.TemporaryDirectory(dir=settings.test_runs_dir) as tmp_dir:
            tmp_root = Path(tmp_dir)
            for item in items:
                sha256 = None
                if (
                    getattr(item, "content_available", 1)
                    and Capability.DOWNLOAD in connector.capabilities
                    and item.size_bytes <= settings.max_file_size_bytes
                ):
                    try:
                        mod_dt = (
                            datetime.fromisoformat(item.modified_at)
                            if item.modified_at
                            else datetime.now(UTC)
                        )
                    except ValueError:
                        mod_dt = datetime.now(UTC)
                    try:
                        dest_path = connector.download_to_test_area(
                            BackupItemData(
                                source_id=source.id,
                                provider=source.provider,
                                item_id=item.item_id,
                                relative_path=item.relative_path,
                                size_bytes=item.size_bytes,
                                modified_at=mod_dt,
                                version_id=item.version_id,
                                content_available=True,
                            ),
                            tmp_root,
                        )
                        sha256 = hash_file(dest_path)
                        dest_path.unlink(missing_ok=True)
                    except (ConnectorError, OSError):
                        sha256 = None

                entries.append({
                    "relative_path": item.relative_path,
                    "size_bytes": item.size_bytes,
                    "modified_at": item.modified_at,
                    "sha256": sha256,
                })

    now = datetime.now(UTC).isoformat()
    manifest_data = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "created_at": now,
        "source_id": source.id,
        "entries": entries,
    }

    # Write to manifests dir
    settings.ensure_dirs()
    manifest_id = str(uuid.uuid4())
    file_path = settings.manifests_dir / f"{manifest_id}.json"
    with file_path.open("w", encoding="utf-8") as fh:
        json.dump(manifest_data, fh, indent=2, default=str)

    # Hash the manifest file itself
    self_digest = hash_file(file_path)

    manifest = Manifest(
        id=manifest_id,
        source_id=source.id,
        name=name,
        file_path=str(file_path),
        self_digest=self_digest,
        created_at=now,
        entry_count=len(entries),
    )
    db.add(manifest)
    db.commit()
    db.refresh(manifest)

    record_event(
        db,
        AuditEventType.MANIFEST_CREATED,
        f"Manifest '{name}' created for source '{source.name}' with {len(entries)} entries.",
        source_id=source.id,
    )

    return manifest


def import_manifest(
    db: Session,
    source: Source,
    name: str,
    file_path: str | None = None,
    entries_input: list[ManifestEntry] | None = None,
) -> Manifest:
    """
    Import a trusted reference manifest either from a JSON file strictly inside
    the registered source root or from validated inline entries.
    """
    settings = get_settings()
    parsed_entries: list[ManifestEntry] = []

    if file_path is not None:
        source_root = Path(source.root_path).resolve()
        try:
            safe_file = resolve_safe(Path(file_path), source_root)
            assert_no_symlink_escape(safe_file, source_root)
        except PathSafetyError as exc:
            raise HTTPException(
                status_code=422,
                detail="Manifest file path must be inside the registered source root.",
            ) from exc

        if not safe_file.exists() or not safe_file.is_file():
            raise HTTPException(status_code=422, detail="Manifest file does not exist.")

        if safe_file.stat().st_size > 10 * 1024 * 1024:
            raise HTTPException(status_code=422, detail="Manifest file exceeds 10 MiB limit.")

        try:
            with safe_file.open("r", encoding="utf-8") as fh:
                raw_data = json.load(fh, object_pairs_hook=_reject_duplicate_keys)
        except (ValueError, UnicodeDecodeError) as exc:
            raise HTTPException(
                status_code=422,
                detail=f"Manifest JSON is invalid or malformed: {exc}",
            ) from exc

        if not isinstance(raw_data, dict) or not isinstance(raw_data.get("entries"), list):
            raise HTTPException(
                status_code=422,
                detail="Manifest must be a JSON object with an 'entries' list.",
            )

        for raw in raw_data["entries"]:
            try:
                parsed_entries.append(ManifestEntry(**raw))
            except Exception as exc:
                raise HTTPException(
                    status_code=422, detail=f"Invalid manifest entry: {exc}"
                ) from exc
    elif entries_input is not None:
        parsed_entries = list(entries_input)
    else:
        raise HTTPException(status_code=422, detail="Either file_path or entries must be provided.")

    seen_paths: set[str] = set()
    serialized_entries: list[dict] = []
    for entry in parsed_entries:
        if entry.relative_path in seen_paths:
            raise HTTPException(
                status_code=422,
                detail=f"Duplicate entry path in manifest: '{entry.relative_path}'",
            )
        seen_paths.add(entry.relative_path)
        serialized_entries.append(entry.model_dump())

    now = datetime.now(UTC).isoformat()
    manifest_data = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "created_at": now,
        "source_id": source.id,
        "entries": serialized_entries,
    }

    settings.ensure_dirs()
    manifest_id = str(uuid.uuid4())
    dest_path = settings.manifests_dir / f"{manifest_id}.json"
    with dest_path.open("w", encoding="utf-8") as fh:
        json.dump(manifest_data, fh, indent=2, default=str)

    self_digest = hash_file(dest_path)
    manifest = Manifest(
        id=manifest_id,
        source_id=source.id,
        name=name,
        file_path=str(dest_path),
        self_digest=self_digest,
        created_at=now,
        entry_count=len(serialized_entries),
    )
    db.add(manifest)
    db.commit()
    db.refresh(manifest)

    record_event(
        db,
        AuditEventType.MANIFEST_CREATED,
        (
            f"Manifest '{name}' imported for source '{source.name}' "
            f"with {len(serialized_entries)} entries."
        ),
        source_id=source.id,
    )
    return manifest


def delete_manifest(db: Session, manifest: Manifest) -> None:
    """Delete a manifest DB record and its managed file inside manifests_dir."""
    settings = get_settings()
    try:
        managed_path = resolve_safe(Path(manifest.file_path), settings.manifests_dir)
        if managed_path.exists() and managed_path.is_file():
            managed_path.unlink(missing_ok=True)
    except PathSafetyError:
        pass
    db.delete(manifest)
    db.commit()


def get_manifest_or_404(db: Session, manifest_id: str) -> Manifest:
    manifest = db.query(Manifest).filter(Manifest.id == manifest_id).first()
    if not manifest:
        raise HTTPException(status_code=404, detail=f"Manifest '{manifest_id}' not found.")
    return manifest


def list_manifests(db: Session, source_id: str | None = None) -> list[Manifest]:
    query = db.query(Manifest)
    if source_id:
        query = query.filter(Manifest.source_id == source_id)
    return query.order_by(Manifest.created_at.desc()).all()
