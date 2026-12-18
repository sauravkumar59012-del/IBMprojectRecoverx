"""
RECOVERX — Audit log API route.

GET /api/v1/audit  → paginated audit events
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.audit import AuditEventOut, AuditListResponse
from app.services import audit_service

router = APIRouter()


@router.get("/audit", response_model=AuditListResponse)
def list_audit_events(
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    total, events = audit_service.list_events(db, page=page, per_page=per_page)
    pages = max(1, -(-total // per_page))
    return AuditListResponse(
        total=total,
        page=page,
        per_page=per_page,
        pages=pages,
        events=[AuditEventOut.model_validate(e) for e in events],
    )
