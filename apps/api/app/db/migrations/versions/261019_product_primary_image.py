"""为材料产品增加可空主图对象键；已有产品保持无主图。

Revision ID: 261019_product_primary_image
Revises: 261019_identity_phone_login

回滚只移除图片引用列，不删除产品数据或对象存储中的图片。
"""

import sqlalchemy as sa
from alembic import op

revision = "261019_product_primary_image"
down_revision = "261019_identity_phone_login"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "materials_products",
        sa.Column("primary_image_key", sa.String(length=512), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("materials_products", "primary_image_key")
