"""
RECOVERX — Sources API routes.

POST   /api/v1/sources/local          → register local source
POST   /api/v1/sources/gdrive         → register Google Drive source
GET    /api/v1/sources                → list sources
GET    /api/v1/sources/{id}           → source detail
PATCH  /api/v1/sources/{id}           → enable/disable / rename
DELETE /api/v1/sources/{id}           → remove registration (never deletes files)
POST   /api/v1/sources/{id}/scan      → trigger async inventory scan (202)
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.task_registry import task_registry
from app.db.session import background_db_session
from app.models.orm import Source
from app.schemas.common import TaskStatus
from app.schemas.source import (
    GDriveSourceCreate,
    ScanOut,
    ScanTaskResponse,
    SourceCreate,
    SourceOut,
    SourceUpdate,
)
from app.services import audit_service, inventory_service, source_service

router = APIRouter()


@router.post("/sources/local", status_code=status.HTTP_201_CREATED, response_model=SourceOut)
def register_local_source(
    payload: SourceCreate,
    db: Session = Depends(get_db),
):
    source = source_service.register_local_source(db, payload)
    audit_service.record_event(
        db,
        audit_service.AuditEventType.SOURCE_REGISTERED,
        f"Local source '{source.name}' registered.",
        source_id=source.id,
    )
    caps = source_service.capabilities_for(source)
    return SourceOut.from_orm_with_caps(source, caps)


@router.post("/sources/gdrive", status_code=status.HTTP_201_CREATED, response_model=SourceOut)
def register_gdrive_source(
    payload: GDriveSourceCreate,
    db: Session = Depends(get_db),
):
    source = source_service.register_gdrive_source(db, payload)
    audit_service.record_event(
        db,
        audit_service.AuditEventType.SOURCE_REGISTERED,
        f"Google Drive source '{source.name}' registered.",
        source_id=source.id,
    )
    caps = source_service.capabilities_for(source)
    return SourceOut.from_orm_with_caps(source, caps)


@router.get("/sources", response_model=list[SourceOut])
def list_sources(db: Session = Depends(get_db)):
    sources = source_service.list_sources(db)
    return [SourceOut.from_orm_with_caps(s, source_service.capabilities_for(s)) for s in sources]


@router.get("/sources/{source_id}", response_model=SourceOut)
def get_source(source_id: str, db: Session = Depends(get_db)):
    source = source_service.get_source_or_404(db, source_id)
    caps = source_service.capabilities_for(source)
    return SourceOut.from_orm_with_caps(source, caps)


@router.patch("/sources/{source_id}", response_model=SourceOut)
def update_source(
    source_id: str,
    payload: SourceUpdate,
    db: Session = Depends(get_db),
):
    source = source_service.update_source(db, source_id, payload)
    audit_service.record_event(
        db,
        audit_service.AuditEventType.SOURCE_UPDATED,
        f"Source '{source.name}' updated.",
        source_id=source.id,
    )
    caps = source_service.capabilities_for(source)
    return SourceOut.from_orm_with_caps(source, caps)


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_source(source_id: str, db: Session = Depends(get_db)):
    source = source_service.get_source_or_404(db, source_id)
    name = source.name
    audit_service.record_event(
        db,
        audit_service.AuditEventType.SOURCE_REMOVED,
        f"Source '{name}' (id={source_id}) removed.",
        source_id=source_id,
    )
    source_service.remove_source(db, source_id)


@router.post(
    "/sources/{source_id}/scan",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ScanTaskResponse,
)
def trigger_scan(
    source_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    source = source_service.get_source_or_404(db, source_id)
    if not source.enabled:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=422,
            detail="Source is disabled. Enable it before scanning.",
        )

    scan = inventory_service.create_scan_record(db, source_id)
    task_id = str(uuid.uuid4())
    task_registry.register(task_id, scan.id, "scan")

    _source_id = source_id
    _scan_id = scan.id

    def _run():
        try:
            task_registry.set_running(task_id)
            with background_db_session(db) as bg_db:
                bg_source = bg_db.query(Source).filter(Source.id == _source_id).first()
                if bg_source:
                    inventory_service.run_scan(bg_db, bg_source, _scan_id)
            task_registry.set_complete(task_id)
        except Exception as exc_inner:
            task_registry.set_error(task_id, str(exc_inner))

    background_tasks.add_task(_run)

    return ScanTaskResponse(
        task_id=task_id,
        scan_id=scan.id,
        status=TaskStatus.PENDING,
    )


@router.get("/sources/{source_id}/scans/{scan_id}", response_model=ScanOut)
def get_scan(source_id: str, scan_id: str, db: Session = Depends(get_db)):
    source_service.get_source_or_404(db, source_id)
    scan = inventory_service.get_scan_or_404(db, scan_id)
    return ScanOut.model_validate(scan)
