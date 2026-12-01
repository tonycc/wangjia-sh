"""产品增加有效期字段（valid_until）。

已有产品有效期默认为空（不限期）。回滚去掉该列与索引。

Revision ID: 261120_product_valid_until
Revises: 261119_granular_tenant_modules
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "261120_product_valid_until"
down_revision: str | None = "261119_granular_tenant_modules"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "materials_products",
        sa.Column("valid_until", sa.Date(), nullable=True),
    )
    op.create_index(
        "ix_products_tenant_valid_until",
        "materials_products",
        ["tenant_id", "valid_until"],
    )


def downgrade() -> None:
    op.drop_index("ix_products_tenant_valid_until", table_name="materials_products")
    op.drop_column("materials_products", "valid_until")
