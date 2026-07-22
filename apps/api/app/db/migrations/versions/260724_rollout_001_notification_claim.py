"""add idempotent render completion notification claim

Revision ID: 260724_rollout_001
Revises: 260723_shadow_001_reconcile
Create Date: 2026-07-24

ROLLOUT-001 requires a render job to notify the user at most once even when a
Celery message is delivered repeatedly. Existing rows deliberately remain NULL
so they can be claimed once after the upgrade.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260724_rollout_001"
down_revision: str | None = "260723_shadow_001_reconcile"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "render_jobs",
        sa.Column("render_done_notified_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("render_jobs", "render_done_notified_at")
