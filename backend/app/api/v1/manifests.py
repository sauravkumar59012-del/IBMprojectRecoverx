"""
RECOVERX — Manifests API routes.

POST /api/v1/manifests          → create manifest from a scan
GET  /api/v1/manifests          → list manifests
GET  /api/v1/manifests/{id}     → manifest detail
DELETE /api/v1/manifests/{id}   → remove manifest record
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.manifest import ManifestCreate, ManifestImport, ManifestOut
from app.services import audit_service, manifest_service, source_service

router = APIRouter()


@router.post("/manifests", status_code=status.HTTP_201_CREATED, response_model=ManifestOut)
def create_manifest(payload: ManifestCreate, db: Session = Depends(get_db)):
    source = source_service.get_source_or_404(db, payload.source_id)
    manifest = manifest_service.create_manifest_from_scan(
        db, source, payload.scan_id, payload.name
    )
    return ManifestOut.from_orm_redacted(manifest)


@router.post("/manifests/import", status_code=status.HTTP_201_CREATED, response_model=ManifestOut)
def import_manifest(payload: ManifestImport, db: Session = Depends(get_db)):
    source = source_service.get_source_or_404(db, payload.source_id)
    manifest = manifest_service.import_manifest(
        db,
        source=source,
        name=payload.name,
        file_path=payload.file_path,
        entries_input=payload.entries,
    )
    return ManifestOut.from_orm_redacted(manifest)


@router.get("/manifests", response_model=list[ManifestOut])
def list_manifests(
    source_id: str | None = Query(None),
    db: Session = Depends(get_db),
):
    manifests = manifest_service.list_manifests(db, source_id=source_id)
    return [ManifestOut.from_orm_redacted(m) for m in manifests]


@router.get("/manifests/{manifest_id}", response_model=ManifestOut)
def get_manifest(manifest_id: str, db: Session = Depends(get_db)):
    manifest = manifest_service.get_manifest_or_404(db, manifest_id)
    return ManifestOut.from_orm_redacted(manifest)


@router.delete("/manifests/{manifest_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_manifest(manifest_id: str, db: Session = Depends(get_db)):
    manifest = manifest_service.get_manifest_or_404(db, manifest_id)
    source_id = manifest.source_id
    name = manifest.name
    manifest_service.delete_manifest(db, manifest)
    audit_service.record_event(
        db,
        audit_service.AuditEventType.MANIFEST_REMOVED,
        f"Manifest '{name}' removed.",
        source_id=source_id,
    )
