"""
RECOVERX — Drill service.

Orchestrates a complete recovery drill:
  1. Create the drill record and an isolated UUID test directory atomically.
  2. For each selected BackupItem:
     a. stat() the source file and reject if size > MAX_FILE_SIZE_BYTES.
     b. Record pre-copy size and mtime.
     c. copy_to_test_area via LocalFolderConnector.
     d. Record post-copy size and mtime — if changed, mark ERROR/changed-during-test.
     e. Hash the restored file (SHA-256, 64 KiB chunks).
     f. Compare against trusted reference hash from manifest if available.
     g. Assign PASS / FAIL / UNKNOWN / ERROR status.
  3. Update aggregate counters on the Drill record.
  4. Write the drill results to the Report table.
  5. Emit audit events.

Security:
- UUID test directory created with os.makedirs(exist_ok=False) — collision guard.
- file-size limit checked BEFORE copy (stat, not mid-stream).
- No overwrite of existing files.
- Cleanup removes only files inside the UUID test directory.
"""
from __future__ import annotations

import os
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import get_settings
from app.connectors.base import (
    BackupItemData,
    Capability,
    ConnectorError,
    UnsupportedItemError,
)
from app.core.hashing import hash_file
from app.core.path_safety import PathSafetyError, redact_managed_path, resolve_safe
from app.models.orm import BackupItem, Drill, DrillItem, Manifest, Report, Source
from app.schemas.common import ItemStatus
from app.services.audit_service import AuditEventType, record_event
from app.services.manifest_service import get_manifest_entries
from app.services.source_service import get_connector


def create_drill_record(
    db: Session,
    source_id: str,
    scan_id: str,
    item_ids: list[str],
    manifest_id: str | None,
) -> Drill:
    """
    Create a PENDING drill record and an isolated UUID test directory.

    The directory is created with exist_ok=False as the atomic collision guard —
    if two drills are submitted simultaneously, each gets its own UUID directory
    and there is no race condition.
    """
    settings = get_settings()
    settings.ensure_dirs()

    drill_id = str(uuid.uuid4())
    test_dir = settings.test_runs_dir / drill_id

    # Atomic directory creation — raises FileExistsError on UUID collision
    # (astronomically unlikely but guarded against).
    try:
        os.makedirs(test_dir, exist_ok=False)
    except FileExistsError:
        # Re-generate UUID on collision
        drill_id = str(uuid.uuid4())
        test_dir = settings.test_runs_dir / drill_id
        os.makedirs(test_dir, exist_ok=False)

    now = datetime.now(UTC).isoformat()
    drill = Drill(
        id=drill_id,
        source_id=source_id,
        scan_id=scan_id,
        manifest_id=manifest_id,
        status="PENDING",
        test_dir=str(test_dir),
        started_at=now,
        total_files=len(item_ids),
    )
    db.add(drill)
    db.commit()
    db.refresh(drill)
    return drill


def run_drill(db: Session, source: Source, drill_id: str) -> None:
    """
    Execute the drill synchronously (called from a background task).

    Processes every item in the drill, copies it to the test directory,
    hashes it, and compares against the trusted manifest when available.
    """
    drill = db.query(Drill).filter(Drill.id == drill_id).first()
    if not drill:
        return

    drill.status = "RUNNING"
    db.commit()

    settings = get_settings()
    test_dir = Path(drill.test_dir)

    record_event(
        db,
        AuditEventType.DRILL_STARTED,
        f"Recovery drill started for source '{source.name}' "
        f"with {drill.total_files} file(s).",
        source_id=source.id,
        drill_id=drill_id,
    )

    # Load trusted reference hashes from manifest (if provided)
    trusted_hashes: dict[str, str | None] = {}  # relative_path → sha256 or None
    manifest_load_error: str | None = None
    if drill.manifest_id:
        try:
            manifest = db.query(Manifest).filter(Manifest.id == drill.manifest_id).first()
            if manifest:
                for entry in get_manifest_entries(manifest):
                    trusted_hashes[entry.relative_path] = entry.sha256
        except Exception as manifest_exc:
            # Manifest failed to load (e.g. tampered, missing).
            # Record the reason so the caller can see it; items will be UNKNOWN.
            from fastapi import HTTPException as _HTTPExc
            if isinstance(manifest_exc, _HTTPExc):
                manifest_load_error = manifest_exc.detail
            else:
                manifest_load_error = str(manifest_exc)

    # Get DrillItems (created by the route handler before dispatching the task)
    drill_items = db.query(DrillItem).filter(DrillItem.drill_id == drill_id).all()

    connector = get_connector(source)

    pass_count = fail_count = unknown_count = error_count = not_tested_count = unsupported_count = 0
    bytes_restored = 0

    try:
        for drill_item in drill_items:
            backup_item = (
                db.query(BackupItem)
                .filter(BackupItem.id == drill_item.backup_item_id)
                .first()
            )
            if not backup_item:
                drill_item.status = ItemStatus.ERROR
                drill_item.error_detail = "BackupItem record not found."
                error_count += 1
                drill.error_count = error_count
                db.commit()
                continue

            if not getattr(backup_item, "content_available", 1):
                drill_item.status = ItemStatus.UNSUPPORTED
                drill_item.error_detail = (
                    "Native Google Workspace document cannot be SHA-256 verified via raw download."
                )
                unsupported_count += 1
                drill.unsupported_count = unsupported_count
                db.commit()
                continue

            if Capability.COPY in connector.capabilities:
                # Validate source path before any filesystem access.
                # Even though relative_path came from a scan, DB entries could theoretically
                # be corrupted. This is defence-in-depth.
                source_root = Path(source.root_path)
                try:
                    source_path = resolve_safe(
                        source_root / backup_item.relative_path, source_root
                    )
                except PathSafetyError as exc:
                    drill_item.status = ItemStatus.ERROR
                    drill_item.error_detail = (
                        f"Source path safety violation: {type(exc).__name__}"
                    )
                    error_count += 1
                    drill.error_count = error_count
                    db.commit()
                    continue

                # ── Pre-copy: check file size limit ──────────────────────────
                try:
                    stat_before = source_path.stat()
                except (FileNotFoundError, OSError) as exc:
                    drill_item.status = ItemStatus.ERROR
                    drill_item.error_detail = f"Cannot stat source file: {type(exc).__name__}"
                    error_count += 1
                    drill.error_count = error_count
                    db.commit()
                    continue

                if stat_before.st_size > settings.max_file_size_bytes:
                    drill_item.status = ItemStatus.ERROR
                    drill_item.error_detail = (
                        f"File exceeds MAX_FILE_SIZE_BYTES "
                        f"({stat_before.st_size} > {settings.max_file_size_bytes})."
                    )
                    error_count += 1
                    drill.error_count = error_count
                    db.commit()
                    continue

                # ── Copy to test area ────────────────────────────────────────
                try:
                    item_data = BackupItemData(
                        source_id=source.id,
                        provider=source.provider,
                        item_id=backup_item.item_id or backup_item.relative_path,
                        relative_path=backup_item.relative_path,
                        size_bytes=stat_before.st_size,
                        modified_at=datetime.fromtimestamp(stat_before.st_mtime, tz=UTC),
                        version_id=backup_item.version_id,
                    )
                    dest_path = connector.copy_to_test_area(item_data, test_dir)
                except ConnectorError as exc:
                    drill_item.status = ItemStatus.ERROR
                    drill_item.error_detail = f"Copy failed: {type(exc).__name__}"
                    error_count += 1
                    drill.error_count = error_count
                    db.commit()
                    continue

                # ── Post-copy: detect TOCTOU changes ─────────────────────────
                try:
                    stat_after = source_path.stat()
                    if (
                        stat_after.st_size != stat_before.st_size
                        or abs(stat_after.st_mtime - stat_before.st_mtime) > 1.0
                    ):
                        dest_path.unlink(missing_ok=True)
                        drill_item.status = ItemStatus.ERROR
                        drill_item.error_detail = (
                            "changed-during-test: File changed during copy (TOCTOU)."
                        )
                        drill_item.restored_path = None
                        error_count += 1
                        drill.error_count = error_count
                        db.commit()
                        continue
                except OSError:
                    pass  # Source disappeared post-copy; not critical — restore already done
                restored_size = stat_before.st_size
            elif Capability.DOWNLOAD in connector.capabilities:
                if backup_item.size_bytes > settings.max_file_size_bytes:
                    drill_item.status = ItemStatus.ERROR
                    drill_item.error_detail = (
                        f"File exceeds MAX_FILE_SIZE_BYTES "
                        f"({backup_item.size_bytes} > {settings.max_file_size_bytes})."
                    )
                    error_count += 1
                    drill.error_count = error_count
                    db.commit()
                    continue

                try:
                    mod_dt = (
                        datetime.fromisoformat(backup_item.modified_at)
                        if backup_item.modified_at
                        else datetime.now(UTC)
                    )
                except ValueError:
                    mod_dt = datetime.now(UTC)

                try:
                    item_data = BackupItemData(
                        source_id=source.id,
                        provider=source.provider,
                        item_id=backup_item.item_id,
                        relative_path=backup_item.relative_path,
                        size_bytes=backup_item.size_bytes,
                        modified_at=mod_dt,
                        version_id=backup_item.version_id,
                        content_available=bool(backup_item.content_available),
                    )
                    dest_path = connector.download_to_test_area(item_data, test_dir)
                    restored_size = dest_path.stat().st_size
                except UnsupportedItemError as exc:
                    drill_item.status = ItemStatus.UNSUPPORTED
                    drill_item.error_detail = str(exc)
                    unsupported_count += 1
                    drill.unsupported_count = unsupported_count
                    db.commit()
                    continue
                except ConnectorError as exc:
                    drill_item.status = ItemStatus.ERROR
                    drill_item.error_detail = f"Download failed: {type(exc).__name__}: {exc}"
                    error_count += 1
                    drill.error_count = error_count
                    db.commit()
                    continue
            else:
                drill_item.status = ItemStatus.UNSUPPORTED
                drill_item.error_detail = (
                    f"Provider '{source.provider}' does not support copy or download."
                )
                unsupported_count += 1
                drill.unsupported_count = unsupported_count
                db.commit()
                continue

            # ── Hash the restored file ───────────────────────────────────────
            try:
                restored_hash = hash_file(dest_path)
            except OSError as exc:
                dest_path.unlink(missing_ok=True)
                drill_item.status = ItemStatus.ERROR
                drill_item.error_detail = f"Hash failed: {type(exc).__name__}"
                drill_item.restored_path = None
                error_count += 1
                drill.error_count = error_count
                db.commit()
                continue

            drill_item.restored_path = str(dest_path)
            drill_item.restored_hash = restored_hash
            drill_item.size_bytes = restored_size
            bytes_restored += restored_size

            # ── Compare against trusted hash ─────────────────────────────────
            if drill.manifest_id and backup_item.relative_path in trusted_hashes:
                trusted = trusted_hashes[backup_item.relative_path]
                if trusted is None:
                    drill_item.status = ItemStatus.UNKNOWN
                    drill_item.source_hash = None
                    unknown_count += 1
                elif restored_hash == trusted:
                    drill_item.status = ItemStatus.PASS
                    drill_item.source_hash = trusted
                    pass_count += 1
                else:
                    drill_item.status = ItemStatus.FAIL
                    drill_item.source_hash = trusted
                    fail_count += 1
            else:
                # No trusted reference available
                drill_item.status = ItemStatus.UNKNOWN
                unknown_count += 1

            drill.pass_count = pass_count
            drill.fail_count = fail_count
            drill.unknown_count = unknown_count
            drill.error_count = error_count
            drill.unsupported_count = unsupported_count
            drill.bytes_restored = bytes_restored
            db.commit()

        # ── Finalise drill ───────────────────────────────────────────────────
        now = datetime.now(UTC).isoformat()
        had_errors = error_count > 0
        if had_errors and (pass_count + unknown_count + fail_count + unsupported_count) > 0:
            drill.status = "PARTIAL"
        elif had_errors:
            drill.status = "ERROR"
        else:
            drill.status = "COMPLETE"
        drill.finished_at = now
        drill.pass_count = pass_count
        drill.fail_count = fail_count
        drill.unknown_count = unknown_count
        drill.error_count = error_count
        drill.not_tested_count = not_tested_count
        drill.unsupported_count = unsupported_count
        drill.bytes_restored = bytes_restored
        # Surface manifest load error in drill record (visible via GET /drills/{id})
        if manifest_load_error:
            drill.error_detail = f"Manifest load failed: {manifest_load_error}"

        db.commit()

        # Create report record
        report = Report(
            id=str(uuid.uuid4()),
            drill_id=drill_id,
            created_at=now,
        )
        db.add(report)
        db.commit()

        record_event(
            db,
            AuditEventType.DRILL_COMPLETED,
            (
                f"Drill completed: PASS={pass_count} FAIL={fail_count} "
                f"UNKNOWN={unknown_count} ERROR={error_count} "
                f"bytes_restored={bytes_restored}."
            ),
            source_id=source.id,
            drill_id=drill_id,
        )
    except Exception as exc:
        db.rollback()
        now = datetime.now(UTC).isoformat()
        drill = db.query(Drill).filter(Drill.id == drill_id).first()
        if drill:
            drill.status = "ERROR"
            drill.finished_at = now
            drill.error_detail = f"Drill failed unexpectedly: {type(exc).__name__}"
            db.commit()
        record_event(
            db,
            AuditEventType.DRILL_FAILED,
            f"Recovery drill failed unexpectedly: {type(exc).__name__}.",
            source_id=source.id,
            drill_id=drill_id,
        )


def cleanup_drill(db: Session, drill_id: str) -> tuple[list[str], int]:
    """
    Delete all RECOVERX-created test artifacts for a drill.

    Safety: validates the test_dir is inside RECOVERX_DATA_DIR/test_runs/
    before deleting anything. Never touches original backup content.

    Returns:
        (list of deleted paths, freed bytes)
    """
    settings = get_settings()
    drill = db.query(Drill).filter(Drill.id == drill_id).first()
    if not drill:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail=f"Drill '{drill_id}' not found.")

    if drill.status in {"PENDING", "RUNNING"}:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=409,
            detail="Cannot clean up a drill while it is still running.",
        )

    test_dir = Path(drill.test_dir).resolve()
    expected_prefix = settings.test_runs_dir.resolve()

    # Safety: assert the drill's test_dir is a direct UUID-named child of test_runs/.
    # We check two conditions:
    # 1. The parent of test_dir is exactly test_runs/ (not a sibling or ancestor).
    # 2. The directory name matches the drill_id UUID (prevents crafted DB entries).
    parent_matches = test_dir.parent.resolve() == expected_prefix
    name_matches = test_dir.name == drill_id
    if not (parent_matches and name_matches):
        from fastapi import HTTPException
        raise HTTPException(
            status_code=422,
            detail=(
                f"Drill test directory is not a valid RECOVERX test run directory "
                f"for drill '{drill_id}'. Cleanup refused."
            )
        )

    deleted_paths: list[str] = []
    freed_bytes = 0

    if test_dir.exists():
        for f in test_dir.rglob("*"):
            if f.is_file():
                try:
                    freed_bytes += f.stat().st_size
                    safe_rel = redact_managed_path(f, expected_prefix, "test_runs")
                    deleted_paths.append(safe_rel or f"test_runs/{drill_id}/{f.name}")
                except OSError:
                    pass
        try:
            shutil.rmtree(test_dir)
        except OSError as exc:
            from fastapi import HTTPException
            raise HTTPException(
                status_code=500,
                detail=f"Failed to delete test directory ({type(exc).__name__}).",
            ) from exc

    # Update drill items to remove restored_path refs
    db.query(DrillItem).filter(DrillItem.drill_id == drill_id).update(
        {"restored_path": None}, synchronize_session=False
    )
    db.commit()

    record_event(
        db,
        AuditEventType.DRILL_CLEANED_UP,
        (
            f"Drill '{drill_id}' test artifacts deleted: "
            f"{len(deleted_paths)} file(s), {freed_bytes} bytes freed."
        ),
        drill_id=drill_id,
    )

    return deleted_paths, freed_bytes


def get_drill_or_404(db: Session, drill_id: str) -> Drill:
    from fastapi import HTTPException
    drill = db.query(Drill).filter(Drill.id == drill_id).first()
    if not drill:
        raise HTTPException(status_code=404, detail=f"Drill '{drill_id}' not found.")
    return drill


def list_drills(
    db: Session,
    page: int = 1,
    per_page: int = 50,
) -> tuple[int, list[Drill]]:
    per_page = min(per_page, 200)
    offset = (page - 1) * per_page
    total = db.query(Drill).count()
    drills = (
        db.query(Drill)
        .order_by(Drill.started_at.desc())
        .offset(offset)
        .limit(per_page)
        .all()
    )
    return total, drills
