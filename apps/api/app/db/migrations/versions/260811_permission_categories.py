"""classify permissions by navigation group and split project access

Revision ID: 260811_permission_categories
Revises: 260810_iam_role_lifecycle
Create Date: 2026-08-07
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "260811_permission_categories"
down_revision: str | None = "260810_iam_role_lifecycle"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MIGRATION_MARKER = "migration:permission-categories"

_CATEGORY_BY_PERMISSION = {
    "platform:tenant:manage": ("platform", "平台管理", 10),
    "platform:module:manage": ("platform", "平台管理", 10),
    "platform:user:manage": ("platform", "平台管理", 10),
    "platform:membership:manage": ("platform", "平台管理", 10),
    "tenant:member:manage": ("system", "系统设置", 60),
    "tenant:role:manage": ("system", "系统设置", 60),
    "tenant:invite": ("system", "系统设置", 60),
    "analytics:dashboard:read": ("overview", "概览", 10),
    "admin:read": ("business", "业务管理", 20),
    "admin:leads:write": ("business", "业务管理", 20),
    "design_asset:read": ("business", "业务管理", 20),
    "design_asset:write": ("business", "业务管理", 20),
    "design_asset:review": ("business", "业务管理", 20),
    "design_asset:publish": ("business", "业务管理", 20),
    "project:read": ("project", "项目管理", 30),
    "project:write": ("project", "项目管理", 30),
    "quantity:read": ("quantity", "智能算量", 40),
    "quantity:write": ("quantity", "智能算量", 40),
    "quantity:price:read": ("quantity", "智能算量", 40),
    "quantity:export": ("quantity", "智能算量", 40),
    "quantity:ingest": ("quantity", "智能算量", 40),
    "material:read": ("material", "物料中心", 50),
    "material:write": ("material", "物料中心", 50),
    "material:price:write": ("material", "物料中心", 50),
    "admin:config:write": ("system", "系统设置", 60),
}


def _tables() -> tuple[sa.TableClause, sa.TableClause, sa.TableClause]:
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
    memberships = sa.table(
        "tenant_memberships",
        sa.column("permission_version", sa.Integer),
    )
    return permissions, role_permissions, memberships


def _ensure_permission(
    bind: sa.Connection,
    permissions: sa.TableClause,
    *,
    code: str,
    description: str,
) -> str:
    permission_id = bind.scalar(sa.select(permissions.c.id).where(permissions.c.code == code))
    if permission_id is not None:
        return str(permission_id)

    now = datetime.now(UTC)
    permission_id = str(uuid4())
    category, category_name, category_order = _CATEGORY_BY_PERMISSION[code]
    bind.execute(
        permissions.insert().values(
            id=permission_id,
            code=code,
            scope="tenant",
            description=description,
            category=category,
            category_name=category_name,
            category_order=category_order,
            created_at=now,
            updated_at=now,
            created_by=_MIGRATION_MARKER,
            updated_by=None,
            deleted_at=None,
            version=1,
        )
    )
    return permission_id


def _copy_role_bindings(
    bind: sa.Connection,
    permissions: sa.TableClause,
    role_permissions: sa.TableClause,
    *,
    source_code: str,
    target_code: str,
) -> None:
    source_id = bind.scalar(sa.select(permissions.c.id).where(permissions.c.code == source_code))
    target_id = bind.scalar(sa.select(permissions.c.id).where(permissions.c.code == target_code))
    if source_id is None or target_id is None:
        return

    role_ids = bind.scalars(
        sa.select(role_permissions.c.role_id).where(
            role_permissions.c.permission_id == source_id,
            role_permissions.c.deleted_at.is_(None),
        )
    ).all()
    now = datetime.now(UTC)
    for role_id in role_ids:
        existing = bind.execute(
            sa.select(
                role_permissions.c.id,
                role_permissions.c.deleted_at,
            ).where(
                role_permissions.c.role_id == role_id,
                role_permissions.c.permission_id == target_id,
            )
        ).first()
        if existing is None:
            bind.execute(
                role_permissions.insert().values(
                    id=str(uuid4()),
                    role_id=role_id,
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
                role_permissions.update()
                .where(role_permissions.c.id == existing.id)
                .values(
                    deleted_at=None,
                    updated_at=now,
                    updated_by=_MIGRATION_MARKER,
                )
            )


def upgrade() -> None:
    with op.batch_alter_table("permissions") as batch_op:
        batch_op.add_column(
            sa.Column(
                "category",
                sa.String(length=32),
                nullable=False,
                server_default="other",
            )
        )
        batch_op.add_column(
            sa.Column(
                "category_name",
                sa.String(length=64),
                nullable=False,
                server_default="其他",
            )
        )
        batch_op.add_column(
            sa.Column(
                "category_order",
                sa.Integer(),
                nullable=False,
                server_default="999",
            )
        )

    bind = op.get_bind()
    permissions, role_permissions, memberships = _tables()
    for code, (category, category_name, category_order) in _CATEGORY_BY_PERMISSION.items():
        bind.execute(
            permissions.update()
            .where(permissions.c.code == code)
            .values(
                category=category,
                category_name=category_name,
                category_order=category_order,
            )
        )

    _ensure_permission(
        bind,
        permissions,
        code="project:read",
        description="项目查看",
    )
    _ensure_permission(
        bind,
        permissions,
        code="project:write",
        description="项目创建、编辑与产品维护",
    )
    _copy_role_bindings(
        bind,
        permissions,
        role_permissions,
        source_code="admin:read",
        target_code="analytics:dashboard:read",
    )
    _copy_role_bindings(
        bind,
        permissions,
        role_permissions,
        source_code="quantity:read",
        target_code="project:read",
    )
    _copy_role_bindings(
        bind,
        permissions,
        role_permissions,
        source_code="quantity:write",
        target_code="project:write",
    )
    bind.execute(
        memberships.update().values(permission_version=memberships.c.permission_version + 1)
    )

    with op.batch_alter_table("permissions") as batch_op:
        batch_op.alter_column("category", server_default=None)
        batch_op.alter_column("category_name", server_default=None)
        batch_op.alter_column("category_order", server_default=None)


def downgrade() -> None:
    bind = op.get_bind()
    permissions, role_permissions, memberships = _tables()
    now = datetime.now(UTC)

    analytics_id = bind.scalar(
        sa.select(permissions.c.id).where(permissions.c.code == "analytics:dashboard:read")
    )
    if analytics_id is not None:
        bind.execute(
            role_permissions.delete().where(
                role_permissions.c.permission_id == analytics_id,
                role_permissions.c.created_by == _MIGRATION_MARKER,
            )
        )
        bind.execute(
            role_permissions.update()
            .where(
                role_permissions.c.permission_id == analytics_id,
                role_permissions.c.updated_by == _MIGRATION_MARKER,
            )
            .values(deleted_at=now, updated_at=now, updated_by=None)
        )

    project_ids = bind.scalars(
        sa.select(permissions.c.id).where(permissions.c.code.in_(("project:read", "project:write")))
    ).all()
    if project_ids:
        bind.execute(
            role_permissions.delete().where(role_permissions.c.permission_id.in_(project_ids))
        )
        bind.execute(permissions.delete().where(permissions.c.id.in_(project_ids)))

    bind.execute(
        memberships.update().values(permission_version=memberships.c.permission_version + 1)
    )
    with op.batch_alter_table("permissions") as batch_op:
        batch_op.drop_column("category_order")
        batch_op.drop_column("category_name")
        batch_op.drop_column("category")
