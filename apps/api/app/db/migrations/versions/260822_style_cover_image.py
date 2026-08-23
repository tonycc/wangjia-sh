"""Add cover_reference_asset_id to style_templates.

小程序风格选择页展示图：每个风格模板可指定一张风格参考图作为封面。

Revision ID: 260822_style_cover_image
Revises: 260822_drop_style_ref_review
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260822_style_cover_image"
down_revision: str | None = "260822_drop_style_ref_review"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "style_templates",
        sa.Column(
            "cover_reference_asset_id",
            sa.String(length=36),
            sa.ForeignKey(
                "style_reference_assets.id",
                ondelete="SET NULL",
            ),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("style_templates", "cover_reference_asset_id")
