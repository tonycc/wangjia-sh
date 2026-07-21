"""add compiled_scene_artifacts table

Revision ID: 260718_compiled_scene
Revises: 260718_style_kit
Create Date: 2026-07-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260718_compiled_scene"
down_revision: str | None = "260718_style_kit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "compiled_scene_artifacts",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("scene_spec_snapshot_id", sa.String(length=36), nullable=False),
        sa.Column("artifact_kind", sa.String(length=32), nullable=False),
        sa.Column("compiler_version", sa.String(length=64), nullable=False),
        sa.Column("scene_spec_content_hash", sa.String(length=64), nullable=False),
        sa.Column("asset_bindings_hash", sa.String(length=64), nullable=False),
        sa.Column("compile_input_hash", sa.String(length=64), nullable=False),
        sa.Column("glb_object_path", sa.String(length=512), nullable=False),
        sa.Column("glb_content_hash", sa.String(length=64), nullable=False),
        sa.Column("glb_byte_size", sa.Integer(), nullable=False),
        sa.Column("glb_content_type", sa.String(length=128), nullable=False),
        sa.Column("manifest_object_path", sa.String(length=512), nullable=False),
        sa.Column("manifest_canonical_json", sa.Text(), nullable=False),
        sa.Column("manifest_content_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["scene_spec_snapshot_id"],
            ["scene_spec_snapshots.id"],
        ),
        sa.UniqueConstraint(
            "scene_spec_snapshot_id",
            "artifact_kind",
            "compiler_version",
            name="uq_compiled_scene_artifacts_snapshot_kind_version",
        ),
    )
    op.create_index(
        "ix_compiled_scene_artifacts_tenant_id",
        "compiled_scene_artifacts",
        ["tenant_id"],
    )
    op.create_index(
        "ix_compiled_scene_artifacts_tenant_snapshot",
        "compiled_scene_artifacts",
        ["tenant_id", "scene_spec_snapshot_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_compiled_scene_artifacts_tenant_snapshot",
        table_name="compiled_scene_artifacts",
    )
    op.drop_index(
        "ix_compiled_scene_artifacts_tenant_id",
        table_name="compiled_scene_artifacts",
    )
    op.drop_table("compiled_scene_artifacts")
