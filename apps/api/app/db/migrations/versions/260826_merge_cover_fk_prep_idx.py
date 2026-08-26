"""Merge style cover contract drop with prepare cleanup index branch.

``260823_drop_legacy_cover_fk`` 曾被改写父节点到 ``260825_prep_cleanup_idx``。
已恢复为 Revises ``260824_render_binding_prep``，与 ``260825`` 形成双头。
本 merge 统一 head，使：

- 已按旧父节点执行过 drop 的库：可补跑 260825（索引 IF NOT EXISTS）再 stamp merge；
- 已按线性改写链执行过 260825→drop 的库：补 stamp merge；
- 全新库：顺序执行双分支后到达本 head。

Revision ID: 260826_merge_cover_fk_prep_idx
Revises: 260823_drop_legacy_cover_fk, 260825_prep_cleanup_idx
"""

from collections.abc import Sequence

revision: str = "260826_merge_cover_fk_prep_idx"
down_revision: tuple[str, str] | None = (
    "260823_drop_legacy_cover_fk",
    "260825_prep_cleanup_idx",
)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
