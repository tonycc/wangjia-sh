"""add ledger entry_type, idempotency_key, reverses_entry_id

Revision ID: a3b8d5e7f912
Revises: f7a2c1b9d3e5
Create Date: 2026-07-06
"""

import sqlalchemy as sa
from alembic import op

revision = "a3b8d5e7f912"
down_revision = "f7a2c1b9d3e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "daily_quota_ledger",
        sa.Column("entry_type", sa.String(16), nullable=False, server_default="debit"),
    )
    op.add_column(
        "daily_quota_ledger",
        sa.Column("idempotency_key", sa.String(128), nullable=True),
    )
    op.add_column(
        "daily_quota_ledger",
        sa.Column("reverses_entry_id", sa.String(36), nullable=True),
    )

    op.execute(
        "UPDATE daily_quota_ledger SET idempotency_key = 'debit:' || render_job_id "
        "WHERE render_job_id IS NOT NULL AND idempotency_key IS NULL"
    )

    op.drop_constraint(
        "uq_daily_quota_ledger_user_date_render_job",
        "daily_quota_ledger",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_daily_quota_ledger_user_date_job_type",
        "daily_quota_ledger",
        ["user_id", "quota_date", "render_job_id", "entry_type"],
    )
    op.create_unique_constraint(
        "uq_daily_quota_ledger_idempotency_key",
        "daily_quota_ledger",
        ["idempotency_key"],
    )
    op.create_unique_constraint(
        "uq_daily_quota_ledger_reverses_entry",
        "daily_quota_ledger",
        ["reverses_entry_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_daily_quota_ledger_reverses_entry",
        "daily_quota_ledger",
        type_="unique",
    )
    op.drop_constraint(
        "uq_daily_quota_ledger_idempotency_key",
        "daily_quota_ledger",
        type_="unique",
    )
    op.drop_constraint(
        "uq_daily_quota_ledger_user_date_job_type",
        "daily_quota_ledger",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_daily_quota_ledger_user_date_render_job",
        "daily_quota_ledger",
        ["user_id", "quota_date", "render_job_id"],
    )
    op.drop_column("daily_quota_ledger", "reverses_entry_id")
    op.drop_column("daily_quota_ledger", "idempotency_key")
    op.drop_column("daily_quota_ledger", "entry_type")
