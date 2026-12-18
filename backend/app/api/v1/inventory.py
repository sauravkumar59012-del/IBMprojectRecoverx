"""
RECOVERX — Inventory & freshness API routes.

GET /api/v1/sources/{source_id}/items      → paginated, sorted, filtered backup items
GET /api/v1/sources/{source_id}/freshness  → scan & item timestamp freshness summary
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.item import BackupItemListResponse, BackupItemOut, FreshnessSummaryResponse
from app.services import inventory_service, source_service

router = APIRouter()


@router.get("/sources/{source_id}/items", response_model=BackupItemListResponse)
def list_items(
    source_id: str,
    scan_id: str | None = Query(None),
    search: str | None = Query(None, min_length=1, max_length=200),
    available: bool | None = Query(None),
    min_size: int | None = Query(None, ge=0),
    max_size: int | None = Query(None, ge=0),
    sort_by: str = Query("relative_path", pattern="^(relative_path|size_bytes|modified_at)$"),
    sort_dir: str = Query("asc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    source_service.get_source_or_404(db, source_id)
    total, items, resolved_scan_id = inventory_service.list_items_for_source(
        db,
        source_id,
        scan_id=scan_id,
        search=search,
        available=available,
        min_size=min_size,
        max_size=max_size,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        per_page=per_page,
    )
    pages = max(1, -(-total // per_page))  # ceiling division
    return BackupItemListResponse(
        total=total,
        page=page,
        per_page=per_page,
        pages=pages,
        scan_id=resolved_scan_id,
        items=[BackupItemOut.model_validate(i) for i in items],
    )


@router.get("/sources/{source_id}/freshness", response_model=FreshnessSummaryResponse)
def get_freshness(
    source_id: str,
    stale_days: int = Query(30, ge=1, le=3650),
    db: Session = Depends(get_db),
):
    source = source_service.get_source_or_404(db, source_id)
    summary = inventory_service.get_source_freshness(db, source, stale_days=stale_days)
    return FreshnessSummaryResponse(**summary)
