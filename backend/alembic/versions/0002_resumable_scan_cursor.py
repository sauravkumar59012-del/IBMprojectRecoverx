"""Add resumable scan page_cursor and drill unsupported_count.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-18 10:00:00.000000

"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("scans", sa.Column("page_cursor", sa.Text, nullable=True))
    op.add_column(
        "drills",
        sa.Column("unsupported_count", sa.Integer, nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("drills", "unsupported_count")
    op.drop_column("scans", "page_cursor")
