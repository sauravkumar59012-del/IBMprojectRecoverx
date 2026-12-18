"""
RECOVERX — Drills API routes.

POST   /api/v1/drills              → start async drill (202)
GET    /api/v1/drills              → list drills (paginated)
GET    /api/v1/drills/{id}         → drill status and per-file results
DELETE /api/v1/drills/{id}         → cleanup test artifacts (confirm required)
"""
from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.config import get_settings
from app.core.path_safety import redact_managed_path
from app.core.task_registry import task_registry
from app.db.session import background_db_session
from app.models.orm import BackupItem, DrillItem, Scan, Source
from app.schemas.common import TaskStatus
from app.schemas.drill import (
    DrillCleanup,
    DrillCleanupResponse,
    DrillCreate,
    DrillItemOut,
    DrillListResponse,
    DrillOut,
    DrillStartResponse,
)
from app.services import drill_service, source_service

router = APIRouter()


def _elapsed_seconds(started_at: str | None, finished_at: str | None) -> float | None:
    if not started_at or not finished_at:
        return None
    try:
        start = datetime.fromisoformat(started_at)
        end = datetime.fromisoformat(finished_at)
        return round(max(0.0, (end - start).total_seconds()), 3)
    except ValueError:
        return None


@router.post(
    "/drills",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=DrillStartResponse,
)
def start_drill(
    payload: DrillCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    source = source_service.get_source_or_404(db, payload.source_id)
    if not source.enabled:
        raise HTTPException(status_code=422, detail="Source is disabled.")

    scan = db.query(Scan).filter(
        Scan.id == payload.scan_id,
        Scan.source_id == payload.source_id,
    ).first()
    if not scan:
        raise HTTPException(
            status_code=422,
            detail=f"Scan '{payload.scan_id}' not found for this source.",
        )

    # Validate item_ids exist and belong to this source/scan
    validated_items: list[BackupItem] = []
    for item_id in payload.item_ids:
        item = db.query(BackupItem).filter(
            BackupItem.id == item_id,
            BackupItem.source_id == payload.source_id,
        ).first()
        if not item:
            raise HTTPException(
                status_code=422,
                detail=f"BackupItem '{item_id}' not found for this source.",
            )
        validated_items.append(item)

    drill = drill_service.create_drill_record(
        db,
        source_id=payload.source_id,
        scan_id=payload.scan_id,
        item_ids=payload.item_ids,
        manifest_id=payload.manifest_id,
    )

    # Create DrillItem rows immediately (before background task starts)
    for item in validated_items:
        di = DrillItem(
            id=str(uuid.uuid4()),
            drill_id=drill.id,
            backup_item_id=item.id,
            relative_path=item.relative_path,
            status="NOT_TESTED",
        )
        db.add(di)
    db.commit()

    task_id = str(uuid.uuid4())
    task_registry.register(task_id, drill.id, "drill")

    _source_id = source.id
    _drill_id = drill.id

    def _run():
        try:
            task_registry.set_running(task_id)
            with background_db_session(db) as bg_db:
                bg_source = bg_db.query(Source).filter(Source.id == _source_id).first()
                if bg_source:
                    drill_service.run_drill(bg_db, bg_source, _drill_id)
            task_registry.set_complete(task_id)
        except Exception as exc_inner:
            task_registry.set_error(task_id, str(exc_inner))

    background_tasks.add_task(_run)

    settings = get_settings()
    safe_test_dir = redact_managed_path(
        drill.test_dir, settings.test_runs_dir, "test_runs"
    )
    return DrillStartResponse(
        drill_id=drill.id,
        status=TaskStatus.PENDING,
        test_dir=safe_test_dir or f"test_runs/{drill.id}",
    )


@router.get("/drills", response_model=DrillListResponse)
def list_drills(
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    total, drills = drill_service.list_drills(db, page=page, per_page=per_page)
    pages = max(1, -(-total // per_page))

    drill_outs = [
        DrillOut.from_orm_redacted(
            drill,
            elapsed_seconds=_elapsed_seconds(drill.started_at, drill.finished_at),
            drill_items=[],
        )
        for drill in drills
    ]

    return DrillListResponse(
        total=total,
        page=page,
        per_page=per_page,
        pages=pages,
        drills=drill_outs,
    )


@router.get("/drills/{drill_id}", response_model=DrillOut)
def get_drill(drill_id: str, db: Session = Depends(get_db)):
    drill = drill_service.get_drill_or_404(db, drill_id)
    items = db.query(DrillItem).filter(DrillItem.drill_id == drill_id).all()
    return DrillOut.from_orm_redacted(
        drill,
        elapsed_seconds=_elapsed_seconds(drill.started_at, drill.finished_at),
        drill_items=[DrillItemOut.from_orm_redacted(i) for i in items],
    )


@router.delete("/drills/{drill_id}", response_model=DrillCleanupResponse)
def cleanup_drill(
    drill_id: str,
    payload: DrillCleanup,
    db: Session = Depends(get_db),
):
    if not payload.confirm:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=422,
            detail="confirm must be true to delete drill artifacts."
        )
    deleted_paths, freed_bytes = drill_service.cleanup_drill(db, drill_id)
    return DrillCleanupResponse(deleted_paths=deleted_paths, freed_bytes=freed_bytes)
