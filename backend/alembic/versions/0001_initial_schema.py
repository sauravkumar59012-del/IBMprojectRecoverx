"""Initial schema — all 8 RECOVERX tables.

Revision ID: 0001
Revises: 
Create Date: 2026-12-17 10:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "sources",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("provider", sa.String(64), nullable=False, server_default="local"),
        sa.Column("root_path", sa.Text, nullable=False),
        sa.Column("enabled", sa.Integer, nullable=False, server_default="1"),
        sa.Column("last_scan_at", sa.String(32), nullable=True),
        sa.Column("created_at", sa.String(32), nullable=False),
        sa.Column("updated_at", sa.String(32), nullable=False),
    )

    op.create_table(
        "scans",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="PENDING"),
        sa.Column("started_at", sa.String(32), nullable=False),
        sa.Column("finished_at", sa.String(32), nullable=True),
        sa.Column("item_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error_detail", sa.Text, nullable=True),
    )

    op.create_table(
        "backup_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scan_id", sa.String(36), sa.ForeignKey("scans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("item_id", sa.Text, nullable=False),
        sa.Column("relative_path", sa.Text, nullable=False),
        sa.Column("size_bytes", sa.Integer, nullable=False, server_default="0"),
        sa.Column("modified_at", sa.String(32), nullable=False),
        sa.Column("version_id", sa.String(255), nullable=True),
        sa.Column("content_available", sa.Integer, nullable=False, server_default="1"),
    )

    op.create_table(
        "manifests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("file_path", sa.Text, nullable=False),
        sa.Column("self_digest", sa.String(64), nullable=False),
        sa.Column("created_at", sa.String(32), nullable=False),
        sa.Column("entry_count", sa.Integer, nullable=False, server_default="0"),
    )

    op.create_table(
        "drills",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scan_id", sa.String(36), sa.ForeignKey("scans.id", ondelete="SET NULL"), nullable=True),
        sa.Column("manifest_id", sa.String(36), sa.ForeignKey("manifests.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="PENDING"),
        sa.Column("test_dir", sa.Text, nullable=False),
        sa.Column("started_at", sa.String(32), nullable=False),
        sa.Column("finished_at", sa.String(32), nullable=True),
        sa.Column("total_files", sa.Integer, nullable=False, server_default="0"),
        sa.Column("pass_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("fail_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("unknown_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("not_tested_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("bytes_restored", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error_detail", sa.Text, nullable=True),
    )

    op.create_table(
        "drill_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("drill_id", sa.String(36), sa.ForeignKey("drills.id", ondelete="CASCADE"), nullable=False),
        sa.Column("backup_item_id", sa.String(36), sa.ForeignKey("backup_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("relative_path", sa.Text, nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="NOT_TESTED"),
        sa.Column("restored_path", sa.Text, nullable=True),
        sa.Column("source_hash", sa.String(64), nullable=True),
        sa.Column("restored_hash", sa.String(64), nullable=True),
        sa.Column("size_bytes", sa.Integer, nullable=True),
        sa.Column("error_detail", sa.Text, nullable=True),
    )

    op.create_table(
        "reports",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("drill_id", sa.String(36), sa.ForeignKey("drills.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("created_at", sa.String(32), nullable=False),
        sa.Column("json_path", sa.Text, nullable=True),
        sa.Column("csv_path", sa.Text, nullable=True),
    )

    op.create_table(
        "audit_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("source_id", sa.String(36), nullable=True),
        sa.Column("drill_id", sa.String(36), nullable=True),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("created_at", sa.String(32), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("audit_events")
    op.drop_table("reports")
    op.drop_table("drill_items")
    op.drop_table("drills")
    op.drop_table("manifests")
    op.drop_table("backup_items")
    op.drop_table("scans")
    op.drop_table("sources")
