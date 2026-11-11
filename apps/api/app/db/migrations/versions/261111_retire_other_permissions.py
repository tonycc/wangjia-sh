"""停用已无功能的报价和重试渲染权限。

这些权限没有目录分组，会显示在角色编辑的「其他」中。停用后不再出现在可分配权限里，
已有授权一并撤销。回滚只恢复本迁移标记过的这些权限及其授权，不碰启动种子使用的同名停用标记。

Revision ID: 261111_retire_other_permissions
Revises: 261110_design_supplier_role
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "261111_retire_other_permissions"
down_revision: str | None = "261110_design_supplier_role"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ACTOR = "migration:261111-retire-permissions"
_CODES = (
    "admin:tasks:write",
    "quote:export",
    "quote:ingest",
    "quote:read",
    "quote:write",
)


def upgrade() -> None:
    connection = op.get_bind()
    permission_ids = connection.execute(
        sa.text(
            """
            SELECT id FROM permissions
            WHERE code IN :codes AND deleted_at IS NULL
            """
        ).bindparams(sa.bindparam("codes", expanding=True)),
        {"codes": list(_CODES)},
    ).all()
    ids = [row.id for row in permission_ids]
    if not ids:
        return
    now = datetime.now(UTC)
    connection.execute(
        sa.text(
            """
            UPDATE permissions
            SET deleted_at = :now, updated_at = :now, updated_by = :actor
            WHERE id IN :ids AND deleted_at IS NULL
            """
        ).bindparams(sa.bindparam("ids", expanding=True)),
        {"now": now, "actor": _ACTOR, "ids": ids},
    )
    role_ids = [
        row.role_id
        for row in connection.execute(
            sa.text(
                """
                SELECT role_id FROM role_permissions
                WHERE permission_id IN :ids AND deleted_at IS NULL
                """
            ).bindparams(sa.bindparam("ids", expanding=True)),
            {"ids": ids},
        ).all()
    ]
    connection.execute(
        sa.text(
            """
            UPDATE role_permissions
            SET deleted_at = :now, updated_at = :now, updated_by = :actor
            WHERE permission_id IN :ids AND deleted_at IS NULL
            """
        ).bindparams(sa.bindparam("ids", expanding=True)),
        {"now": now, "actor": _ACTOR, "ids": ids},
    )
    override_roles = connection.execute(
        sa.text(
            """
            SELECT o.role_id
            FROM tenant_system_role_override_permissions op
            JOIN tenant_system_role_overrides o ON o.id = op.override_id
            WHERE op.permission_id IN :ids AND op.deleted_at IS NULL
            """
        ).bindparams(sa.bindparam("ids", expanding=True)),
        {"ids": ids},
    ).all()
    connection.execute(
        sa.text(
            """
            UPDATE tenant_system_role_override_permissions
            SET deleted_at = :now, updated_at = :now, updated_by = :actor
            WHERE permission_id IN :ids AND deleted_at IS NULL
            """
        ).bindparams(sa.bindparam("ids", expanding=True)),
        {"now": now, "actor": _ACTOR, "ids": ids},
    )
    affected_roles = list({*role_ids, *(row.role_id for row in override_roles)})
    if not affected_roles:
        return
    connection.execute(
        sa.text(
            """
            UPDATE tenant_memberships
            SET permission_version = permission_version + 1,
                updated_at = :now,
                updated_by = :actor
            WHERE deleted_at IS NULL
              AND id IN (
                SELECT membership_id FROM tenant_membership_roles
                WHERE role_id IN :role_ids AND deleted_at IS NULL
              )
            """
        ).bindparams(sa.bindparam("role_ids", expanding=True)),
        {"now": now, "actor": _ACTOR, "role_ids": affected_roles},
    )


def downgrade() -> None:
    connection = op.get_bind()
    permission_ids = [
        row.id
        for row in connection.execute(
            sa.text(
                """
                SELECT id FROM permissions
                WHERE code IN :codes
                """
            ).bindparams(sa.bindparam("codes", expanding=True)),
            {"codes": list(_CODES)},
        ).all()
    ]
    if not permission_ids:
        return
    connection.execute(
        sa.text(
            """
            UPDATE permissions
            SET deleted_at = NULL, updated_by = NULL
            WHERE id IN :ids AND updated_by = :actor
            """
        ).bindparams(sa.bindparam("ids", expanding=True)),
        {"ids": permission_ids, "actor": _ACTOR},
    )
    connection.execute(
        sa.text(
            """
            UPDATE role_permissions
            SET deleted_at = NULL, updated_by = NULL
            WHERE permission_id IN :ids AND updated_by = :actor
            """
        ).bindparams(sa.bindparam("ids", expanding=True)),
        {"ids": permission_ids, "actor": _ACTOR},
    )
    connection.execute(
        sa.text(
            """
            UPDATE tenant_system_role_override_permissions
            SET deleted_at = NULL, updated_by = NULL
            WHERE permission_id IN :ids AND updated_by = :actor
            """
        ).bindparams(sa.bindparam("ids", expanding=True)),
        {"ids": permission_ids, "actor": _ACTOR},
    )
    connection.execute(
        sa.text(
            """
            UPDATE tenant_memberships
            SET permission_version = permission_version - 1, updated_by = NULL
            WHERE updated_by = :actor AND permission_version > 1
            """
        ),
        {"actor": _ACTOR},
    )
