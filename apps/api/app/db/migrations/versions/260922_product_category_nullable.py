"""allow products.category_id to be null

产品导入流程调整(物料域 p1-ext-01):导入的物料行不再要求
在预览阶段指定类目,产品入库时 category_id 允许为 NULL,
后续在产品管理列表中批量维护类目。存量数据不受影响。

Revision ID: 260922_product_category_nullable
Revises: 260921_product_import_flags
Create Date: 2026-09-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260922_product_category_nullable"
down_revision: str | None = "260921_product_import_flags"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("materials_products") as batch_op:
        batch_op.alter_column(
            "category_id",
            existing_type=sa.String(36),
            nullable=True,
        )


def downgrade() -> None:
    # 回填 NULL 值前无法安全降级;存在空类目产品时回滚会失败,
    # 需先人工清理或补录类目再执行 downgrade。
    with op.batch_alter_table("materials_products") as batch_op:
        batch_op.alter_column(
            "category_id",
            existing_type=sa.String(36),
            nullable=False,
        )
