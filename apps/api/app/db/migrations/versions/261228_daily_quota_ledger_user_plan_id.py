"""Add missing user_plan_id column to daily_quota_ledger.

Revision ID: 261228_quota_ledger_user_plan
Revises: 261227_direct_render_expand
Create Date: 2026-12-28 17:28:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "261228_quota_ledger_user_plan"
down_revision: str | Sequence[str] | None = "261227_direct_render_expand"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "daily_quota_ledger",
        sa.Column("user_plan_id", sa.String(length=36), nullable=True),
    )
    op.create_index(
        "ix_daily_quota_ledger_user_plan_id",
        "daily_quota_ledger",
        ["user_plan_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_daily_quota_ledger_user_plan_id", table_name="daily_quota_ledger")
    op.drop_column("daily_quota_ledger", "user_plan_id")
