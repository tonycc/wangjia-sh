"""产品增加型号字段。

已有产品型号默认为空。回滚去掉这一列。

Revision ID: 261118_product_model
Revises: 261117_project_design_supplier
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "261118_product_model"
down_revision: str | None = "261117_project_design_supplier"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "materials_products",
        sa.Column("model", sa.String(length=128), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("materials_products", "model")
