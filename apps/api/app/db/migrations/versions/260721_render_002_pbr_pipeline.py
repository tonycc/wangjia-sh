"""add RENDER-002 pbr pipeline identity columns

Revision ID: 260721_render_002
Revises: 260718_pbr_tags
Create Date: 2026-07-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260721_render_002"
down_revision: str | None = "260718_pbr_tags"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "design_assets",
        sa.Column("canonical_frame_version", sa.Integer(), nullable=True),
    )
    op.add_column(
        "design_assets",
        sa.Column("source_to_canonical_matrix_json", sa.JSON(), nullable=True),
    )
    op.add_column(
        "design_assets",
        sa.Column("canonical_bounds_json", sa.JSON(), nullable=True),
    )
    op.add_column(
        "design_assets",
        sa.Column("canonical_forward_axis", sa.String(length=8), nullable=True),
    )

    op.add_column(
        "render_jobs",
        sa.Column("render_strategy", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "render_jobs",
        sa.Column("renderer_config_snapshot_json", sa.JSON(), nullable=True),
    )

    op.add_column(
        "render_assets",
        sa.Column(
            "variant",
            sa.String(length=32),
            nullable=False,
            server_default="ai_enhanced",
        ),
    )
    op.add_column(
        "render_assets",
        sa.Column("object_path", sa.String(length=512), nullable=True),
    )
    op.add_column(
        "render_assets",
        sa.Column("content_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "render_assets",
        sa.Column("render_input_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "render_assets",
        sa.Column("renderer_config_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "render_assets",
        sa.Column("mime_type", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "render_assets",
        sa.Column("provenance_manifest_json", sa.JSON(), nullable=True),
    )
    op.create_index(
        "ix_render_assets_scene_variant_hash",
        "render_assets",
        ["render_scene_id", "variant", "content_hash"],
    )
    op.create_unique_constraint(
        "uq_render_assets_scene_variant_input_renderer",
        "render_assets",
        ["render_scene_id", "variant", "render_input_hash", "renderer_config_hash"],
    )

    op.add_column(
        "render_attempts",
        sa.Column("compiled_scene_artifact_id", sa.String(length=36), nullable=True),
    )
    op.add_column(
        "render_attempts",
        sa.Column("input_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "render_attempts",
        sa.Column("renderer_config_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "render_attempts",
        sa.Column("output_manifest_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "render_attempts",
        sa.Column("runtime_version_json", sa.JSON(), nullable=True),
    )
    op.create_foreign_key(
        "fk_render_attempts_compiled_scene_artifact_id",
        "render_attempts",
        "compiled_scene_artifacts",
        ["compiled_scene_artifact_id"],
        ["id"],
    )
    op.create_index(
        "ix_render_attempts_scene_type_input",
        "render_attempts",
        ["render_scene_id", "attempt_type", "input_hash"],
    )


def downgrade() -> None:
    op.drop_index("ix_render_attempts_scene_type_input", table_name="render_attempts")
    op.drop_constraint(
        "fk_render_attempts_compiled_scene_artifact_id",
        "render_attempts",
        type_="foreignkey",
    )
    op.drop_column("render_attempts", "runtime_version_json")
    op.drop_column("render_attempts", "output_manifest_hash")
    op.execute("ALTER TABLE render_attempts DROP COLUMN IF EXISTS renderer_config_hash")
    op.drop_column("render_attempts", "input_hash")
    op.drop_column("render_attempts", "compiled_scene_artifact_id")

    op.execute(
        "ALTER TABLE render_assets "
        "DROP CONSTRAINT IF EXISTS uq_render_assets_scene_variant_input_renderer"
    )
    op.drop_index("ix_render_assets_scene_variant_hash", table_name="render_assets")
    op.drop_column("render_assets", "provenance_manifest_json")
    op.drop_column("render_assets", "mime_type")
    op.execute("ALTER TABLE render_assets DROP COLUMN IF EXISTS renderer_config_hash")
    op.execute("ALTER TABLE render_assets DROP COLUMN IF EXISTS render_input_hash")
    op.drop_column("render_assets", "content_hash")
    op.drop_column("render_assets", "object_path")
    op.drop_column("render_assets", "variant")

    op.drop_column("render_jobs", "renderer_config_snapshot_json")
    op.drop_column("render_jobs", "render_strategy")

    op.drop_column("design_assets", "canonical_forward_axis")
    op.drop_column("design_assets", "canonical_bounds_json")
    op.drop_column("design_assets", "source_to_canonical_matrix_json")
    op.drop_column("design_assets", "canonical_frame_version")
