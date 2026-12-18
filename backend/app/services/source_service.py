"""
RECOVERX — Source service.

Manages registration, validation, and retrieval of backup sources.

Security: root_path is validated on registration using path_safety utilities.
The registered resolved path is what gets stored — not the raw user input.
Client-supplied paths are NEVER used directly in subsequent file operations;
only the server-registered root_path is trusted.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.connectors.base import BackupConnector, ConnectorError
from app.connectors.gdrive import GoogleDriveConnector, format_gdrive_root_path
from app.connectors.local import LocalFolderConnector
from app.core.path_safety import (
    PathSafetyError,
    assert_no_symlink_escape,
    resolve_safe,
)
from app.models.orm import Source
from app.schemas.source import GDriveSourceCreate, SourceCreate, SourceUpdate
from app.services.gdrive_oauth_service import get_connection_status


def _is_within(candidate: Path, root: Path) -> bool:
    try:
        resolve_safe(candidate, root)
        return True
    except PathSafetyError:
        return False


def get_connector(source: Source) -> BackupConnector:
    """Return the appropriate connector instance for a registered source."""
    if source.provider == "local":
        return LocalFolderConnector(source_id=source.id, root_path=source.root_path)
    if source.provider == "gdrive":
        return GoogleDriveConnector(source_id=source.id, root_path=source.root_path)
    raise HTTPException(
        status_code=422,
        detail=f"Provider '{source.provider}' is not supported.",
    )


_connector_for = get_connector


def capabilities_for(source: Source) -> list[str]:
    """Return string capability names for a source."""
    connector = _connector_for(source)
    return [cap.value for cap in connector.capabilities]


def get_source_or_404(db: Session, source_id: str) -> Source:
    source = db.query(Source).filter(Source.id == source_id).first()
    if not source:
        raise HTTPException(status_code=404, detail=f"Source '{source_id}' not found.")
    return source


def list_sources(db: Session) -> list[Source]:
    return db.query(Source).order_by(Source.created_at.desc()).all()


def register_local_source(db: Session, payload: SourceCreate) -> Source:
    """
    Register a new local folder source.

    The root_path provided by the client is resolved to an absolute canonical
    path and verified against RECOVERX_ALLOWED_ROOTS (and rejected if inside
    RECOVERX_DATA_DIR or escaping via symlinks) before storage.

    Raises:
        HTTPException 400: If the path is invalid, missing, or not a directory.
        HTTPException 403: If the path is outside RECOVERX_ALLOWED_ROOTS or
                           targets RECOVERX internal data storage.
        HTTPException 409: If a source with the same resolved root_path already exists.
    """
    settings = get_settings()
    if "\x00" in payload.root_path:
        raise HTTPException(status_code=400, detail="Invalid source path.")

    raw_candidate = Path(payload.root_path)
    try:
        resolved = raw_candidate.resolve()
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Invalid source path.") from exc

    # Reject internal RECOVERX data directory regardless of allowed roots
    data_dir_resolved = settings.recoverx_data_dir.resolve()
    if _is_within(resolved, data_dir_resolved):
        raise HTTPException(
            status_code=403,
            detail="Cannot register RECOVERX internal data directory as a backup source.",
        )

    # Enforce RECOVERX_ALLOWED_ROOTS (or safe local defaults)
    allowed_roots = settings.allowed_roots_list
    matched_root: Path | None = None
    for root in allowed_roots:
        if _is_within(resolved, root):
            matched_root = root
            break

    if matched_root is None:
        raise HTTPException(
            status_code=403,
            detail="Source path is outside RECOVERX_ALLOWED_ROOTS.",
        )

    # If the raw candidate path itself sits under the matched root, also walk
    # every component to reject symlink escapes along the path.
    try:
        raw_abs = raw_candidate if raw_candidate.is_absolute() else (Path.cwd() / raw_candidate)
        if _is_within(raw_abs, matched_root):
            assert_no_symlink_escape(raw_abs, matched_root)
    except PathSafetyError as exc:
        raise HTTPException(
            status_code=403,
            detail="Source path escapes allowed root via symlink.",
        ) from exc

    if not resolved.exists():
        raise HTTPException(status_code=400, detail="Source path does not exist.")
    if not resolved.is_dir():
        raise HTTPException(status_code=400, detail="Source path is not a directory.")

    # Reject duplicate registrations of the same root
    existing = db.query(Source).filter(Source.root_path == str(resolved)).first()
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"A source with this root path is already registered (id={existing.id}).",
        )

    now = datetime.now(UTC).isoformat()
    source = Source(
        id=str(uuid.uuid4()),
        name=payload.name,
        provider="local",
        root_path=str(resolved),
        enabled=1,
        created_at=now,
        updated_at=now,
    )
    db.add(source)
    db.commit()
    db.refresh(source)
    return source


def register_gdrive_source(
    db: Session,
    payload: GDriveSourceCreate,
    *,
    verify_remote: bool = True,
) -> Source:
    """Register a connected Google Drive account or folder as a read-only backup source."""
    try:
        uri = format_gdrive_root_path(payload.folder_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    conn_status = get_connection_status()
    if conn_status["status"] != "connected":
        raise HTTPException(
            status_code=422,
            detail="Google Drive is not connected. Authorize Google Drive OAuth first.",
        )

    existing = db.query(Source).filter(Source.root_path == uri).first()
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"A source for this Google Drive location is already registered (id={existing.id}).",
        )

    source_id = str(uuid.uuid4())
    if verify_remote:
        try:
            connector = GoogleDriveConnector(source_id=source_id, root_path=uri)
            connector.validate_config()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ConnectorError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    now = datetime.now(UTC).isoformat()
    source = Source(
        id=source_id,
        name=payload.name,
        provider="gdrive",
        root_path=uri,
        enabled=1,
        created_at=now,
        updated_at=now,
    )
    db.add(source)
    db.commit()
    db.refresh(source)
    return source


def update_source(db: Session, source_id: str, payload: SourceUpdate) -> Source:
    source = get_source_or_404(db, source_id)
    if payload.name is not None:
        source.name = payload.name
    if payload.enabled is not None:
        source.enabled = 1 if payload.enabled else 0
    source.updated_at = datetime.now(UTC).isoformat()
    db.commit()
    db.refresh(source)
    return source


def remove_source(db: Session, source_id: str) -> None:
    """
    Remove a source registration. NEVER deletes source files.
    Cascades to scans, backup_items, drills, manifests via FK.
    """
    source = get_source_or_404(db, source_id)
    db.delete(source)
    db.commit()
