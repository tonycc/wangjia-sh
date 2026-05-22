"""add render job idempotency key

Revision ID: 260518_render_job_idem
Revises: 260518_quota_unique
Create Date: 2026-05-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260518_render_job_idem"
down_revision: str | None = "260518_quota_unique"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONSTRAINT_NAME = "uq_render_jobs_user_idempotency_key"


def upgrade() -> None:
    with op.batch_alter_table("render_jobs") as batch_op:
        batch_op.add_column(sa.Column("idempotency_key", sa.String(length=128), nullable=True))
        batch_op.create_unique_constraint(
            CONSTRAINT_NAME,
            ["user_id", "idempotency_key"],
        )


def downgrade() -> None:
    with op.batch_alter_table("render_jobs") as batch_op:
        batch_op.drop_constraint(CONSTRAINT_NAME, type_="unique")
        batch_op.drop_column("idempotency_key")
