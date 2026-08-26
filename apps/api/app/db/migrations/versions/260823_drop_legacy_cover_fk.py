"""Remove legacy cover_reference_asset_id from style_templates.

STYLE-COVER-001-P3 contract migration：全局 cover asset 已成为唯一事实源，
删除指向租户风格参考图的 legacy 封面 FK/列。本 migration 只在新应用（不再读取该列）
部署并排空旧实例后执行。downgrade 仅恢复空列结构，不还原历史租户归属数据。

Revision ID: 260823_drop_legacy_cover_fk
Revises: 260824_render_binding_prep

注意：曾短暂改写为 Revises 260825_prep_cleanup_idx（线性化）。已恢复原始父节点，
与 260825 形成双头，由 260826_merge_cover_fk_prep_idx 合并，避免已执行旧链的
数据库无法 upgrade。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260823_drop_legacy_cover_fk"
down_revision: str | None = "260824_render_binding_prep"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 部分环境已手工/并行迁移移除 legacy 列；contract 步骤需幂等。
    op.execute(
        "ALTER TABLE style_templates "
        "DROP CONSTRAINT IF EXISTS style_templates_cover_reference_asset_id_fkey"
    )
    op.execute(
        "ALTER TABLE style_templates "
        "DROP COLUMN IF EXISTS cover_reference_asset_id"
    )


def downgrade() -> None:
    op.add_column(
        "style_templates",
        sa.Column(
            "cover_reference_asset_id",
            sa.String(length=36),
            sa.ForeignKey(
                "style_reference_assets.id",
                ondelete="SET NULL",
            ),
            nullable=True,
        ),
    )
