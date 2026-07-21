"""add semantic_tags_json to pbr_material_assets

Revision ID: 260718_pbr_tags
Revises: 260718_compiled_scene
Create Date: 2026-07-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260718_pbr_tags"
down_revision: str | None = "260718_compiled_scene"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "pbr_material_assets",
        sa.Column("semantic_tags_json", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("pbr_material_assets", "semantic_tags_json")
