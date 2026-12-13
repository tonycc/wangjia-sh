"""新增 2D 家具库表 plan_furniture_items（支持人工上传透明 WebP + 可选关联 3D 资产 + 拉伸模式）。

Revision ID: 261213_add_plan_furniture_items
Revises: 261205_workflow_scoped_flows
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "261213_add_plan_furniture_items"
down_revision: str | None = "261205_workflow_scoped_flows"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "plan_furniture_items",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("semantic_category", sa.String(length=64), nullable=False),
        sa.Column("space_group", sa.String(length=32), nullable=False),
        sa.Column("width_mm", sa.Integer(), nullable=False),
        sa.Column("depth_mm", sa.Integer(), nullable=False),
        sa.Column("height_mm", sa.Integer(), nullable=False),
        sa.Column(
            "resize_mode",
            sa.String(length=16),
            nullable=False,
            server_default="proportional",
        ),
        sa.Column(
            "design_asset_id",
            sa.String(length=36),
            sa.ForeignKey("design_assets.id"),
            nullable=True,
        ),
        sa.Column("image_object_path", sa.String(length=512), nullable=False),
        sa.Column("image_content_hash", sa.String(length=64), nullable=False),
        sa.Column("image_byte_size", sa.Integer(), nullable=False),
        sa.Column("image_width_px", sa.Integer(), nullable=False),
        sa.Column("image_height_px", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="draft"),
    )
    op.create_index("ix_plan_furniture_items_tenant_id", "plan_furniture_items", ["tenant_id"])
    op.create_index(
        "uq_plan_furniture_items_tenant_code",
        "plan_furniture_items",
        ["tenant_id", "code"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
        sqlite_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_plan_furniture_items_tenant_status",
        "plan_furniture_items",
        ["tenant_id", "status"],
    )
    op.create_index(
        "ix_plan_furniture_items_tenant_category",
        "plan_furniture_items",
        ["tenant_id", "semantic_category"],
    )


def downgrade() -> None:
    op.drop_index("ix_plan_furniture_items_tenant_category", table_name="plan_furniture_items")
    op.drop_index("ix_plan_furniture_items_tenant_status", table_name="plan_furniture_items")
    op.drop_index("uq_plan_furniture_items_tenant_code", table_name="plan_furniture_items")
    op.drop_index("ix_plan_furniture_items_tenant_id", table_name="plan_furniture_items")
    op.drop_table("plan_furniture_items")
