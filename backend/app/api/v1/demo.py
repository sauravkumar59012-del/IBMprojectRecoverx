"""
RECOVERX — Demo Mode API routes.

POST /api/v1/demo/reset  → reset synthetic demo data & re-register demo source
POST /api/v1/demo/run    → reset, scan, check coverage, and start a demo drill (202)
"""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.task_registry import task_registry
from app.db.session import background_db_session
from app.models.orm import Source
from app.schemas.common import RXBaseModel
from app.schemas.report import CoverageCheckResponse
from app.services import demo_service, drill_service

router = APIRouter()


class DemoResetResponse(RXBaseModel):
    source_id: str
    manifest_id: str
    demo_dir: str
    manifest_path: str
    entry_count: int


class DemoRunResponse(RXBaseModel):
    source_id: str
    scan_id: str
    manifest_id: str
    drill_id: str
    coverage: CoverageCheckResponse


@router.post("/demo/reset", response_model=DemoResetResponse)
def reset_demo(db: Session = Depends(get_db)):
    return DemoResetResponse(**demo_service.reset_demo_environment(db))


@router.post(
    "/demo/run",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=DemoRunResponse,
)
def run_demo_drill(
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    source, scan_id, manifest_id, drill_id, coverage, task_id = (
        demo_service.prepare_demo_run(db)
    )
    source_id = source.id

    def _run():
        try:
            task_registry.set_running(task_id)
            with background_db_session(db) as bg_db:
                bg_source = bg_db.query(Source).filter(Source.id == source_id).first()
                if bg_source:
                    drill_service.run_drill(bg_db, bg_source, drill_id)
            task_registry.set_complete(task_id)
        except Exception as exc_inner:
            task_registry.set_error(task_id, str(exc_inner))

    background_tasks.add_task(_run)

    return DemoRunResponse(
        source_id=source_id,
        scan_id=scan_id,
        manifest_id=manifest_id,
        drill_id=drill_id,
        coverage=coverage,
    )
