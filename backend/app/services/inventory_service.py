"""
RECOVERX — Inventory service.

Runs an inventory scan of a registered source (via its connector) and
persists discovered BackupItems to the database.

This is a long-running operation. The route handler dispatches it as a
FastAPI BackgroundTask and returns 202 Accepted immediately.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.connectors.base import ConnectorError
from app.connectors.gdrive import GoogleDriveConnector
from app.models.orm import BackupItem, Scan, Source
from app.services.audit_service import AuditEventType, record_event
from app.services.source_service import get_connector


def create_scan_record(db: Session, source_id: str) -> Scan:
    """Create a PENDING scan record and return it."""
    now = datetime.now(UTC).isoformat()
    scan = Scan(
        id=str(uuid.uuid4()),
        source_id=source_id,
        status="PENDING",
        started_at=now,
        item_count=0,
    )
    db.add(scan)
    db.commit()
    db.refresh(scan)
    return scan


def run_scan(db: Session, source: Source, scan_id: str) -> None:
    """
    Execute the inventory scan synchronously (called from a background task).

    Discovers all items via the connector and persists them as BackupItem
    records linked to the scan. Handles errors per-item — a single
    unreadable file does not abort the entire scan.

    On completion, updates the Source.last_scan_at timestamp.
    """
    scan = db.query(Scan).filter(Scan.id == scan_id).first()
    if not scan:
        return

    scan.status = "RUNNING"
    db.commit()

    record_event(
        db,
        AuditEventType.SCAN_STARTED,
        f"Inventory scan started for source '{source.name}'.",
        source_id=source.id,
    )

    try:
        connector = get_connector(source)
        connector.validate_config()
        if isinstance(connector, GoogleDriveConnector):
            def _checkpoint(next_cursor: str | None) -> None:
                scan.page_cursor = next_cursor
                db.commit()

            items_data = connector.list_items(
                resume_cursor=scan.page_cursor,
                checkpoint_cb=_checkpoint,
            )
            scan.page_cursor = None
        else:
            items_data = connector.list_items()
    except (ConnectorError, ValueError) as exc:
        scan.status = "ERROR"
        scan.error_detail = str(exc)
        scan.finished_at = datetime.now(UTC).isoformat()
        db.commit()
        record_event(
            db,
            AuditEventType.SCAN_FAILED,
            f"Inventory scan failed for source '{source.name}'.",
            source_id=source.id,
        )
        return

    # Persist items
    item_count = 0
    for item_data in items_data:
        backup_item = BackupItem(
            id=str(uuid.uuid4()),
            source_id=source.id,
            scan_id=scan_id,
            item_id=item_data.item_id,
            relative_path=item_data.relative_path,
            size_bytes=item_data.size_bytes,
            modified_at=item_data.modified_at.isoformat(),
            version_id=item_data.version_id,
            content_available=1 if item_data.content_available else 0,
        )
        db.add(backup_item)
        item_count += 1

    # Update scan record
    now = datetime.now(UTC).isoformat()
    scan.status = "COMPLETE"
    scan.finished_at = now
    scan.item_count = item_count

    # Update source last_scan_at
    source.last_scan_at = now
    source.updated_at = now

    db.commit()

    record_event(
        db,
        AuditEventType.SCAN_COMPLETED,
        f"Inventory scan completed for source '{source.name}': {item_count} item(s) found.",
        source_id=source.id,
    )


def get_scan_or_404(db: Session, scan_id: str) -> Scan:
    from fastapi import HTTPException
    scan = db.query(Scan).filter(Scan.id == scan_id).first()
    if not scan:
        raise HTTPException(status_code=404, detail=f"Scan '{scan_id}' not found.")
    return scan


def list_items_for_source(
    db: Session,
    source_id: str,
    scan_id: str | None = None,
    search: str | None = None,
    available: bool | None = None,
    min_size: int | None = None,
    max_size: int | None = None,
    sort_by: str = "relative_path",
    sort_dir: str = "asc",
    page: int = 1,
    per_page: int = 50,
) -> tuple[int, list[BackupItem], str | None]:
    """Return paginated, sorted, and filtered BackupItems for a source's scan."""
    per_page = min(per_page, 200)
    offset = (page - 1) * per_page

    # If no scan_id supplied, use the most recent complete scan
    if scan_id is None:
        latest_scan = (
            db.query(Scan)
            .filter(Scan.source_id == source_id, Scan.status == "COMPLETE")
            .order_by(Scan.started_at.desc())
            .first()
        )
        if latest_scan is None:
            return 0, [], None
        scan_id = latest_scan.id

    query = db.query(BackupItem).filter(BackupItem.scan_id == scan_id)
    if search:
        query = query.filter(BackupItem.relative_path.contains(search))
    if available is not None:
        query = query.filter(BackupItem.content_available == (1 if available else 0))
    if min_size is not None:
        query = query.filter(BackupItem.size_bytes >= min_size)
    if max_size is not None:
        query = query.filter(BackupItem.size_bytes <= max_size)

    sort_columns = {
        "relative_path": BackupItem.relative_path,
        "size_bytes": BackupItem.size_bytes,
        "modified_at": BackupItem.modified_at,
    }
    col = sort_columns.get(sort_by, BackupItem.relative_path)
    order_expr = col.desc() if sort_dir == "desc" else col.asc()

    total = query.count()
    items = query.order_by(order_expr).offset(offset).limit(per_page).all()
    return total, items, scan_id


def get_source_freshness(
    db: Session,
    source: Source,
    stale_days: int = 30,
) -> dict:
    """Compute scan and item modification-time freshness metrics for a source."""
    now = datetime.now(UTC)
    latest_scan = (
        db.query(Scan)
        .filter(Scan.source_id == source.id, Scan.status == "COMPLETE")
        .order_by(Scan.started_at.desc())
        .first()
    )

    scan_age_seconds: float | None = None
    last_scan_at = source.last_scan_at
    if latest_scan and latest_scan.finished_at:
        last_scan_at = latest_scan.finished_at
    if last_scan_at:
        try:
            dt = datetime.fromisoformat(last_scan_at.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            scan_age_seconds = round(max(0.0, (now - dt).total_seconds()), 1)
        except ValueError:
            scan_age_seconds = None

    items: list[BackupItem] = []
    if latest_scan:
        items = db.query(BackupItem).filter(BackupItem.scan_id == latest_scan.id).all()

    parsed_times: list[tuple[datetime, str]] = []
    stale_count = 0
    stale_cutoff_seconds = stale_days * 86_400

    for item in items:
        try:
            dt = datetime.fromisoformat(item.modified_at.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            parsed_times.append((dt, item.modified_at))
            if (now - dt).total_seconds() > stale_cutoff_seconds:
                stale_count += 1
        except ValueError:
            continue

    newest_iso: str | None = None
    oldest_iso: str | None = None
    newest_age_seconds: float | None = None
    if parsed_times:
        newest_dt, newest_iso = max(parsed_times, key=lambda t: t[0])
        _, oldest_iso = min(parsed_times, key=lambda t: t[0])
        newest_age_seconds = round(max(0.0, (now - newest_dt).total_seconds()), 1)

    return {
        "source_id": source.id,
        "scan_id": latest_scan.id if latest_scan else None,
        "last_scan_at": last_scan_at,
        "scan_age_seconds": scan_age_seconds,
        "total_items": len(items),
        "newest_item_modified_at": newest_iso,
        "oldest_item_modified_at": oldest_iso,
        "newest_item_age_seconds": newest_age_seconds,
        "stale_threshold_days": stale_days,
        "stale_item_count": stale_count,
        "disclaimer": (
            "File modification and scan timestamps indicate age only. Recent timestamps "
            "do not prove backup completeness, readability, or successful recovery."
        ),
    }
