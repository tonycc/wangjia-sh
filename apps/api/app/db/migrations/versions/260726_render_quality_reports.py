"""create render_quality_reports

Revision ID: 260726_render_quality_reports
Revises: 260724_ai_render_cleanup
Create Date: 2026-07-26

AI-RENDER-300 Task B1.2(设计 §5.1):不可变质量报告表。

- insert-only:规则或阈值变化生成新 policy_version + 新报告,不覆盖旧结果;
- 幂等唯一键 (render_asset_id, report_type, schema_version, policy_version,
  input_hash);report_hash(canonical 文档 SHA-256)只标识质量事实内容,不参与
  行身份,另建普通索引供离线对账;
- 删除语义硬要求:tenant/scene/asset/attempt 外键全部 ON DELETE RESTRICT,被报告
  引用的父记录不能硬删除;
- source_attempt_id 为 B2 quality_vlm attempt 预留,B1 恒空(service 层强制)。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260726_render_quality_reports"
down_revision: str | None = "260724_ai_render_cleanup"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "render_quality_reports",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "render_scene_id",
            sa.String(36),
            sa.ForeignKey("render_scenes.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "render_asset_id",
            sa.String(36),
            sa.ForeignKey("render_assets.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("report_type", sa.String(16), nullable=False),
        sa.Column("schema_version", sa.String(32), nullable=False),
        sa.Column("policy_version", sa.String(64), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("input_hashes_json", sa.JSON(), nullable=False),
        sa.Column("report_hash", sa.String(64), nullable=False),
        sa.Column("rule_versions_json", sa.JSON(), nullable=False),
        sa.Column("metrics_json", sa.JSON(), nullable=False),
        sa.Column("issues_json", sa.JSON(), nullable=False),
        sa.Column(
            "source_attempt_id",
            sa.String(36),
            sa.ForeignKey("render_attempts.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("runtime_version_json", sa.JSON(), nullable=True),
        # 严格口径(P2 评审):nullable=False + server_default=func.now()——
        # 与 260626 等较早迁移一致,raw-SQL insert 也能拿到时间戳;应用层
        # 模型另以 default=utcnow 写值(模型不落 server_default 是既有惯例,
        # 两路同义不冲突)。本表随本分支新建、尚未发布到共享环境,直接原地
        # 修订而非加 alter 迁移。
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "render_asset_id",
            "report_type",
            "schema_version",
            "policy_version",
            "input_hash",
            name="uq_render_quality_reports_idem",
        ),
    )
    op.create_index(
        "ix_render_quality_reports_tenant_scene",
        "render_quality_reports",
        ["tenant_id", "render_scene_id"],
    )
    op.create_index(
        "ix_render_quality_reports_report_hash",
        "render_quality_reports",
        ["report_hash"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_render_quality_reports_report_hash", table_name="render_quality_reports"
    )
    op.drop_index(
        "ix_render_quality_reports_tenant_scene", table_name="render_quality_reports"
    )
    op.drop_table("render_quality_reports")
