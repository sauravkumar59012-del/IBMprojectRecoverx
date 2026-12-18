"""
RECOVERX — SQLAlchemy ORM models.

All primary keys are UUIDs stored as TEXT (portable across SQLite versions).
All timestamps are stored as ISO-8601 UTC strings via Python datetime.
Foreign-key constraints are enforced by enabling PRAGMA foreign_keys=ON in
the session factory.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Optional

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def _now_utc() -> str:
    return datetime.now(UTC).isoformat()


def _new_uuid() -> str:
    return str(uuid.uuid4())


# ── Sources ───────────────────────────────────────────────────────────────────

class Source(Base):
    """A registered backup source (local folder or future cloud provider)."""
    __tablename__ = "sources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False, default="local")
    root_path: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_scan_at: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=_now_utc)
    updated_at: Mapped[str] = mapped_column(String(32), nullable=False, default=_now_utc)

    scans: Mapped[list["Scan"]] = relationship("Scan", back_populates="source", cascade="all, delete-orphan")
    drills: Mapped[list["Drill"]] = relationship("Drill", back_populates="source", cascade="all, delete-orphan")
    manifests: Mapped[list["Manifest"]] = relationship("Manifest", back_populates="source", cascade="all, delete-orphan")


# ── Scans ─────────────────────────────────────────────────────────────────────

class Scan(Base):
    """An inventory scan of a source."""
    __tablename__ = "scans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    source_id: Mapped[str] = mapped_column(String(36), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    started_at: Mapped[str] = mapped_column(String(32), nullable=False, default=_now_utc)
    finished_at: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    page_cursor: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    source: Mapped["Source"] = relationship("Source", back_populates="scans")
    items: Mapped[list["BackupItem"]] = relationship("BackupItem", back_populates="scan", cascade="all, delete-orphan")


# ── BackupItems ───────────────────────────────────────────────────────────────

class BackupItem(Base):
    """A single file discovered during a scan."""
    __tablename__ = "backup_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    source_id: Mapped[str] = mapped_column(String(36), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False)
    scan_id: Mapped[str] = mapped_column(String(36), ForeignKey("scans.id", ondelete="CASCADE"), nullable=False)
    item_id: Mapped[str] = mapped_column(Text, nullable=False)        # relative_path for local
    relative_path: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    modified_at: Mapped[str] = mapped_column(String(32), nullable=False)
    version_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    content_available: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    scan: Mapped["Scan"] = relationship("Scan", back_populates="items")


# ── Manifests ─────────────────────────────────────────────────────────────────

class Manifest(Base):
    """A trusted reference manifest of SHA-256 digests."""
    __tablename__ = "manifests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    source_id: Mapped[str] = mapped_column(String(36), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)      # absolute path on disk
    self_digest: Mapped[str] = mapped_column(String(64), nullable=False)  # SHA-256 of manifest file
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=_now_utc)
    entry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    source: Mapped["Source"] = relationship("Source", back_populates="manifests")


# ── Drills ────────────────────────────────────────────────────────────────────

class Drill(Base):
    """A recovery drill run."""
    __tablename__ = "drills"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    source_id: Mapped[str] = mapped_column(String(36), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False)
    scan_id: Mapped[str] = mapped_column(String(36), ForeignKey("scans.id", ondelete="SET NULL"), nullable=True)
    manifest_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("manifests.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    test_dir: Mapped[str] = mapped_column(Text, nullable=False)
    started_at: Mapped[str] = mapped_column(String(32), nullable=False, default=_now_utc)
    finished_at: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    total_files: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pass_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fail_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unknown_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    not_tested_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unsupported_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    bytes_restored: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    source: Mapped["Source"] = relationship("Source", back_populates="drills")
    drill_items: Mapped[list["DrillItem"]] = relationship("DrillItem", back_populates="drill", cascade="all, delete-orphan")
    report: Mapped[Optional["Report"]] = relationship("Report", back_populates="drill", uselist=False, cascade="all, delete-orphan")


# ── DrillItems ────────────────────────────────────────────────────────────────

class DrillItem(Base):
    """Per-file result within a drill."""
    __tablename__ = "drill_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    drill_id: Mapped[str] = mapped_column(String(36), ForeignKey("drills.id", ondelete="CASCADE"), nullable=False)
    backup_item_id: Mapped[str] = mapped_column(String(36), ForeignKey("backup_items.id", ondelete="CASCADE"), nullable=False)
    relative_path: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="NOT_TESTED")
    restored_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)   # trusted reference
    restored_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True) # actual hash
    size_bytes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    error_detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    drill: Mapped["Drill"] = relationship("Drill", back_populates="drill_items")


# ── Reports ───────────────────────────────────────────────────────────────────

class Report(Base):
    """A generated recovery report."""
    __tablename__ = "reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    drill_id: Mapped[str] = mapped_column(String(36), ForeignKey("drills.id", ondelete="CASCADE"), nullable=False, unique=True)
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=_now_utc)
    json_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    csv_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    drill: Mapped["Drill"] = relationship("Drill", back_populates="report")


# ── AuditEvents ───────────────────────────────────────────────────────────────

class AuditEvent(Base):
    """Immutable audit log entry for every user-initiated action."""
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    drill_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(String(32), nullable=False, default=_now_utc)
