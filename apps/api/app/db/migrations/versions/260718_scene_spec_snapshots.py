"""add scene_spec_snapshots and render_scenes.scene_spec_snapshot_id

Revision ID: 260718_scene_spec
Revises: 260713_scene_camera
Create Date: 2026-07-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260718_scene_spec"
down_revision: str | None = "260713_scene_camera"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "scene_spec_snapshots",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("structure_snapshot_id", sa.String(length=36), nullable=False),
        sa.Column("target_room_id", sa.String(length=128), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("canonical_rules_version", sa.String(length=64), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("canonical_json", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["structure_snapshot_id"],
            ["structure_snapshots.id"],
        ),
    )
    op.create_index(
        "ix_scene_spec_snapshots_tenant_id",
        "scene_spec_snapshots",
        ["tenant_id"],
    )
    op.create_index(
        "ix_scene_spec_snapshots_tenant_content_hash",
        "scene_spec_snapshots",
        ["tenant_id", "content_hash"],
    )
    op.add_column(
        "render_scenes",
        sa.Column("scene_spec_snapshot_id", sa.String(length=36), nullable=True),
    )
    op.create_foreign_key(
        "fk_render_scenes_scene_spec_snapshot_id",
        "render_scenes",
        "scene_spec_snapshots",
        ["scene_spec_snapshot_id"],
        ["id"],
    )
    op.create_unique_constraint(
        "uq_render_scenes_scene_spec_snapshot_id",
        "render_scenes",
        ["scene_spec_snapshot_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_render_scenes_scene_spec_snapshot_id",
        "render_scenes",
        type_="unique",
    )
    op.drop_constraint(
        "fk_render_scenes_scene_spec_snapshot_id",
        "render_scenes",
        type_="foreignkey",
    )
    op.drop_column("render_scenes", "scene_spec_snapshot_id")
    op.drop_index(
        "ix_scene_spec_snapshots_tenant_content_hash",
        table_name="scene_spec_snapshots",
    )
    op.drop_index(
        "ix_scene_spec_snapshots_tenant_id",
        table_name="scene_spec_snapshots",
    )
    op.drop_table("scene_spec_snapshots")
