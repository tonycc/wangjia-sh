"""add render job queued status

Revision ID: 260518_render_job_queued
Revises: 260518_phone_hash
Create Date: 2026-05-18
"""

from collections.abc import Sequence

from alembic import op

revision: str = "260518_render_job_queued"
down_revision: str | None = "260518_phone_hash"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONSTRAINT_NAME = "ck_render_jobs_status"
OLD_STATUS_CHECK = (
    "status in ('CREATED', 'PLAN_RESOLVED', 'STRUCTURE_READY', 'RENDERING', "
    "'PARTIAL_READY', 'SUCCEEDED', 'FAILED', 'EXPIRED')"
)
NEW_STATUS_CHECK = (
    "status in ('CREATED', 'PLAN_RESOLVED', 'STRUCTURE_READY', 'QUEUED', "
    "'RENDERING', 'PARTIAL_READY', 'SUCCEEDED', 'FAILED', 'EXPIRED')"
)


def upgrade() -> None:
    with op.batch_alter_table("render_jobs") as batch_op:
        batch_op.drop_constraint(CONSTRAINT_NAME, type_="check")
        batch_op.create_check_constraint(CONSTRAINT_NAME, NEW_STATUS_CHECK)


def downgrade() -> None:
    op.execute("UPDATE render_jobs SET status = 'STRUCTURE_READY' WHERE status = 'QUEUED'")
    with op.batch_alter_table("render_jobs") as batch_op:
        batch_op.drop_constraint(CONSTRAINT_NAME, type_="check")
        batch_op.create_check_constraint(CONSTRAINT_NAME, OLD_STATUS_CHECK)
