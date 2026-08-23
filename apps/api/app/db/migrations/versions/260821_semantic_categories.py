"""Customizable design-asset semantic categories.

Revision ID: 260821_semantic_categories
Revises: 260816_retire_design_lods
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "260821_semantic_categories"
down_revision: str | None = "260816_retire_design_lods"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _audit_columns() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "design_asset_semantic_categories",
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=64), nullable=False),
        sa.Column("layout_category", sa.String(length=64), nullable=True),
        sa.Column("aliases_json", sa.JSON(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        *_audit_columns(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "code",
            name="uq_design_asset_semantic_categories_code",
        ),
    )
    op.create_index(
        "ix_design_asset_semantic_categories_tenant",
        "design_asset_semantic_categories",
        ["tenant_id", "enabled"],
    )
    op.create_index(
        "ix_design_asset_semantic_categories_tenant_id",
        "design_asset_semantic_categories",
        ["tenant_id"],
    )

    # 快照迁移时刻的全局类别种子，不依赖运行时模型/种子函数，保证从空库可重放
    seed_table = sa.table(
        "design_asset_semantic_categories",
        sa.column("tenant_id", sa.String),
        sa.column("id", sa.String),
        sa.column("code", sa.String),
        sa.column("label", sa.String),
        sa.column("layout_category", sa.String),
        sa.column("aliases_json", sa.JSON),
        sa.column("enabled", sa.Boolean),
        sa.column("sort_order", sa.Integer),
        sa.column("created_at", sa.DateTime),
        sa.column("updated_at", sa.DateTime),
        sa.column("version", sa.Integer),
    )
    # (code, label, layout_category, aliases, sort_order) —— 迁移时刻快照
    seed_rows = (
        ("sofa", "沙发", "sofa", [], 10),
        ("chair", "椅子", "chair", [], 20),
        ("coffee_table", "茶几", "coffee_table", [], 30),
        ("table", "桌类（通用）", "table", [], 40),
        ("tv_stand", "电视柜", "tv_stand", [], 50),
        ("bed", "床", "bed", [], 60),
        ("nightstand", "床头柜", "nightstand", [], 70),
        ("wardrobe", "衣柜", "wardrobe", ["closet"], 80),
        ("dining", "餐桌椅", "dining", [], 90),
        ("sideboard", "餐边柜", "sideboard", [], 100),
        ("vanity", "浴室柜", "vanity", [], 110),
        ("lighting", "灯具", "lighting", ["lamp"], 120),
        ("toilet", "马桶", "toilet", ["bathroom"], 130),
    )
    now = datetime.now(UTC)
    op.bulk_insert(
        seed_table,
        [
            {
                "tenant_id": "*",
                "id": f"semantic-category-{code}",
                "code": code,
                "label": label,
                "layout_category": layout_category,
                "aliases_json": aliases,
                "enabled": True,
                "sort_order": sort_order,
                "created_at": now,
                "updated_at": now,
                "version": 1,
            }
            for code, label, layout_category, aliases, sort_order in seed_rows
        ],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_design_asset_semantic_categories_tenant_id",
        table_name="design_asset_semantic_categories",
    )
    op.drop_index(
        "ix_design_asset_semantic_categories_tenant",
        table_name="design_asset_semantic_categories",
    )
    op.drop_table("design_asset_semantic_categories")
