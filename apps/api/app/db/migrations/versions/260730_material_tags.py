"""add customizable material tags

Revision ID: 260730_material_tags
Revises: 260730_style_reference_assets
Create Date: 2026-07-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260730_material_tags"
down_revision: str | None = "260730_style_reference_assets"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "materials_tag_groups",
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "code", name="uq_tag_groups_tenant_code"
        ),
    )
    op.create_index(
        "ix_materials_tag_groups_tenant_id",
        "materials_tag_groups",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_tag_groups_tenant_sort",
        "materials_tag_groups",
        ["tenant_id", "sort_order"],
        unique=False,
    )
    op.create_table(
        "materials_tags",
        sa.Column("group_id", sa.String(length=36), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["group_id"], ["materials_tag_groups.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_tags_tenant_code"),
    )
    op.create_index(
        "ix_materials_tags_tenant_id",
        "materials_tags",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_tags_tenant_group_sort",
        "materials_tags",
        ["tenant_id", "group_id", "sort_order"],
        unique=False,
    )
    op.create_table(
        "materials_product_tags",
        sa.Column("product_id", sa.String(length=36), nullable=False),
        sa.Column("tag_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["product_id"], ["materials_products.id"]),
        sa.ForeignKeyConstraint(["tag_id"], ["materials_tags.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "product_id", "tag_id", name="uq_product_tags_product_tag"
        ),
    )
    op.create_index(
        "ix_materials_product_tags_tenant_id",
        "materials_product_tags",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_product_tags_tenant_tag",
        "materials_product_tags",
        ["tenant_id", "tag_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_product_tags_tenant_tag", table_name="materials_product_tags"
    )
    op.drop_index(
        "ix_materials_product_tags_tenant_id",
        table_name="materials_product_tags",
    )
    op.drop_table("materials_product_tags")
    op.drop_index("ix_tags_tenant_group_sort", table_name="materials_tags")
    op.drop_index("ix_materials_tags_tenant_id", table_name="materials_tags")
    op.drop_table("materials_tags")
    op.drop_index(
        "ix_tag_groups_tenant_sort", table_name="materials_tag_groups"
    )
    op.drop_index(
        "ix_materials_tag_groups_tenant_id",
        table_name="materials_tag_groups",
    )
    op.drop_table("materials_tag_groups")
