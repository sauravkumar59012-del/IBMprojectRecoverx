"""RECOVERX — Source schemas."""
from __future__ import annotations

from pydantic import Field, field_validator

from app.config import get_settings
from app.core.path_safety import redact_source_path
from app.schemas.common import RXBaseModel, TaskStatus


class SourceCreate(RXBaseModel):
    """Body for POST /api/v1/sources/local"""

    name: str = Field(..., min_length=1, max_length=255)
    root_path: str = Field(..., min_length=1)

    @field_validator("name")
    @classmethod
    def _name_no_control_chars(cls, v: str) -> str:
        if any(ord(c) < 32 for c in v):
            raise ValueError("Source name must not contain control characters.")
        return v.strip()


class GDriveSourceCreate(RXBaseModel):
    """Body for POST /api/v1/sources/gdrive"""

    name: str = Field(..., min_length=1, max_length=255)
    folder_id: str | None = Field(default=None, max_length=256)

    @field_validator("name")
    @classmethod
    def _gdrive_name_no_control_chars(cls, v: str) -> str:
        if any(ord(c) < 32 for c in v):
            raise ValueError("Source name must not contain control characters.")
        return v.strip()


class SourceUpdate(RXBaseModel):
    """Body for PATCH /api/v1/sources/{source_id}"""

    name: str | None = Field(None, min_length=1, max_length=255)
    enabled: bool | None = None


class SourceOut(RXBaseModel):
    id: str
    name: str
    provider: str
    root_path: str
    enabled: bool
    last_scan_at: str | None
    created_at: str
    updated_at: str
    capabilities: list[str] = []

    @classmethod
    def from_orm_with_caps(cls, src, capabilities: list[str]) -> SourceOut:
        settings = get_settings()
        return cls(
            id=src.id,
            name=src.name,
            provider=src.provider,
            root_path=redact_source_path(src.root_path, settings.allowed_roots_list),
            enabled=bool(src.enabled),
            last_scan_at=src.last_scan_at,
            created_at=src.created_at,
            updated_at=src.updated_at,
            capabilities=capabilities,
        )


class ScanOut(RXBaseModel):
    id: str
    source_id: str
    status: str
    started_at: str
    finished_at: str | None
    item_count: int
    error_detail: str | None


class ScanTaskResponse(RXBaseModel):
    task_id: str
    scan_id: str
    status: TaskStatus
