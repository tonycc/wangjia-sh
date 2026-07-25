"""remove PBR, Blender and shadow runtime schema

Revision ID: 260724_ai_render_cleanup
Revises: 260724_rollout_001
Create Date: 2026-07-24

The system has not launched. This destructive migration removes schemas that
only supported the retired PBR/Blender and dual-pipeline shadow paths. Generic
compiled preview artifacts remain available for the AI control-image roadmap.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "260724_ai_render_cleanup"
down_revision: str | None = "260724_rollout_001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_table("shadow_evaluation_cases")
    op.drop_table("shadow_evaluation_runs")
    op.drop_table("material_asset_bindings")
    op.drop_table("pbr_material_assets")
    op.drop_constraint(
        "fk_render_attempts_compiled_scene_artifact_id",
        "render_attempts",
        type_="foreignkey",
    )
    op.drop_column("render_attempts", "compiled_scene_artifact_id")
    op.drop_column("render_jobs", "render_strategy")


def downgrade() -> None:
    """Destructive cleanup is intentionally forward-only for the unlaunched system."""
    raise RuntimeError(
        "AI-RENDER-CLEANUP-001 is destructive; restore the PBR checkpoint branch "
        "and rebuild the development database instead of downgrading this revision."
    )
