"""add SHADOW-001 shadow evaluation run/case tables

新增双轨影子评测的 run 与 case 表。评测/准入任务，不触达正式 AI 主链、配额、
selected 资产、任务状态和通知。case 幂等键覆盖 run + scene + snapshot。

关键完整性约束（代码审核修复）：
- 活动 run 唯一性由 partial unique index 在数据库层保证（消除先查后插竞态）；
- case 证据字段对正式 scene/snapshot/attempt/asset 建立外键，杜绝悬空配对；
- 成本 unknown 一致性约束：``*_cost_unknown = (*_cost IS NULL)``，NULL 成本即 unknown。

Revision ID: 260722_shadow_001
Revises: 260721_render_002
Create Date: 2026-07-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260722_shadow_001"
down_revision: str | None = "260721_render_002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "shadow_evaluation_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.Column("config_hash", sa.String(length=64), nullable=False),
        sa.Column("sample_window_end_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sealed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=64), nullable=True),
        sa.Column("report_object_path", sa.String(length=512), nullable=True),
        sa.Column("report_hash", sa.String(length=64), nullable=True),
        sa.Column("decision", sa.String(length=16), nullable=True),
        sa.Column("decision_reasons_json", sa.JSON(), nullable=True),
        sa.Column("summary_json", sa.JSON(), nullable=True),
        sa.Column(
            "isolation_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "isolation_violated",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("isolation_evidence_hash", sa.String(length=64), nullable=True),
        sa.Column(
            "fixture_regression_pass_rate",
            sa.Numeric(precision=5, scale=4),
            nullable=True,
        ),
        sa.Column(
            "fixture_regression_report_hash", sa.String(length=64), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "status in ('DRAFT', 'SAMPLE_FROZEN', 'EVALUATING', 'SEALED', 'CANCELLED')",
            name="ck_shadow_eval_runs_status",
        ),
        sa.CheckConstraint(
            "decision is null or decision in ('GO', 'EXTEND', 'NO_GO')",
            name="ck_shadow_eval_runs_decision",
        ),
    )
    op.create_index(
        "ix_shadow_eval_runs_tenant_id",
        "shadow_evaluation_runs",
        ["tenant_id"],
    )
    op.create_index(
        "ix_shadow_eval_runs_tenant_config",
        "shadow_evaluation_runs",
        ["tenant_id", "config_hash"],
    )
    # 活动 run 唯一性（#6）：partial unique index 仅约束活动状态集合。
    op.create_index(
        "uq_shadow_eval_runs_active_tenant_config",
        "shadow_evaluation_runs",
        ["tenant_id", "config_hash"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ('DRAFT', 'SAMPLE_FROZEN', 'EVALUATING')"
        ),
    )

    op.create_table(
        "shadow_evaluation_cases",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("run_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("render_job_id", sa.String(length=36), nullable=True),
        sa.Column("render_scene_id", sa.String(length=36), nullable=False),
        sa.Column("scene_spec_snapshot_id", sa.String(length=36), nullable=False),
        sa.Column("snapshot_hash", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("room_type", sa.String(length=64), nullable=True),
        sa.Column("ineligible_reason", sa.String(length=64), nullable=True),
        sa.Column("terminal_reason", sa.String(length=64), nullable=True),
        sa.Column("ai_attempt_id", sa.String(length=36), nullable=True),
        sa.Column("ai_asset_id", sa.String(length=36), nullable=True),
        sa.Column("ai_success", sa.Boolean(), nullable=True),
        sa.Column("ai_duration_ms", sa.Integer(), nullable=True),
        sa.Column("ai_cost", sa.Numeric(precision=12, scale=6), nullable=True),
        sa.Column(
            "ai_cost_unknown",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column("ai_evidence_json", sa.JSON(), nullable=True),
        sa.Column("pbr_render_attempt_id", sa.String(length=36), nullable=True),
        sa.Column("pbr_quality_attempt_id", sa.String(length=36), nullable=True),
        sa.Column("pbr_asset_id", sa.String(length=36), nullable=True),
        sa.Column("pbr_quality_report_hash", sa.String(length=64), nullable=True),
        sa.Column("pbr_structure_passed", sa.Boolean(), nullable=True),
        sa.Column("pbr_success", sa.Boolean(), nullable=True),
        sa.Column("pbr_duration_ms", sa.Integer(), nullable=True),
        sa.Column("pbr_gpu_seconds", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("pbr_cost", sa.Numeric(precision=12, scale=6), nullable=True),
        sa.Column(
            "pbr_cost_unknown",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column("pbr_evidence_json", sa.JSON(), nullable=True),
        sa.Column("queued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("terminal_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("case_duration_ms", sa.Integer(), nullable=True),
        sa.Column("blind_eval_score_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "status in ("
            "'DISCOVERED', 'INELIGIBLE', 'READY', 'PBR_QUEUED', 'PBR_RUNNING', "
            "'COMPLETE', 'FAILED_SHADOW', 'CANCELLED'"
            ")",
            name="ck_shadow_eval_cases_status",
        ),
        sa.CheckConstraint(
            "ai_cost_unknown = (ai_cost IS NULL)",
            name="ck_shadow_eval_cases_ai_cost_unknown",
        ),
        sa.CheckConstraint(
            "pbr_cost_unknown = (pbr_cost IS NULL)",
            name="ck_shadow_eval_cases_pbr_cost_unknown",
        ),
        sa.UniqueConstraint(
            "run_id",
            "render_scene_id",
            "snapshot_hash",
            name="uq_shadow_eval_cases_run_scene_snapshot",
        ),
        sa.UniqueConstraint(
            "idempotency_key", name="uq_shadow_eval_cases_idempotency_key"
        ),
        sa.ForeignKeyConstraint(["run_id"], ["shadow_evaluation_runs.id"]),
        sa.ForeignKeyConstraint(["render_job_id"], ["render_jobs.id"]),
        sa.ForeignKeyConstraint(["render_scene_id"], ["render_scenes.id"]),
        sa.ForeignKeyConstraint(
            ["scene_spec_snapshot_id"], ["scene_spec_snapshots.id"]
        ),
        sa.ForeignKeyConstraint(["ai_attempt_id"], ["render_attempts.id"]),
        sa.ForeignKeyConstraint(["ai_asset_id"], ["render_assets.id"]),
        sa.ForeignKeyConstraint(["pbr_render_attempt_id"], ["render_attempts.id"]),
        sa.ForeignKeyConstraint(["pbr_quality_attempt_id"], ["render_attempts.id"]),
        sa.ForeignKeyConstraint(["pbr_asset_id"], ["render_assets.id"]),
    )
    op.create_index(
        "ix_shadow_eval_cases_tenant_id",
        "shadow_evaluation_cases",
        ["tenant_id"],
    )
    op.create_index(
        "ix_shadow_eval_cases_run_status",
        "shadow_evaluation_cases",
        ["run_id", "status"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_shadow_eval_cases_run_status", table_name="shadow_evaluation_cases"
    )
    op.drop_index(
        "ix_shadow_eval_cases_tenant_id", table_name="shadow_evaluation_cases"
    )
    op.drop_table("shadow_evaluation_cases")

    op.drop_index(
        "uq_shadow_eval_runs_active_tenant_config",
        table_name="shadow_evaluation_runs",
    )
    op.drop_index(
        "ix_shadow_eval_runs_tenant_config", table_name="shadow_evaluation_runs"
    )
    op.drop_index("ix_shadow_eval_runs_tenant_id", table_name="shadow_evaluation_runs")
    op.drop_table("shadow_evaluation_runs")
