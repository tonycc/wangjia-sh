"""每家供应商只保留一个管理员账号。

最早的登录账号成为管理员。内部账号权限从产品供应商和设计供应商角色上撤回，
之后只在管理员登录时授予。回滚去掉管理员标记，并把权限加回这两个角色。

Revision ID: 261116_supplier_account_admin
Revises: 261115_own_supplier_accounts
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "261116_supplier_account_admin"
down_revision: str | None = "261115_own_supplier_accounts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MIGRATION_MARKER = "migration:261116-account-admin"
_PERMISSION_CODE = "brand_party:account:own:manage"
_ROLE_CODES = ("brand-party", "design-supplier")


def _tables() -> tuple[sa.TableClause, ...]:
    permissions = sa.table(
        "permissions",
        sa.column("id", sa.String),
        sa.column("code", sa.String),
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


def upgrade() -> None:
    op.add_column(
        "brand_party_accounts",
        sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.execute(
        sa.text(
            """
            UPDATE brand_party_accounts
            SET is_admin = TRUE
            WHERE id IN (
                SELECT id FROM (
                    SELECT id,
                           row_number() OVER (
                               PARTITION BY brand_party_id
                               ORDER BY created_at, id
                           ) AS n
                    FROM brand_party_accounts
                    WHERE deleted_at IS NULL
                ) ranked
                WHERE n = 1
            )
            """
        )
    )
    op.create_index(
        "uq_brand_party_accounts_one_admin",
        "brand_party_accounts",
        ["brand_party_id"],
        unique=True,
        postgresql_where=sa.text("is_admin AND deleted_at IS NULL"),
    )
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
    role_ids = _supplier_role_ids(bind, roles)
    _bump_members(bind, membership_roles, memberships, role_ids)
    permission_id = bind.scalar(
        sa.select(permissions.c.id).where(permissions.c.code == _PERMISSION_CODE)
    )
    if permission_id is None:
        return
    bind.execute(role_permissions.delete().where(role_permissions.c.permission_id == permission_id))
    bind.execute(
        override_permissions.delete().where(override_permissions.c.permission_id == permission_id)
    )


def downgrade() -> None:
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
    permission_id = bind.scalar(
        sa.select(permissions.c.id).where(permissions.c.code == _PERMISSION_CODE)
    )
    role_ids = _supplier_role_ids(bind, roles)
    if permission_id is not None:
        _grant(
            bind,
            role_permissions,
            owner_column=role_permissions.c.role_id,
            owner_ids=role_ids,
            permission_id=str(permission_id),
        )
        override_ids = (
            list(
                bind.scalars(
                    sa.select(overrides.c.id).where(
                        overrides.c.role_id.in_(role_ids),
                        overrides.c.deleted_at.is_(None),
                    )
                ).all()
            )
            if role_ids
            else []
        )
        _grant(
            bind,
            override_permissions,
            owner_column=override_permissions.c.override_id,
            owner_ids=override_ids,
            permission_id=str(permission_id),
        )
    _bump_members(bind, membership_roles, memberships, role_ids)
    op.drop_index("uq_brand_party_accounts_one_admin", table_name="brand_party_accounts")
    op.drop_column("brand_party_accounts", "is_admin")
