"""add camera_params to render_scenes

Revision ID: 260713_scene_camera
Revises: 260711_scene_failure_attr
Create Date: 2026-07-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260713_scene_camera"
down_revision: str | None = "260711_scene_failure_attr"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "render_scenes",
        sa.Column("camera_params", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("render_scenes", "camera_params")
