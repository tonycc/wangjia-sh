"""add delivery/centralized/remark fields to products

产品导入(物料域 p1-ext-01)升级:交标清单中的「是否交付标准」「是否集采」
「备注」从拼接进 description 文本改为 products 表上的结构化列,
便于筛选与统计;存量数据不受影响(新增列均可空,默认 NULL)。

Revision ID: 260921_product_import_flags
Revises: 260914_asset_room_types
Create Date: 2026-09-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260921_product_import_flags"
down_revision: str | None = "260914_asset_room_types"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("materials_products") as batch_op:
        batch_op.add_column(sa.Column("is_delivery_standard", sa.Boolean(), nullable=True))
        batch_op.add_column(sa.Column("is_centralized", sa.Boolean(), nullable=True))
        batch_op.add_column(sa.Column("remark", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("materials_products") as batch_op:
        batch_op.drop_column("remark")
        batch_op.drop_column("is_centralized")
        batch_op.drop_column("is_delivery_standard")
