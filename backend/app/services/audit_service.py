"""
RECOVERX — Audit service.

Records immutable audit events for every user-initiated action.
File contents, full filesystem paths, and secrets are NEVER logged here.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.models.orm import AuditEvent


class AuditEventType:
    SOURCE_REGISTERED = "SOURCE_REGISTERED"
    SOURCE_UPDATED = "SOURCE_UPDATED"
    SOURCE_REMOVED = "SOURCE_REMOVED"
    SCAN_STARTED = "SCAN_STARTED"
    SCAN_COMPLETED = "SCAN_COMPLETED"
    SCAN_FAILED = "SCAN_FAILED"
    MANIFEST_CREATED = "MANIFEST_CREATED"
    MANIFEST_REMOVED = "MANIFEST_REMOVED"
    DRILL_STARTED = "DRILL_STARTED"
    DRILL_COMPLETED = "DRILL_COMPLETED"
    DRILL_FAILED = "DRILL_FAILED"
    DRILL_CLEANED_UP = "DRILL_CLEANED_UP"
    COVERAGE_CHECKED = "COVERAGE_CHECKED"
    REPORT_EXPORTED = "REPORT_EXPORTED"
    DEMO_RESET = "DEMO_RESET"
    CLOUD_CONNECTED = "CLOUD_CONNECTED"
    CLOUD_DISCONNECTED = "CLOUD_DISCONNECTED"
    CLOUD_AUTH_FAILED = "CLOUD_AUTH_FAILED"


def record_event(
    db: Session,
    event_type: str,
    description: str,
    source_id: Optional[str] = None,
    drill_id: Optional[str] = None,
) -> AuditEvent:
    """
    Insert an immutable audit event record.

    Args:
        db: SQLAlchemy session.
        event_type: One of the constants in AuditEventType.
        description: Human-readable description. Must NOT contain file content,
                     full filesystem paths, secrets, or PII.
        source_id: Optional source UUID to associate.
        drill_id: Optional drill UUID to associate.

    Returns:
        The persisted AuditEvent ORM instance.
    """
    event = AuditEvent(
        id=str(uuid.uuid4()),
        event_type=event_type,
        source_id=source_id,
        drill_id=drill_id,
        description=description,
        created_at=datetime.now(UTC).isoformat(),
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


def list_events(
    db: Session,
    page: int = 1,
    per_page: int = 50,
) -> tuple[int, list[AuditEvent]]:
    """Return paginated audit events, newest first."""
    per_page = min(per_page, 200)
    offset = (page - 1) * per_page
    total = db.query(AuditEvent).count()
    events = (
        db.query(AuditEvent)
        .order_by(AuditEvent.created_at.desc())
        .offset(offset)
        .limit(per_page)
        .all()
    )
    return total, events
