"""
RECOVERX — Overview KPI aggregation route.

GET /api/v1/overview → real SQL aggregate metrics across all sources, scans,
drills, manifests, and reports (never truncated to a single page).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.models.orm import Drill, Manifest, Report, Scan, Source
from app.schemas.common import RXBaseModel

router = APIRouter()


class OverviewStatsResponse(RXBaseModel):
    total_sources: int
    enabled_sources: int
    total_inventoried_files: int
    total_manifests: int
    total_drills: int
    total_reports: int
    total_pass: int
    total_fail: int
    total_unknown: int
    total_error: int
    total_bytes_verified: int
    files_needing_attention: int
    latest_drill_id: str | None = None
    latest_drill_status: str | None = None
    latest_drill_at: str | None = None


@router.get("/overview", response_model=OverviewStatsResponse)
def get_overview_stats(db: Session = Depends(get_db)):
    total_sources = db.query(func.count(Source.id)).scalar() or 0
    enabled_sources = (
        db.query(func.count(Source.id)).filter(Source.enabled == 1).scalar() or 0
    )

    # Sum item_count of the latest COMPLETE scan for each existing source
    sources = db.query(Source.id).all()
    total_inventoried_files = 0
    for (src_id,) in sources:
        latest_scan = (
            db.query(Scan)
            .filter(Scan.source_id == src_id, Scan.status == "COMPLETE")
            .order_by(Scan.started_at.desc())
            .first()
        )
        if latest_scan:
            total_inventoried_files += latest_scan.item_count

    total_manifests = db.query(func.count(Manifest.id)).scalar() or 0
    total_drills = db.query(func.count(Drill.id)).scalar() or 0
    total_reports = db.query(func.count(Report.id)).scalar() or 0

    agg = db.query(
        func.coalesce(func.sum(Drill.pass_count), 0),
        func.coalesce(func.sum(Drill.fail_count), 0),
        func.coalesce(func.sum(Drill.unknown_count), 0),
        func.coalesce(func.sum(Drill.error_count), 0),
        func.coalesce(func.sum(Drill.bytes_restored), 0),
    ).one()

    latest_drill = db.query(Drill).order_by(Drill.started_at.desc()).first()
    files_needing_attention = 0
    if latest_drill:
        files_needing_attention = (
            latest_drill.fail_count
            + latest_drill.error_count
            + latest_drill.unknown_count
        )

    return OverviewStatsResponse(
        total_sources=total_sources,
        enabled_sources=enabled_sources,
        total_inventoried_files=total_inventoried_files,
        total_manifests=total_manifests,
        total_drills=total_drills,
        total_reports=total_reports,
        total_pass=int(agg[0]),
        total_fail=int(agg[1]),
        total_unknown=int(agg[2]),
        total_error=int(agg[3]),
        total_bytes_verified=int(agg[4]),
        files_needing_attention=files_needing_attention,
        latest_drill_id=latest_drill.id if latest_drill else None,
        latest_drill_status=latest_drill.status if latest_drill else None,
        latest_drill_at=latest_drill.started_at if latest_drill else None,
    )
