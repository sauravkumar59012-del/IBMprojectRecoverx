"""
RECOVERX — Shared Pydantic base and common types.
"""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict


class RXBaseModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


# ── Result statuses ───────────────────────────────────────────────────────────

class ItemStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"
    NOT_TESTED = "NOT_TESTED"
    UNSUPPORTED = "UNSUPPORTED"
    ERROR = "ERROR"


class TaskStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    ERROR = "ERROR"


# ── Error response ────────────────────────────────────────────────────────────

class ErrorResponse(RXBaseModel):
    error: str
    detail: str
    status_code: int


# ── Pagination ────────────────────────────────────────────────────────────────

class PaginatedResponse(RXBaseModel):
    total: int
    page: int
    per_page: int
    pages: int
