"""保留修订号，不再把设计供应商改绑到同名「设计师」角色。

把登录账号改到租户里任意一个名为「设计师」的角色会带上该角色的全部权限。
已跑过旧脚本的库由 261113 先改回 brand-party，再由 261114 改到独立的
design-supplier 角色。

Revision ID: 261110_design_supplier_role
Revises: 261109_supplier_category
"""

from collections.abc import Sequence

revision: str = "261110_design_supplier_role"
down_revision: str | None = "261109_supplier_category"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    return


def downgrade() -> None:
    return
