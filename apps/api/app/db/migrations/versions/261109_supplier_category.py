"""供应商增加分类：产品供应商、设计供应商。

已有供应商默认归为产品供应商。回滚只删除该字段。

Revision ID: 261109_supplier_category
Revises: 261108_navigation_permission
"""

import sqlalchemy as sa
from alembic import op

revision = "261109_supplier_category"
down_revision = "261108_navigation_permission"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "brand_parties",
        sa.Column(
            "supplier_category",
            sa.String(length=16),
            nullable=False,
            server_default="product",
        ),
    )


def downgrade() -> None:
    op.drop_column("brand_parties", "supplier_category")
