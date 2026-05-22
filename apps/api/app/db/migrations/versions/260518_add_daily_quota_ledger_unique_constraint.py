"""add daily quota ledger unique constraint

Revision ID: 260518_quota_unique
Revises: 853441a9030a
Create Date: 2026-05-18
"""

from collections.abc import Sequence

from alembic import op

revision: str = "260518_quota_unique"
down_revision: str | None = "853441a9030a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONSTRAINT_NAME = "uq_daily_quota_ledger_user_date_render_job"


def upgrade() -> None:
    with op.batch_alter_table("daily_quota_ledger") as batch_op:
        batch_op.create_unique_constraint(
            CONSTRAINT_NAME,
            ["user_id", "quota_date", "render_job_id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("daily_quota_ledger") as batch_op:
        batch_op.drop_constraint(CONSTRAINT_NAME, type_="unique")
