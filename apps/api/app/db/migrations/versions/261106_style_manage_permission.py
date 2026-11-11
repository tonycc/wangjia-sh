"""把设计风格拆到业务管理权限 style:manage。

运营配置仍使用 admin:config:write。已有该权限的角色和租户覆盖会同时得到
style:manage，避免菜单和参考图接口在切换后失效。回滚会删除 style:manage
及其授权。

Revision ID: 261106_style_manage_permission
Revises: 261105_enterprise_admin_name
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "261106_style_manage_permission"
down_revision: str | None = "261105_enterprise_admin_name"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MIGRATION_MARKER = "migration:style-manage"
_SOURCE_CODE = "admin:config:write"
_TARGET_CODE = "style:manage"


def _tables() -> tuple[sa.TableClause, sa.TableClause, sa.TableClause, sa.TableClause, sa.TableClause]:
    permissions = sa.table(
        "permissions",
        sa.column("id", sa.String),
        sa.column("code", sa.String),
        sa.column("scope", sa.String),
        sa.column("description", sa.Text),
        sa.column("category", sa.String),
        sa.column("category_name", sa.String),
        sa.column("category_order", sa.Integer),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
        sa.column("created_by", sa.String),
        sa.column("updated_by", sa.String),
        sa.column("deleted_at", sa.DateTime(timezone=True)),
        sa.column("version", sa.Integer),
    )
    role_permissions = sa.table(
        "role_permissions",
        sa.column("id", sa.String),
        sa.column("role_id", sa.String),
        sa.column("permission_id", sa.String),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
        sa.column("created_by", sa.String),
        sa.column("updated_by", sa.String),
        sa.column("deleted_at", sa.DateTime(timezone=True)),
        sa.column("version", sa.Integer),
    )
    override_permissions = sa.table(
        "tenant_system_role_override_permissions",
        sa.column("id", sa.String),
        sa.column("override_id", sa.String),
        sa.column("permission_id", sa.String),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
        sa.column("created_by", sa.String),
        sa.column("updated_by", sa.String),
        sa.column("deleted_at", sa.DateTime(timezone=True)),
        sa.column("version", sa.Integer),
    )
    membership_roles = sa.table(
        "tenant_membership_roles",
        sa.column("membership_id", sa.String),
        sa.column("role_id", sa.String),
        sa.column("deleted_at", sa.DateTime(timezone=True)),
    )
    memberships = sa.table(
        "tenant_memberships",
        sa.column("id", sa.String),
        sa.column("permission_version", sa.Integer),
    )
    return permissions, role_permissions, override_permissions, membership_roles, memberships


def _ensure_permission(bind: sa.Connection, permissions: sa.TableClause) -> str:
    permission_id = bind.scalar(
        sa.select(permissions.c.id).where(permissions.c.code == _TARGET_CODE)
    )
    if permission_id is not None:
        bind.execute(
            permissions.update()
            .where(permissions.c.id == permission_id)
            .values(
                scope="tenant",
                description="设计风格查看与本租户参考图维护",
                category="business",
                category_name="业务管理",
                category_order=20,
                deleted_at=None,
            )
        )
        return str(permission_id)

    now = datetime.now(UTC)
    permission_id = str(uuid4())
    bind.execute(
        permissions.insert().values(
            id=permission_id,
            code=_TARGET_CODE,
            scope="tenant",
            description="设计风格查看与本租户参考图维护",
            category="business",
            category_name="业务管理",
            category_order=20,
            created_at=now,
            updated_at=now,
            created_by=_MIGRATION_MARKER,
            updated_by=None,
            deleted_at=None,
            version=1,
        )
    )
    return permission_id


def _copy_bindings(
    bind: sa.Connection,
    permissions: sa.TableClause,
    bindings: sa.TableClause,
    *,
    owner_column: sa.ColumnElement,
    target_id: str,
) -> None:
    source_id = bind.scalar(sa.select(permissions.c.id).where(permissions.c.code == _SOURCE_CODE))
    if source_id is None:
        return

    owner_ids = bind.scalars(
        sa.select(owner_column).where(
            bindings.c.permission_id == source_id,
            bindings.c.deleted_at.is_(None),
        )
    ).all()
    now = datetime.now(UTC)
    for owner_id in owner_ids:
        existing = bind.execute(
            sa.select(bindings.c.id, bindings.c.deleted_at).where(
                owner_column == owner_id,
                bindings.c.permission_id == target_id,
            )
        ).first()
        if existing is None:
            bind.execute(
                bindings.insert().values(
                    id=str(uuid4()),
                    **{owner_column.name: owner_id},
                    permission_id=target_id,
                    created_at=now,
                    updated_at=now,
                    created_by=_MIGRATION_MARKER,
                    updated_by=None,
                    deleted_at=None,
                    version=1,
                )
            )
        elif existing.deleted_at is not None:
            bind.execute(
                bindings.update()
                .where(bindings.c.id == existing.id)
                .values(deleted_at=None, updated_at=now, updated_by=_MIGRATION_MARKER)
            )


def _bump_members(
    bind: sa.Connection,
    role_permissions: sa.TableClause,
    membership_roles: sa.TableClause,
    memberships: sa.TableClause,
    target_id: str,
) -> None:
    role_ids = bind.scalars(
        sa.select(role_permissions.c.role_id).where(
            role_permissions.c.permission_id == target_id,
            role_permissions.c.deleted_at.is_(None),
        )
    ).all()
    if not role_ids:
        return
    member_ids = bind.scalars(
        sa.select(membership_roles.c.membership_id).where(
            membership_roles.c.role_id.in_(role_ids),
            membership_roles.c.deleted_at.is_(None),
        )
    ).all()
    if not member_ids:
        return
    bind.execute(
        memberships.update()
        .where(memberships.c.id.in_(member_ids))
        .values(permission_version=memberships.c.permission_version + 1)
    )


def upgrade() -> None:
    bind = op.get_bind()
    permissions, role_permissions, override_permissions, membership_roles, memberships = _tables()
    target_id = _ensure_permission(bind, permissions)
    _copy_bindings(
        bind,
        permissions,
        role_permissions,
        owner_column=role_permissions.c.role_id,
        target_id=target_id,
    )
    _copy_bindings(
        bind,
        permissions,
        override_permissions,
        owner_column=override_permissions.c.override_id,
        target_id=target_id,
    )
    _bump_members(bind, role_permissions, membership_roles, memberships, target_id)


def downgrade() -> None:
    bind = op.get_bind()
    permissions, role_permissions, override_permissions, membership_roles, memberships = _tables()
    target_id = bind.scalar(sa.select(permissions.c.id).where(permissions.c.code == _TARGET_CODE))
    if target_id is None:
        return
    _bump_members(bind, role_permissions, membership_roles, memberships, str(target_id))
    bind.execute(role_permissions.delete().where(role_permissions.c.permission_id == target_id))
    bind.execute(
        override_permissions.delete().where(override_permissions.c.permission_id == target_id)
    )
    bind.execute(permissions.delete().where(permissions.c.id == target_id))
