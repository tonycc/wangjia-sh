"""store designer account on quantity sync records

Revision ID: 260809_qty_sync_designer
Revises: 260808_qty_component_tag
Create Date: 2026-08-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260809_qty_sync_designer"
down_revision: str | None = "260808_qty_component_tag"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "quantities_model_versions",
        sa.Column("designer_account", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "quantities_sync_failures",
        sa.Column("designer_account", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("quantities_sync_failures", "designer_account")
    op.drop_column("quantities_model_versions", "designer_account")
