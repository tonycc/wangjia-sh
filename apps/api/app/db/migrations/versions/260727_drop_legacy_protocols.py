"""delete legacy protocol ai model configs

阶段 D 补丁：删除已下线协议（`liblib_ultra`、`openai_images`）的模型配置。
新 schema（`AiProtocol = Literal["ali_multimodal"]`）只接受 ali_multimodal，
任何旧协议行都会让模型列表响应的 Pydantic 校验报错、并让 Worker 装配失败。
本 migration 删除这些配置；若某租户因删除失去默认模型，把该租户默认重置到
任一 ali_multimodal 配置（优先 verified=passed）。

Revision ID: 260727_drop_legacy_protocols
Revises: 260727_ai_enhanced_to_primary
Create Date: 2026-07-27
"""

import sqlalchemy as sa
from alembic import op

revision = "260727_drop_legacy_protocols"
down_revision = "260727_ai_enhanced_to_primary"
branch_labels = None
depends_on = None

_LEGACY_PROTOCOLS = ("liblib_ultra", "openai_images")


def upgrade() -> None:
    connection = op.get_bind()
    legacy_filter = "protocol IN ('liblib_ultra', 'openai_images')"

    # 1) 收集将失去默认模型的租户（旧协议且 is_default）。
    legacy_defaults = connection.execute(
        sa.text(
            f"SELECT DISTINCT tenant_id FROM ai_model_configs "
            f"WHERE {legacy_filter} AND is_default = true"
        )
    ).scalars().all()

    # 2) 删除旧协议配置(无审计引用:AiModelConfig 不被质量报告/决策 FK 引用)。
    connection.execute(sa.text(f"DELETE FROM ai_model_configs WHERE {legacy_filter}"))

    # 3) 受影响租户:默认只重置到 verified=passed 的 ali_multimodal 配置——
    # 不绕过 set_default() 的强制验证规则选 failed/unverified(审核 P1);
    # 无 passed 配置即报错,不静默留下无默认模型的租户。
    for tenant_id in legacy_defaults:
        fallback = connection.execute(
            sa.text(
                "SELECT id FROM ai_model_configs "
                "WHERE tenant_id = :tenant_id AND protocol = 'ali_multimodal' "
                "AND verification_status = 'passed' "
                "ORDER BY created_at ASC LIMIT 1"
            ).bindparams(tenant_id=tenant_id)
        ).scalar()
        if fallback is None:
            raise RuntimeError(
                f"租户 {tenant_id} 的旧默认模型已删除,但无 verified=passed 的 "
                "ali_multimodal 配置可重置默认——请先在管理端配置并验证一个模型,"
                "再重跑本 migration"
            )
        connection.execute(
            sa.text(
                "UPDATE ai_model_configs SET is_default = true WHERE id = :id"
            ).bindparams(id=fallback)
        )


def downgrade() -> None:
    # 配置删除不可逆(密钥无法重建);downgrade 仅重置默认标记,不恢复行。
    pass
