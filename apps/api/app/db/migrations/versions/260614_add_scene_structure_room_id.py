"""add structure_room_id to render_scenes

Revision ID: 260614_scene_room_id
Revises: 260612_drop_legacy_admin
Create Date: 2026-06-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260614_scene_room_id"
down_revision: str | None = "260612_drop_legacy_admin"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "render_scenes",
        sa.Column("structure_room_id", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("render_scenes", "structure_room_id")
