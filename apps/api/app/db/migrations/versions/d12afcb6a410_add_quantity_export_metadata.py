"""add quantity export metadata

Revision ID: d12afcb6a410
Revises: c8f920c73eb1
Create Date: 2026-06-22 02:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d12afcb6a410"
down_revision: str | None = "c8f920c73eb1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("quantities_exports", sa.Column("template", sa.String(length=32), nullable=True))
    op.add_column("quantities_exports", sa.Column("file_object_id", sa.String(length=256), nullable=True))
    op.add_column("quantities_exports", sa.Column("error_message", sa.Text(), nullable=True))
    op.add_column("quantities_exports", sa.Column("celery_task_id", sa.String(length=128), nullable=True))
    op.add_column("quantities_exports", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE quantities_exports SET template = 'detailed' WHERE template IS NULL")
    op.alter_column("quantities_exports", "template", nullable=False)


def downgrade() -> None:
    op.drop_column("quantities_exports", "completed_at")
    op.drop_column("quantities_exports", "celery_task_id")
    op.drop_column("quantities_exports", "error_message")
    op.drop_column("quantities_exports", "file_object_id")
    op.drop_column("quantities_exports", "template")
