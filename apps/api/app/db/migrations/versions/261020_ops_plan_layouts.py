"""运营户型布局按酷家乐户型与结构内容保存，不挂到结构快照行上。

Revision ID: 261020_ops_plan_layouts
Revises: 261019_product_primary_image

回滚只删除布局表，不改结构快照。
"""

import sqlalchemy as sa
from alembic import op

revision = "261020_ops_plan_layouts"
down_revision = "261019_product_primary_image"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ops_plan_layouts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("kujiale_plan_id", sa.String(length=128), nullable=False),
        sa.Column("structure_content_hash", sa.String(length=16), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("version >= 1", name="ck_ops_plan_layouts_version_positive"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "kujiale_plan_id",
            "structure_content_hash",
            name="uq_ops_plan_layouts_plan_structure",
        ),
    )


def downgrade() -> None:
    op.drop_table("ops_plan_layouts")
