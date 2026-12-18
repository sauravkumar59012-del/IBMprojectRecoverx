"""RECOVERX — BackupItem schemas."""
from __future__ import annotations

from app.schemas.common import RXBaseModel


class BackupItemOut(RXBaseModel):
    id: str
    source_id: str
    scan_id: str
    item_id: str
    relative_path: str
    size_bytes: int
    modified_at: str
    version_id: str | None
    content_available: bool


class BackupItemListResponse(RXBaseModel):
    total: int
    page: int
    per_page: int
    pages: int
    scan_id: str | None = None
    items: list[BackupItemOut]


class FreshnessSummaryResponse(RXBaseModel):
    source_id: str
    scan_id: str | None = None
    last_scan_at: str | None = None
    scan_age_seconds: float | None = None
    total_items: int
    newest_item_modified_at: str | None = None
    oldest_item_modified_at: str | None = None
    newest_item_age_seconds: float | None = None
    stale_threshold_days: int
    stale_item_count: int
    disclaimer: str
