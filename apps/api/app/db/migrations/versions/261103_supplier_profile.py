"""供应商在库情况与年度标单位。

Revision ID: 261103_supplier_profile
Revises: 261102_brand_parties

已有供应商默认视为在库，不是年度标单位。回滚只删除这两个字段。
"""

import sqlalchemy as sa
from alembic import op

revision = "261103_supplier_profile"
down_revision = "261102_brand_parties"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "brand_parties",
        sa.Column(
            "stock_status",
            sa.String(length=16),
            nullable=False,
            server_default="in_stock",
        ),
    )
    op.add_column(
        "brand_parties",
        sa.Column(
            "is_annual_standard",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("brand_parties", "is_annual_standard")
    op.drop_column("brand_parties", "stock_status")
