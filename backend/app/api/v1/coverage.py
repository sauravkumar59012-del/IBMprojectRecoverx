"""
RECOVERX — Coverage API route.

POST /api/v1/coverage/check  → compare manifest vs inventory
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.report import CoverageCheckRequest, CoverageCheckResponse
from app.services import audit_service, coverage_service

router = APIRouter()


@router.post("/coverage/check", response_model=CoverageCheckResponse)
def check_coverage(payload: CoverageCheckRequest, db: Session = Depends(get_db)):
    result = coverage_service.check_coverage(db, payload.source_id, payload.manifest_id)
    audit_service.record_event(
        db,
        audit_service.AuditEventType.COVERAGE_CHECKED,
        (
            f"Coverage check: {result.present} present, "
            f"{result.missing} missing, {result.metadata_differ} metadata differ."
        ),
        source_id=payload.source_id,
    )
    return result
