"""add render scene lease fields

Revision ID: f7a2c1b9d3e5
Revises: 260630_ai_models
Create Date: 2026-07-06 12:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f7a2c1b9d3e5"
down_revision: str | None = "260630_ai_models"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("render_scenes", sa.Column("claim_token", sa.String(length=36), nullable=True))
    op.add_column(
        "render_scenes", sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "render_scenes", sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "render_scenes", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index(
        "ix_render_scenes_status_lease",
        "render_scenes",
        ["status", "lease_expires_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_render_scenes_status_lease", table_name="render_scenes")
    op.drop_column("render_scenes", "lease_expires_at")
    op.drop_column("render_scenes", "heartbeat_at")
    op.drop_column("render_scenes", "claimed_at")
    op.drop_column("render_scenes", "claim_token")
