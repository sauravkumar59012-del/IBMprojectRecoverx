"""RECOVERX — Audit event schemas."""
from __future__ import annotations

from typing import Optional

from app.schemas.common import RXBaseModel


class AuditEventOut(RXBaseModel):
    id: str
    event_type: str
    source_id: Optional[str]
    drill_id: Optional[str]
    description: str
    created_at: str


class AuditListResponse(RXBaseModel):
    total: int
    page: int
    per_page: int
    pages: int
    events: list[AuditEventOut]
