"""Drop quality_status/license_status from style_reference_assets.

风格参考图管理简化：移除质量审核与授权审核，仅保留启用状态与来源/授权说明。
渲染选择逻辑简化为仅按 status == 'active' 过滤。

Revision ID: 260822_drop_style_ref_review
Revises: 260822_style_bindings
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260822_drop_style_ref_review"
down_revision: str | None = "260822_style_bindings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 数据修正（删列前）：active 但质量/授权审核未 approved 的记录，删除审核维度后
    # 会立即进入 AI 渲染候选（选择仅按 status=='active'）。先将这些记录降级为
    # inactive，避免未经审核的图被渲染。此操作不可逆，downgrade 无法恢复审核结论。
    op.execute(
        sa.text(
            """
            UPDATE style_reference_assets
            SET status = 'inactive'
            WHERE status = 'active'
              AND (quality_status IS NULL OR quality_status != 'approved'
                   OR license_status IS NULL OR license_status != 'approved')
            """
        )
    )
    op.drop_index(
        "ix_style_reference_asset_selection",
        table_name="style_reference_assets",
    )
    op.create_index(
        "ix_style_reference_asset_selection",
        "style_reference_assets",
        ["tenant_id", "style_template_id", "room_family", "status"],
    )
    op.drop_column("style_reference_assets", "quality_status")
    op.drop_column("style_reference_assets", "license_status")


def downgrade() -> None:
    op.add_column(
        "style_reference_assets",
        sa.Column(
            "quality_status",
            sa.String(length=32),
            nullable=False,
            server_default="pending",
        ),
    )
    op.add_column(
        "style_reference_assets",
        sa.Column(
            "license_status",
            sa.String(length=32),
            nullable=False,
            server_default="pending",
        ),
    )
    op.drop_index(
        "ix_style_reference_asset_selection",
        table_name="style_reference_assets",
    )
    op.create_index(
        "ix_style_reference_asset_selection",
        "style_reference_assets",
        [
            "tenant_id",
            "style_template_id",
            "room_family",
            "status",
            "quality_status",
            "license_status",
        ],
    )
