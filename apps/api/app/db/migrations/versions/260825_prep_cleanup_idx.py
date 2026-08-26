"""Add cleanup indexes for render_binding_preparation_snapshots.

P2-3/P2-a：prepare 短期快照清理任务按两类谓词批量扫描——
  1. 未消费且过期（consumed_render_job_id IS NULL AND expires_at < cutoff）；
  2. 已消费且超保留期（consumed_render_job_id IS NOT NULL AND updated_at < cutoff）。

P2-1：谓词 2 的范围条件是 ``updated_at < cutoff``，故索引以 ``updated_at`` 为首列
（``consumed_render_job_id`` 近似唯一且仅约束 IS NOT NULL，若置首列仍需扫描几乎全部
已消费行）。

本 migration 与 contract revision ``260823_drop_legacy_cover_fk`` 并列挂在
``260824_render_binding_prep`` 下（双头），由 ``260826_merge_cover_fk_prep_idx``
合并。R1 不可变提交已含同名 260824（无清理索引），改写旧 migration 不会在
R1→R2 顺序部署中再次执行，故索引以独立 expand migration 交付。

Revision ID: 260825_prep_cleanup_idx
Revises: 260824_render_binding_prep
"""

from collections.abc import Sequence

from alembic import op

revision: str = "260825_prep_cleanup_idx"
down_revision: str | None = "260824_render_binding_prep"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 谓词 1：未消费且过期 → expires_at 前导列，consumed IS NULL 为过滤条件
    # IF NOT EXISTS：已走线性改写链（先 260825 再 drop）的库再 upgrade 时幂等。
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_render_binding_prep_expires_at "
        "ON render_binding_preparation_snapshots (expires_at)"
    )
    # 谓词 2：已消费且超保留期 → updated_at 为首列（范围条件），consumed 为过滤条件
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_render_binding_prep_consumed_updated "
        "ON render_binding_preparation_snapshots "
        "(updated_at, consumed_render_job_id)"
    )


def downgrade() -> None:
    op.execute(
        "DROP INDEX IF EXISTS ix_render_binding_prep_consumed_updated"
    )
    op.execute(
        "DROP INDEX IF EXISTS ix_render_binding_prep_expires_at"
    )
