"""家具布局覆盖绑定求解器版本。

历史覆盖没有版本证据，升级后必须视为 stale，避免旧尺寸与旧坐标把新版 CP-SAT
求解结果全部钉死。行本身保留，用户下次保存时以 revision=1 原位替换。

Revision ID: 260827_layout_solver_ver
Revises: 260825_prep_cleanup_idx
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260827_layout_solver_ver"
down_revision: str | None = "260825_prep_cleanup_idx"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "furniture_layout_overrides",
        sa.Column(
            "solver_version",
            sa.String(length=64),
            nullable=False,
            server_default="",
        ),
    )


def downgrade() -> None:
    op.drop_column("furniture_layout_overrides", "solver_version")
