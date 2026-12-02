"""算量组件增加算量策略（strategy）与置信度（confidence）字段。

已有算量组件记录对应列默认为空，不影响历史数据读取。回滚移除两列。

Revision ID: 261121_quantity_comp_strategy
Revises: 261120_product_valid_until
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "261121_quantity_comp_strategy"
down_revision: str | None = "261120_product_valid_until"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "quantities_components",
        sa.Column("strategy", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "quantities_components",
        sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("quantities_components", "confidence")
    op.drop_column("quantities_components", "strategy")
