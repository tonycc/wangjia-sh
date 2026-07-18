"""add StyleKit columns to style_templates

Revision ID: 260718_style_kit
Revises: 260718_design_asset
Create Date: 2026-07-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260718_style_kit"
down_revision: str | None = "260718_design_asset"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "style_templates",
        sa.Column("style_kit_schema_version", sa.Integer(), nullable=True),
    )
    op.add_column(
        "style_templates",
        sa.Column("style_kit_revision", sa.Integer(), nullable=True),
    )
    op.add_column(
        "style_templates",
        sa.Column("style_kit_config", sa.JSON(), nullable=True),
    )
    op.add_column(
        "style_templates",
        sa.Column("style_kit_content_hash", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("style_templates", "style_kit_content_hash")
    op.drop_column("style_templates", "style_kit_config")
    op.drop_column("style_templates", "style_kit_revision")
    op.drop_column("style_templates", "style_kit_schema_version")
