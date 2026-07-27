"""migrate ai_enhanced variant to ai_primary

阶段 D：把旧 `ai_enhanced` 资产变体一次性改名为 `ai_primary`。
只改标签、不删行——283 条资产被 390 份质量报告、191 个 selected、192 个
attempt 引用，物理删除会弄断审计链；改名保留全部行与 FK 引用。

Revision ID: 260727_ai_enhanced_to_primary
Revises: 260726_recovery_decisions
Create Date: 2026-07-27
"""

import sqlalchemy as sa
from alembic import op

revision = "260727_ai_enhanced_to_primary"
down_revision = "260726_recovery_decisions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1) 存量 ai_enhanced → ai_primary(只改标签,不删行,保留 FK/审计引用)。
    op.execute(
        sa.text("UPDATE render_assets SET variant = 'ai_primary' WHERE variant = 'ai_enhanced'")
    )
    # 2) 列默认值 ai_enhanced → ai_primary。
    op.alter_column(
        "render_assets",
        "variant",
        existing_type=sa.String(32),
        server_default="ai_primary",
    )


def downgrade() -> None:
    # 数据标签迁移(ai_enhanced→ai_primary)属一次性前向操作,不设回滚——
    # 迁移后阶段 C/D 新写入的原生 ai_primary 行与被迁移行无法区分,不回滚数据。
    # 列默认值在 upgrade 前即已是 ai_primary(260726_recovery_decisions 设定),
    # downgrade 应保持 ai_primary,不恢复成 ai_enhanced(审核 P2)。
    op.alter_column(
        "render_assets",
        "variant",
        existing_type=sa.String(32),
        server_default="ai_primary",
    )
