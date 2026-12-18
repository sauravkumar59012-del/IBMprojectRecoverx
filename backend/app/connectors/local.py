"""
RECOVERX — LocalFolderConnector.

Implements backup source discovery and file copy for local filesystem paths
(local folder or mounted USB/removable drive).

Security guarantees:
- validate_config verifies the registered root_path exists and is a directory.
- list_items skips symlinks that resolve outside the allowed root.
- copy_to_test_area resolves both source and destination paths, asserts each
  stays inside its respective root, and never follows symlinks outside the
  allowed root.
- File size is NOT checked here — the service layer checks MAX_FILE_SIZE_BYTES
  before calling copy_to_test_area.
"""
from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path

from app.connectors.base import (
    BackupConnector,
    BackupItemData,
    Capability,
    ConnectorError,
    ItemNotFoundError,
)
from app.core.filename_sanitize import sanitize_filename
from app.core.path_safety import PathSafetyError, assert_no_symlink_escape, resolve_safe


class LocalFolderConnector(BackupConnector):
    """
    Connector for a local folder or mounted removable drive.

    Args:
        source_id: UUID of the registered source.
        root_path: Absolute path to the registered backup root directory.
                   This path has already been validated and stored server-side;
                   it is NEVER taken directly from client input at call time.
    """

    def __init__(self, source_id: str, root_path: str | Path) -> None:
        self.source_id = source_id
        self.root_path = Path(root_path).resolve()

    @property
    def capabilities(self) -> frozenset[Capability]:
        return frozenset({
            Capability.LIST_ITEMS,
            Capability.GET_METADATA,
            Capability.COPY,
        })

    def validate_config(self) -> None:
        """Verify the root_path exists and is a directory."""
        if not self.root_path.exists():
            raise ValueError(
                f"Source root path does not exist: '{self.root_path}'"
            )
        if not self.root_path.is_dir():
            raise ValueError(
                f"Source root path is not a directory: '{self.root_path}'"
            )

    def list_items(self) -> list[BackupItemData]:
        """
        Walk the source root and return all regular files.

        Skips:
        - Directories (not items)
        - Symlinks that resolve outside the allowed root
        - Paths that fail the safety check for any reason
        """
        items: list[BackupItemData] = []
        try:
            all_paths = list(self.root_path.rglob("*"))
        except (PermissionError, OSError) as exc:
            raise ConnectorError(f"Cannot list source root: {exc}") from exc

        for path in all_paths:
            if not path.is_file():
                continue

            # Skip symlinks pointing outside the root
            if path.is_symlink():
                try:
                    assert_no_symlink_escape(path, self.root_path)
                except PathSafetyError:
                    continue  # silently skip escaping symlinks

            try:
                stat = path.stat()
            except (PermissionError, OSError):
                continue  # skip unreadable files

            # Compute forward-slash relative path (cross-platform)
            try:
                relative = path.relative_to(self.root_path)
            except ValueError:
                continue

            relative_path = relative.as_posix()
            modified_at = datetime.fromtimestamp(stat.st_mtime, tz=UTC)

            items.append(BackupItemData(
                source_id=self.source_id,
                provider="local",
                item_id=relative_path,
                relative_path=relative_path,
                size_bytes=stat.st_size,
                modified_at=modified_at,
                version_id=None,
                content_available=True,
            ))

        return items

    def get_item_metadata(self, item_id: str) -> BackupItemData:
        """
        Return current metadata for a single item identified by its relative path.

        Raises:
            ItemNotFoundError: If the file no longer exists.
            ConnectorError: On permission error or symlink escape.
        """
        # item_id for local connector is the relative_path (forward-slash).
        # Join using pathlib (handles cross-platform separators) then safe-resolve.
        try:
            abs_path = resolve_safe(self.root_path / item_id, self.root_path)
        except PathSafetyError as exc:
            raise ConnectorError(str(exc)) from exc

        if not abs_path.exists():
            raise ItemNotFoundError(f"Item no longer exists: '{item_id}'")

        if abs_path.is_symlink():
            try:
                assert_no_symlink_escape(abs_path, self.root_path)
            except PathSafetyError as exc:
                raise ConnectorError(str(exc)) from exc

        try:
            stat = abs_path.stat()
        except (PermissionError, OSError) as exc:
            raise ConnectorError(f"Cannot stat '{item_id}': {exc}") from exc

        relative_path = abs_path.relative_to(self.root_path).as_posix()
        modified_at = datetime.fromtimestamp(stat.st_mtime, tz=UTC)

        return BackupItemData(
            source_id=self.source_id,
            provider="local",
            item_id=relative_path,
            relative_path=relative_path,
            size_bytes=stat.st_size,
            modified_at=modified_at,
            version_id=None,
            content_available=True,
        )

    def copy_to_test_area(self, item: BackupItemData, dest_dir: Path) -> Path:
        """
        Copy a backup item into the isolated test directory.

        Security checks performed (in order):
        1. Source path is resolved and asserted inside self.root_path.
        2. Source path is not a symlink escaping the root.
        3. Destination path is resolved and asserted inside dest_dir.
        4. Destination file must not already exist (no overwrite).

        Note: File-size limit is checked by the service layer BEFORE this
        method is called.  This method does not re-check to avoid TOCTOU.

        Args:
            item: The BackupItemData describing the file to copy.
            dest_dir: The unique test directory for this drill (UUID-named).

        Returns:
            The absolute Path of the copied file inside dest_dir.

        Raises:
            ConnectorError: On any safety violation or OS error.
        """
        # ── Resolve and validate source ───────────────────────────────────────
        source_candidate = self.root_path / item.relative_path
        try:
            source_abs = resolve_safe(source_candidate, self.root_path)
        except PathSafetyError as exc:
            raise ConnectorError(f"Source path safety violation: {exc}") from exc

        if not source_abs.exists():
            raise ConnectorError(f"Source file no longer exists: '{source_abs}'")

        if source_abs.is_symlink():
            try:
                assert_no_symlink_escape(source_abs, self.root_path)
            except PathSafetyError as exc:
                raise ConnectorError(f"Symlink escape attempt: {exc}") from exc

        # ── Build and validate destination ────────────────────────────────────
        # Preserve the relative directory structure inside the test directory,
        # sanitizing each path component for cross-platform safety (Windows
        # reserved names, control chars, etc.).
        safe_parts = [
            sanitize_filename(part)
            for part in Path(item.relative_path).as_posix().split("/")
            if part and part != "."
        ]
        if not safe_parts or any(p == ".." for p in safe_parts):
            raise ConnectorError(f"Unsafe relative path: '{item.relative_path}'")
        dest_abs = dest_dir.joinpath(*safe_parts)
        try:
            # dest_dir must already exist (created by drill service with uuid)
            dest_resolved = resolve_safe(dest_abs, dest_dir)
        except PathSafetyError as exc:
            raise ConnectorError(f"Destination path safety violation: {exc}") from exc

        # Create parent directories inside the test dir
        dest_resolved.parent.mkdir(parents=True, exist_ok=True)

        # Never overwrite an existing file
        if dest_resolved.exists():
            raise ConnectorError(
                f"Destination file already exists (overwrite not allowed): '{dest_resolved}'"
            )

        # ── Copy the file ─────────────────────────────────────────────────────
        try:
            shutil.copy2(str(source_abs), str(dest_resolved))
        except (PermissionError, OSError) as exc:
            raise ConnectorError(f"Copy failed for '{item.relative_path}': {exc}") from exc

        return dest_resolved
