"""add plugin model version and update content metadata

Revision ID: 260807_qty_model_meta
Revises: 260806_qty_sync_meta
Create Date: 2026-08-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260807_qty_model_meta"
down_revision: str | None = "260806_qty_sync_meta"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "quantities_model_versions",
        sa.Column("model_version_no", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "quantities_model_versions",
        sa.Column("update_content", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("quantities_model_versions", "update_content")
    op.drop_column("quantities_model_versions", "model_version_no")
