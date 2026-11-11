"""算量权限并入项目管理目录。

侧栏不再保留智能算量一级目录。算量菜单和动作权限改到项目管理分组。
回滚恢复原来的智能算量分组。

Revision ID: 261112_quantity_under_project
Revises: 261111_retire_other_permissions
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "261112_quantity_under_project"
down_revision: str | None = "261111_retire_other_permissions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CODES = (
    "quantity:read",
    "quantity:sync:read",
    "quantity:write",
    "quantity:price:read",
    "quantity:export",
    "quantity:ingest",
)


def _move(connection: sa.Connection, *, category: str, category_name: str, category_order: int) -> None:
    connection.execute(
        sa.text(
            """
            UPDATE permissions
            SET category = :category,
                category_name = :category_name,
                category_order = :category_order
            WHERE code IN :codes
            """
        ).bindparams(sa.bindparam("codes", expanding=True)),
        {
            "category": category,
            "category_name": category_name,
            "category_order": category_order,
            "codes": list(_CODES),
        },
    )


def upgrade() -> None:
    _move(op.get_bind(), category="project", category_name="项目管理", category_order=30)


def downgrade() -> None:
    _move(op.get_bind(), category="quantity", category_name="智能算量", category_order=40)
