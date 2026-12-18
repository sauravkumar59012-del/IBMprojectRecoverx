"""RECOVERX — Report schemas."""
from __future__ import annotations

from app.schemas.common import RXBaseModel
from app.schemas.drill import DrillOut


class ReportOut(RXBaseModel):
    id: str
    drill_id: str
    created_at: str
    json_path: str | None
    csv_path: str | None
    drill: DrillOut | None = None

    @classmethod
    def from_orm_redacted(cls, report) -> ReportOut:
        from app.config import get_settings
        from app.core.path_safety import redact_managed_path

        settings = get_settings()
        return cls(
            id=report.id,
            drill_id=report.drill_id,
            created_at=report.created_at,
            json_path=redact_managed_path(
                report.json_path, settings.reports_dir, "reports"
            ),
            csv_path=redact_managed_path(
                report.csv_path, settings.reports_dir, "reports"
            ),
        )


class ReportListResponse(RXBaseModel):
    total: int
    page: int
    per_page: int
    pages: int
    reports: list[ReportOut]


class CoverageItemResult(RXBaseModel):
    relative_path: str
    status: str  # PRESENT | MISSING | METADATA_DIFFER | EXTRA
    backup_size_bytes: int | None = None
    manifest_size_bytes: int | None = None
    backup_modified_at: str | None = None
    manifest_modified_at: str | None = None


class CoverageCheckRequest(RXBaseModel):
    source_id: str
    manifest_id: str


class CoverageCheckResponse(RXBaseModel):
    source_id: str
    manifest_id: str
    total_in_manifest: int
    present: int
    missing: int
    metadata_differ: int
    extra_in_backup: int
    items: list[CoverageItemResult]
