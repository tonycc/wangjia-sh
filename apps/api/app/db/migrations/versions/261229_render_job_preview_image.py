"""Add preview_image_object_path column to render_jobs for real-time 3D comparison.

Revision ID: 261229_render_preview_image
Revises: 261228_quota_ledger_user_plan
Create Date: 2026-12-28 23:54:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "261229_render_preview_image"
down_revision: str | Sequence[str] | None = "261228_quota_ledger_user_plan"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "render_jobs",
        sa.Column("preview_image_object_path", sa.String(length=512), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("render_jobs", "preview_image_object_path")
