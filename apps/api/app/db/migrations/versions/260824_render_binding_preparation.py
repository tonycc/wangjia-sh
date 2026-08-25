"""Create render_binding_preparation_snapshots table.

BINDING-CONTEXT-001-B：渲染绑定 prepare 短期快照表，支撑持久化快照 +
单个 binding-set token 方案（规格 §5.3）。

Revision ID: 260824_render_binding_prep
Revises: 260823_style_cover_global_asset
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260824_render_binding_prep"
down_revision: str | None = "260823_style_cover_global_asset"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "render_binding_preparation_snapshots",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("identity_user_id", sa.String(length=36), nullable=True),
        sa.Column("structure_snapshot_id", sa.String(length=36), nullable=False),
        sa.Column("structure_hash", sa.String(length=64), nullable=False),
        sa.Column("layout_revision", sa.Integer(), nullable=False),
        sa.Column("solver_version", sa.String(length=64), nullable=False),
        sa.Column("style_template_id", sa.String(length=36), nullable=True),
        sa.Column("style_kit_content_hash", sa.String(length=64), nullable=True),
        sa.Column("resolver_context_hash", sa.String(length=64), nullable=False),
        sa.Column("slot_bindings_json", sa.JSON(), nullable=False),
        sa.Column("structure_room_ids", sa.JSON(), nullable=True),
        sa.Column("binding_set_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_render_job_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_render_binding_prep_tenant",
        "render_binding_preparation_snapshots",
        ["tenant_id", "structure_snapshot_id"],
    )
    # 注：清理索引（expires_at / consumed）由后续 expand migration
    # 260825_prep_cleanup_idx 单独交付——R1 不可变提交已含本 revision
    # （无索引），改写旧 migration 不会在 R1→R2 部署中再次执行。


def downgrade() -> None:
    op.drop_index(
        "ix_render_binding_prep_tenant",
        table_name="render_binding_preparation_snapshots",
    )
    op.drop_table("render_binding_preparation_snapshots")
