"""add plugin quantity tag to quantity components

Revision ID: 260808_qty_component_tag
Revises: 260807_qty_model_meta
Create Date: 2026-08-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260808_qty_component_tag"
down_revision: str | None = "260807_qty_model_meta"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "quantities_components",
        sa.Column("quantity_tag", sa.String(length=128), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("quantities_components", "quantity_tag")
