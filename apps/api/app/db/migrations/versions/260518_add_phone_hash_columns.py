"""add phone hash columns

Revision ID: 260518_phone_hash
Revises: 260518_render_job_idem
Create Date: 2026-05-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260518_phone_hash"
down_revision: str | None = "260518_render_job_idem"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("phone_hash", sa.String(length=64), nullable=True))

    with op.batch_alter_table("consult_leads") as batch_op:
        batch_op.add_column(sa.Column("phone_hash", sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("consult_leads") as batch_op:
        batch_op.drop_column("phone_hash")

    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("phone_hash")
