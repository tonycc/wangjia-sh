"""Design asset style bindings.

Revision ID: 260822_style_bindings
Revises: 260821_semantic_categories
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260822_style_bindings"
down_revision: str | None = "260821_semantic_categories"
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
        "design_asset_style_bindings",
        sa.Column("design_asset_id", sa.String(length=36), nullable=False),
        sa.Column("style_template_id", sa.String(length=36), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        *_audit_columns(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["design_asset_id"],
            ["design_assets.id"],
        ),
        sa.ForeignKeyConstraint(
            ["style_template_id"],
            ["style_templates.id"],
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "design_asset_id",
            "style_template_id",
            name="uq_design_asset_style_bindings",
        ),
    )
    op.create_index(
        "ix_design_asset_style_bindings_asset",
        "design_asset_style_bindings",
        ["tenant_id", "design_asset_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_design_asset_style_bindings_asset",
        table_name="design_asset_style_bindings",
    )
    op.drop_table("design_asset_style_bindings")
