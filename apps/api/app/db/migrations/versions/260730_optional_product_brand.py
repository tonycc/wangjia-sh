"""allow products without a brand

Revision ID: 260730_optional_product_brand
Revises: 260730_material_tags
Create Date: 2026-07-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260730_optional_product_brand"
down_revision: str | None = "260730_material_tags"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("materials_products") as batch_op:
        batch_op.alter_column(
            "brand_id",
            existing_type=sa.String(length=36),
            nullable=True,
        )


def downgrade() -> None:
    with op.batch_alter_table("materials_products") as batch_op:
        batch_op.alter_column(
            "brand_id",
            existing_type=sa.String(length=36),
            nullable=False,
        )
