"""RECOVERX — Shared FastAPI dependencies."""
from __future__ import annotations

from collections.abc import Generator

from sqlalchemy.orm import Session

from app.db.session import get_db  # re-export for convenience

__all__ = ["get_db"]
