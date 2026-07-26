"""create immutable render recovery decisions

Revision ID: 260726_recovery_decisions
Revises: 260726_render_quality_reports
Create Date: 2026-07-26
"""

import sqlalchemy as sa
from alembic import op

revision = "260726_recovery_decisions"
down_revision = "260726_render_quality_reports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "render_assets",
        "variant",
        existing_type=sa.String(32),
        server_default="ai_primary",
    )
    op.create_table(
        "render_recovery_decisions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("render_scene_id", sa.String(36), sa.ForeignKey("render_scenes.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_asset_id", sa.String(36), sa.ForeignKey("render_assets.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("policy_version", sa.String(64), nullable=False),
        sa.Column("policy_hash", sa.String(64), nullable=False),
        sa.Column("decision_hash", sa.String(64), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("reason_code", sa.String(96), nullable=False),
        sa.Column("decision_json", sa.JSON(), nullable=False),
        sa.Column("provenance_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("render_scene_id", "mode", "policy_hash", "decision_hash", name="uq_render_recovery_decisions_idem"),
    )
    op.create_index("ix_render_recovery_decisions_tenant_scene", "render_recovery_decisions", ["tenant_id", "render_scene_id"])
    op.create_table(
        "render_recovery_decision_reports",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("render_recovery_decision_id", sa.String(36), sa.ForeignKey("render_recovery_decisions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("render_quality_report_id", sa.String(36), sa.ForeignKey("render_quality_reports.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("render_recovery_decision_id", "render_quality_report_id", name="uq_render_recovery_decision_reports"),
    )


def downgrade() -> None:
    op.drop_table("render_recovery_decision_reports")
    op.drop_index("ix_render_recovery_decisions_tenant_scene", table_name="render_recovery_decisions")
    op.drop_table("render_recovery_decisions")
    op.alter_column(
        "render_assets",
        "variant",
        existing_type=sa.String(32),
        server_default="ai_enhanced",
    )
