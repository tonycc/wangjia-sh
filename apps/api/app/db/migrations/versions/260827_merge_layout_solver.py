"""合并布局求解器 expand 迁移与风格封面 contract 分支。

``260827_layout_solver_ver`` 刻意挂在非破坏性的
``260825_prep_cleanup_idx`` 分支，使常规应用部署能够新增列而不执行
``260823_drop_legacy_cover_fk``。本空迁移在独立门禁的 contract 迁移完成后恢复
单一 Alembic head。

Revision ID: 260827_merge_layout_solver
Revises: 260826_merge_cover_fk_prep_idx, 260827_layout_solver_ver
"""

from collections.abc import Sequence

revision: str = "260827_merge_layout_solver"
down_revision: tuple[str, str] | None = (
    "260826_merge_cover_fk_prep_idx",
    "260827_layout_solver_ver",
)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
