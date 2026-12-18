"""
RECOVERX — Coverage service.

Compares a registered source's latest inventory against a trusted reference
manifest to identify:
- PRESENT: file exists in backup and metadata roughly matches
- MISSING: file is in manifest but absent from backup inventory
- METADATA_DIFFER: file exists but size or modified_at differs
- EXTRA: file is in backup but not in manifest (not necessarily a problem)

Coverage check does NOT hash files — it uses metadata only (size, mtime).
Hashing is done during the recovery drill integrity verification step.
"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.models.orm import BackupItem, Scan
from app.schemas.report import CoverageCheckResponse, CoverageItemResult
from app.services.manifest_service import get_manifest_entries, get_manifest_or_404


def _timestamps_differ(a: str | None, b: str | None) -> bool:
    """Compare two ISO-8601 timestamps with 1-second tolerance; ignore if missing."""
    if not a or not b:
        return False
    try:
        dt_a = datetime.fromisoformat(a.replace("Z", "+00:00"))
        dt_b = datetime.fromisoformat(b.replace("Z", "+00:00"))
        if dt_a.tzinfo is None:
            dt_a = dt_a.replace(tzinfo=UTC)
        if dt_b.tzinfo is None:
            dt_b = dt_b.replace(tzinfo=UTC)
        return abs((dt_a - dt_b).total_seconds()) > 1.0
    except ValueError:
        return a != b


def check_coverage(
    db: Session,
    source_id: str,
    manifest_id: str,
) -> CoverageCheckResponse:
    """
    Compare the most recent complete scan of *source_id* against *manifest_id*.

    Returns a CoverageCheckResponse with per-item results.
    """
    from fastapi import HTTPException

    manifest = get_manifest_or_404(db, manifest_id)
    if manifest.source_id != source_id:
        raise HTTPException(
            status_code=422,
            detail="Manifest does not belong to the specified source."
        )

    # Load manifest entries (self-digest verified inside)
    entries = get_manifest_entries(manifest)

    # Get the most recent complete scan for this source
    latest_scan = (
        db.query(Scan)
        .filter(Scan.source_id == source_id, Scan.status == "COMPLETE")
        .order_by(Scan.started_at.desc())
        .first()
    )
    if not latest_scan:
        raise HTTPException(
            status_code=422,
            detail="No complete inventory scan found for this source. Run a scan first."
        )

    # Build a lookup from relative_path → BackupItem
    backup_items = db.query(BackupItem).filter(BackupItem.scan_id == latest_scan.id).all()
    backup_map: dict[str, BackupItem] = {item.relative_path: item for item in backup_items}

    results: list[CoverageItemResult] = []
    present = missing = metadata_differ = 0

    for entry in entries:
        backup_item = backup_map.get(entry.relative_path)
        if backup_item is None:
            status = "MISSING"
            missing += 1
        elif (
            backup_item.size_bytes != entry.size_bytes
            or _timestamps_differ(backup_item.modified_at, entry.modified_at)
        ):
            status = "METADATA_DIFFER"
            metadata_differ += 1
        else:
            status = "PRESENT"
            present += 1

        results.append(CoverageItemResult(
            relative_path=entry.relative_path,
            status=status,
            backup_size_bytes=backup_item.size_bytes if backup_item else None,
            manifest_size_bytes=entry.size_bytes,
            backup_modified_at=backup_item.modified_at if backup_item else None,
            manifest_modified_at=entry.modified_at,
        ))

    # Extra files (in backup but not in manifest)
    manifest_paths = {e.relative_path for e in entries}
    extra_in_backup = sum(1 for p in backup_map if p not in manifest_paths)
    for path in sorted(backup_map.keys()):
        if path not in manifest_paths:
            results.append(CoverageItemResult(
                relative_path=path,
                status="EXTRA",
                backup_size_bytes=backup_map[path].size_bytes,
            ))

    return CoverageCheckResponse(
        source_id=source_id,
        manifest_id=manifest_id,
        total_in_manifest=len(entries),
        present=present,
        missing=missing,
        metadata_differ=metadata_differ,
        extra_in_backup=extra_in_backup,
        items=results,
    )
