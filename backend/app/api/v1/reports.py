"""
RECOVERX — Reports API routes.

GET /api/v1/reports              → list reports (paginated)
GET /api/v1/reports/{id}         → report detail
GET /api/v1/reports/{id}/export  → download JSON or CSV
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.report import ReportListResponse, ReportOut
from app.services import report_service

router = APIRouter()


@router.get("/reports", response_model=ReportListResponse)
def list_reports(
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    total, reports = report_service.list_reports(db, page=page, per_page=per_page)
    pages = max(1, -(-total // per_page))
    return ReportListResponse(
        total=total,
        page=page,
        per_page=per_page,
        pages=pages,
        reports=[ReportOut.from_orm_redacted(r) for r in reports],
    )


@router.get("/reports/{report_id}", response_model=ReportOut)
def get_report(report_id: str, db: Session = Depends(get_db)):
    report = report_service.get_report_or_404(db, report_id)
    return ReportOut.from_orm_redacted(report)


@router.get("/reports/{report_id}/export")
def export_report(
    report_id: str,
    format: str = Query("json", pattern="^(json|csv)$"),
    db: Session = Depends(get_db),
):
    if format == "json":
        content = report_service.export_report_json(db, report_id)
        return Response(
            content=content,
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="report-{report_id}.json"'
            },
        )
    else:
        content = report_service.export_report_csv(db, report_id)
        return Response(
            content=content,
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="report-{report_id}.csv"'
            },
        )
