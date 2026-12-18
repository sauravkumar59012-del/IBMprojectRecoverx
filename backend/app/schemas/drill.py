"""RECOVERX — Drill schemas."""
from __future__ import annotations

from pydantic import Field

from app.schemas.common import ItemStatus, RXBaseModel, TaskStatus


class DrillCreate(RXBaseModel):
    """Body for POST /api/v1/drills"""
    source_id: str
    scan_id: str
    item_ids: list[str] = Field(..., min_length=1)
    manifest_id: str | None = None


class DrillCleanup(RXBaseModel):
    """Body for DELETE /api/v1/drills/{drill_id}"""
    confirm: bool

    @classmethod
    def validated(cls, v: DrillCleanup) -> DrillCleanup:
        if not v.confirm:
            raise ValueError("confirm must be true to delete drill artifacts.")
        return v


class DrillItemOut(RXBaseModel):
    id: str
    drill_id: str
    backup_item_id: str
    relative_path: str
    status: ItemStatus
    restored_path: str | None
    source_hash: str | None
    restored_hash: str | None
    size_bytes: int | None
    error_detail: str | None

    @classmethod
    def from_orm_redacted(cls, item) -> DrillItemOut:
        from app.config import get_settings
        from app.core.path_safety import redact_managed_path

        settings = get_settings()
        return cls(
            id=item.id,
            drill_id=item.drill_id,
            backup_item_id=item.backup_item_id,
            relative_path=item.relative_path,
            status=item.status,
            restored_path=redact_managed_path(
                item.restored_path, settings.test_runs_dir, "test_runs"
            ),
            source_hash=item.source_hash,
            restored_hash=item.restored_hash,
            size_bytes=item.size_bytes,
            error_detail=item.error_detail,
        )


class DrillOut(RXBaseModel):
    id: str
    source_id: str
    scan_id: str | None
    manifest_id: str | None
    status: TaskStatus
    test_dir: str
    started_at: str
    finished_at: str | None
    total_files: int
    pass_count: int
    fail_count: int
    unknown_count: int
    error_count: int
    not_tested_count: int
    unsupported_count: int = 0
    bytes_restored: int
    error_detail: str | None
    elapsed_seconds: float | None = None
    drill_items: list[DrillItemOut] = []

    @classmethod
    def from_orm_redacted(
        cls,
        drill,
        elapsed_seconds: float | None = None,
        drill_items: list[DrillItemOut] | None = None,
    ) -> DrillOut:
        from app.config import get_settings
        from app.core.path_safety import redact_managed_path

        settings = get_settings()
        safe_test_dir = redact_managed_path(
            drill.test_dir, settings.test_runs_dir, "test_runs"
        )
        return cls(
            id=drill.id,
            source_id=drill.source_id,
            scan_id=drill.scan_id,
            manifest_id=drill.manifest_id,
            status=drill.status,
            test_dir=safe_test_dir or f"test_runs/{drill.id}",
            started_at=drill.started_at,
            finished_at=drill.finished_at,
            total_files=drill.total_files,
            pass_count=drill.pass_count,
            fail_count=drill.fail_count,
            unknown_count=drill.unknown_count,
            error_count=drill.error_count,
            not_tested_count=drill.not_tested_count,
            unsupported_count=getattr(drill, "unsupported_count", 0) or 0,
            bytes_restored=drill.bytes_restored,
            error_detail=drill.error_detail,
            elapsed_seconds=elapsed_seconds,
            drill_items=drill_items or [],
        )


class DrillListResponse(RXBaseModel):
    total: int
    page: int
    per_page: int
    pages: int
    drills: list[DrillOut]


class DrillStartResponse(RXBaseModel):
    drill_id: str
    status: TaskStatus
    test_dir: str


class DrillCleanupResponse(RXBaseModel):
    deleted_paths: list[str]
    freed_bytes: int
