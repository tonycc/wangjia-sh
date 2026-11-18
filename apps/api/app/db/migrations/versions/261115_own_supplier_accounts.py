"""供应商可以管理本供应商的登录账号。

新增 brand_party:account:own:manage，并授予产品供应商和设计供应商的全局模板。
已有的这两类租户覆盖一并补上，避免覆盖挡住新权限。回滚删除该权限及其授权。

Revision ID: 261115_own_supplier_accounts
Revises: 261114_design_supplier_role
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "261115_own_supplier_accounts"
down_revision: str | None = "261114_design_supplier_role"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MIGRATION_MARKER = "migration:261115-own-accounts"
_PERMISSION_CODE = "brand_party:account:own:manage"
_ROLE_CODES = ("brand-party", "design-supplier")


def _tables() -> tuple[sa.TableClause, ...]:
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
    roles = sa.table(
        "roles",
        sa.column("id", sa.String),
        sa.column("code", sa.String),
        sa.column("tenant_id", sa.String),
        sa.column("deleted_at", sa.DateTime(timezone=True)),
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
    overrides = sa.table(
        "tenant_system_role_overrides",
        sa.column("id", sa.String),
        sa.column("role_id", sa.String),
        sa.column("deleted_at", sa.DateTime(timezone=True)),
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
    return (
        permissions,
        roles,
        role_permissions,
        overrides,
        override_permissions,
        membership_roles,
        memberships,
    )


def _supplier_role_ids(bind: sa.Connection, roles: sa.TableClause) -> list[str]:
    return list(
        bind.scalars(
            sa.select(roles.c.id).where(
                roles.c.code.in_(_ROLE_CODES),
                roles.c.tenant_id.is_(None),
                roles.c.deleted_at.is_(None),
            )
        ).all()
    )


def _ensure_permission(bind: sa.Connection, permissions: sa.TableClause) -> str:
    permission_id = bind.scalar(
        sa.select(permissions.c.id).where(permissions.c.code == _PERMISSION_CODE)
    )
    if permission_id is not None:
        bind.execute(
            permissions.update()
            .where(permissions.c.id == permission_id)
            .values(
                scope="tenant",
                description="添加和管理本供应商的登录账号",
                category="supplier",
                category_name="供应商管理",
                category_order=45,
                deleted_at=None,
            )
        )
        return str(permission_id)

    now = datetime.now(UTC)
    permission_id = str(uuid4())
    bind.execute(
        permissions.insert().values(
            id=permission_id,
            code=_PERMISSION_CODE,
            scope="tenant",
            description="添加和管理本供应商的登录账号",
            category="supplier",
            category_name="供应商管理",
            category_order=45,
            created_at=now,
            updated_at=now,
            created_by=_MIGRATION_MARKER,
            updated_by=None,
            deleted_at=None,
            version=1,
        )
    )
    return permission_id


def _grant(
    bind: sa.Connection,
    bindings: sa.TableClause,
    *,
    owner_column: sa.ColumnElement,
    owner_ids: list[str],
    permission_id: str,
) -> None:
    now = datetime.now(UTC)
    for owner_id in owner_ids:
        existing = bind.execute(
            sa.select(bindings.c.id, bindings.c.deleted_at).where(
                owner_column == owner_id,
                bindings.c.permission_id == permission_id,
            )
        ).first()
        if existing is None:
            bind.execute(
                bindings.insert().values(
                    id=str(uuid4()),
                    **{owner_column.name: owner_id},
                    permission_id=permission_id,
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
    membership_roles: sa.TableClause,
    memberships: sa.TableClause,
    role_ids: list[str],
) -> None:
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
    (
        permissions,
        roles,
        role_permissions,
        overrides,
        override_permissions,
        membership_roles,
        memberships,
    ) = _tables()
    permission_id = _ensure_permission(bind, permissions)
    role_ids = _supplier_role_ids(bind, roles)
    _grant(
        bind,
        role_permissions,
        owner_column=role_permissions.c.role_id,
        owner_ids=role_ids,
        permission_id=permission_id,
    )
    override_ids: list[str] = []
    if role_ids:
        override_ids = list(
            bind.scalars(
                sa.select(overrides.c.id).where(
                    overrides.c.role_id.in_(role_ids),
                    overrides.c.deleted_at.is_(None),
                )
            ).all()
        )
    _grant(
        bind,
        override_permissions,
        owner_column=override_permissions.c.override_id,
        owner_ids=override_ids,
        permission_id=permission_id,
    )
    _bump_members(bind, membership_roles, memberships, role_ids)


def downgrade() -> None:
    bind = op.get_bind()
    (
        permissions,
        roles,
        role_permissions,
        _overrides,
        override_permissions,
        membership_roles,
        memberships,
    ) = _tables()
    permission_id = bind.scalar(
        sa.select(permissions.c.id).where(permissions.c.code == _PERMISSION_CODE)
    )
    role_ids = _supplier_role_ids(bind, roles)
    _bump_members(bind, membership_roles, memberships, role_ids)
    if permission_id is None:
        return
    bind.execute(role_permissions.delete().where(role_permissions.c.permission_id == permission_id))
    bind.execute(
        override_permissions.delete().where(override_permissions.c.permission_id == permission_id)
    )
    bind.execute(permissions.delete().where(permissions.c.id == permission_id))
