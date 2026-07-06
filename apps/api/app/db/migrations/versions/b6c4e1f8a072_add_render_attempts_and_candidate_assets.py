"""add render_attempts, render_assets.status, render_scenes.selected_asset_id

Revision ID: b6c4e1f8a072
Revises: a3b8d5e7f912
Create Date: 2026-07-06
"""

import sqlalchemy as sa
from alembic import op

revision = "b6c4e1f8a072"
down_revision = "a3b8d5e7f912"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "render_attempts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("render_scene_id", sa.String(36), sa.ForeignKey("render_scenes.id"), nullable=False),
        sa.Column("attempt_type", sa.String(16), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("model_protocol", sa.String(32), nullable=True),
        sa.Column("model_name", sa.String(128), nullable=True),
        sa.Column("model_params_json", sa.JSON(), nullable=True),
        sa.Column("prompt", sa.Text(), nullable=True),
        sa.Column("negative_prompt", sa.Text(), nullable=True),
        sa.Column("control_image_hash", sa.String(64), nullable=True),
        sa.Column("seed", sa.Integer(), nullable=True),
        sa.Column("provider_request_id", sa.String(128), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("usage_json", sa.JSON(), nullable=True),
        sa.Column("unit_price_snapshot_json", sa.JSON(), nullable=True),
        sa.Column("asset_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "render_scene_id",
            "attempt_type",
            "attempt_no",
            name="uq_render_attempts_scene_type_no",
        ),
    )
    op.create_index(
        "ix_render_attempts_scene",
        "render_attempts",
        ["render_scene_id"],
    )

    op.add_column(
        "render_assets",
        sa.Column("status", sa.String(16), nullable=False, server_default="selected"),
    )
    op.add_column(
        "render_scenes",
        sa.Column("selected_asset_id", sa.String(36), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("render_scenes", "selected_asset_id")
    op.drop_column("render_assets", "status")
    op.drop_index("ix_render_attempts_scene", table_name="render_attempts")
    op.drop_table("render_attempts")
