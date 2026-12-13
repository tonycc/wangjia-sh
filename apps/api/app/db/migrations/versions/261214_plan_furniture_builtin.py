"""扩展 plan_furniture_items 支持内置 29 类 2D 家具入库（source_kind + 可空覆盖图片列）。

Revision ID: 261214_plan_furniture_builtin
Revises: 261213_add_plan_furniture_items
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "261214_plan_furniture_builtin"
down_revision: str | None = "261213_add_plan_furniture_items"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # SQLite batch 重建表前先删部分唯一索引，重建后再恢复
    op.drop_index("uq_plan_furniture_items_tenant_code", table_name="plan_furniture_items")
    with op.batch_alter_table("plan_furniture_items") as batch:
        batch.add_column(
            sa.Column(
                "source_kind",
                sa.String(length=16),
                nullable=False,
                server_default="custom",
            )
        )
        batch.alter_column("image_object_path", existing_type=sa.String(length=512), nullable=True)
        batch.alter_column("image_content_hash", existing_type=sa.String(length=64), nullable=True)
        batch.alter_column("image_byte_size", existing_type=sa.Integer(), nullable=True)
        batch.alter_column("image_width_px", existing_type=sa.Integer(), nullable=True)
        batch.alter_column("image_height_px", existing_type=sa.Integer(), nullable=True)
    op.create_index(
        "uq_plan_furniture_items_tenant_code",
        "plan_furniture_items",
        ["tenant_id", "code"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
        sqlite_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_plan_furniture_items_tenant_source",
        "plan_furniture_items",
        ["tenant_id", "source_kind"],
    )


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM plan_furniture_items WHERE source_kind = 'builtin'"))
    op.drop_index("ix_plan_furniture_items_tenant_source", table_name="plan_furniture_items")
    op.drop_index("uq_plan_furniture_items_tenant_code", table_name="plan_furniture_items")
    with op.batch_alter_table("plan_furniture_items") as batch:
        batch.alter_column("image_object_path", existing_type=sa.String(length=512), nullable=False)
        batch.alter_column("image_content_hash", existing_type=sa.String(length=64), nullable=False)
        batch.alter_column("image_byte_size", existing_type=sa.Integer(), nullable=False)
        batch.alter_column("image_width_px", existing_type=sa.Integer(), nullable=False)
        batch.alter_column("image_height_px", existing_type=sa.Integer(), nullable=False)
        batch.drop_column("source_kind")
    op.create_index(
        "uq_plan_furniture_items_tenant_code",
        "plan_furniture_items",
        ["tenant_id", "code"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
        sqlite_where=sa.text("deleted_at IS NULL"),
    )
