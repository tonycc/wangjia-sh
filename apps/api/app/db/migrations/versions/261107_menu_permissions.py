"""为每个供应链菜单补上独立功能权限，并沿用原菜单的授权。

已有角色和租户系统角色覆盖会按原权限复制到对应菜单权限。概览发给全部
租户角色和覆盖，避免原来不设权限的概览消失。回滚删除新增权限并恢复旧描述。

Revision ID: 261107_menu_permissions
Revises: 261106_style_manage_permission
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "261107_menu_permissions"
down_revision: str | None = "261106_style_manage_permission"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MIGRATION_MARKER = "migration:menu-permissions"

_NEW_PERMISSIONS = (
    ("overview:read", "概览", "overview", "概览", 10),
    ("render:job:read", "渲染任务", "business", "业务管理", 20),
    ("admin:user:read", "用户管理", "business", "业务管理", 20),
    ("quantity:sync:read", "同步记录", "quantity", "智能算量", 40),
    ("material:category:manage", "类目管理", "material", "物料中心", 50),
    ("material:tag:manage", "标签管理", "material", "物料中心", 50),
    ("material:brand:manage", "品牌管理", "material", "物料中心", 50),
    ("material:product:manage", "产品管理", "material", "物料中心", 50),
    ("tenant:profile:manage", "基础信息", "system", "系统设置", 60),
    ("tenant:organization:manage", "组织架构", "system", "系统设置", 60),
    ("tenant:user:manage", "用户管理", "system", "系统设置", 60),
    ("tenant:session:manage", "用户会话", "system", "系统设置", 60),
    ("tenant:permission:read", "权限目录", "system", "系统设置", 60),
)

_COPIES = (
    ("render:job:read", ("admin:read",)),
    ("admin:user:read", ("admin:read",)),
    ("quantity:sync:read", ("quantity:read",)),
    ("material:category:manage", ("material:write",)),
    ("material:tag:manage", ("material:write",)),
    ("material:brand:manage", ("material:write", "material:own:write")),
    ("material:product:manage", ("material:write", "material:own:write")),
    ("tenant:profile:manage", ("tenant:member:manage",)),
    ("tenant:organization:manage", ("tenant:member:manage",)),
    ("tenant:user:manage", ("tenant:member:manage",)),
    ("tenant:session:manage", ("tenant:member:manage",)),
    ("tenant:permission:read", ("tenant:role:manage",)),
)

_RENAMES = (
    ("tenant:role:manage", "角色管理", "system", "系统设置", 60),
    ("admin:leads:write", "线索管理", "business", "业务管理", 20),
    ("support:reply", "工单列表", "support", "客服工单", 25),
    ("design_asset:read", "设计资产", "business", "业务管理", 20),
    ("ops:plan_layout:write", "户型布局", "business", "业务管理", 20),
    ("style:manage", "设计风格", "business", "业务管理", 20),
    ("project:read", "项目列表", "project", "项目管理", 30),
    ("quantity:read", "算量单列表", "quantity", "智能算量", 40),
    ("brand_party:manage", "供应商列表", "supplier", "供应商管理", 45),
    ("admin:config:write", "运营配置", "system", "系统设置", 60),
)

_PREVIOUS_NAMES = (
    ("tenant:role:manage", "创建/修改/删除本租户自定义 role", "system", "系统设置", 60),
    ("admin:leads:write", "线索管理写入", "business", "业务管理", 20),
    ("support:reply", "查看并回复各角色用户的客服问题", "support", "客服工单", 25),
    ("design_asset:read", "设计资产查看", "business", "业务管理", 20),
    ("ops:plan_layout:write", "运营户型布局写入", "business", "业务管理", 20),
    ("style:manage", "设计风格查看与本租户参考图维护", "business", "业务管理", 20),
    ("project:read", "项目查看", "project", "项目管理", 30),
    ("quantity:read", "智能算量读取", "quantity", "智能算量", 40),
    ("brand_party:manage", "管理供应商及其登录账号", "material", "物料中心", 50),
    ("admin:config:write", "运营配置写入", "system", "系统设置", 60),
)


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
    roles = sa.table(
        "roles",
        sa.column("id", sa.String),
        sa.column("scope", sa.String),
        sa.column("deleted_at", sa.DateTime(timezone=True)),
    )
    overrides = sa.table(
        "tenant_system_role_overrides",
        sa.column("id", sa.String),
        sa.column("deleted_at", sa.DateTime(timezone=True)),
    )
    memberships = sa.table(
        "tenant_memberships",
        sa.column("id", sa.String),
        sa.column("permission_version", sa.Integer),
    )
    return permissions, role_permissions, override_permissions, roles, overrides, memberships


def _ensure_permission(
    bind: sa.Connection,
    permissions: sa.TableClause,
    code: str,
    description: str,
    category: str,
    category_name: str,
    category_order: int,
) -> str:
    permission_id = bind.scalar(sa.select(permissions.c.id).where(permissions.c.code == code))
    if permission_id is not None:
        bind.execute(
            permissions.update()
            .where(permissions.c.id == permission_id)
            .values(
                scope="tenant",
                description=description,
                category=category,
                category_name=category_name,
                category_order=category_order,
                deleted_at=None,
            )
        )
        return str(permission_id)

    now = datetime.now(UTC)
    permission_id = str(uuid4())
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


def _grant(
    bind: sa.Connection,
    bindings: sa.TableClause,
    *,
    owner_column: sa.ColumnElement,
    owner_ids: Sequence[str],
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


def _owners_with_any(
    bind: sa.Connection,
    permissions: sa.TableClause,
    bindings: sa.TableClause,
    owner_column: sa.ColumnElement,
    source_codes: Sequence[str],
) -> list[str]:
    source_ids = bind.scalars(
        sa.select(permissions.c.id).where(permissions.c.code.in_(source_codes))
    ).all()
    if not source_ids:
        return []
    return list(
        bind.scalars(
            sa.select(owner_column)
            .where(
                bindings.c.permission_id.in_(source_ids),
                bindings.c.deleted_at.is_(None),
            )
            .distinct()
        ).all()
    )


def _rename(bind: sa.Connection, permissions: sa.TableClause, rows: Sequence[tuple]) -> None:
    for code, description, category, category_name, category_order in rows:
        bind.execute(
            permissions.update()
            .where(permissions.c.code == code)
            .values(
                description=description,
                category=category,
                category_name=category_name,
                category_order=category_order,
            )
        )


def _bump_memberships(bind: sa.Connection, memberships: sa.TableClause) -> None:
    bind.execute(
        memberships.update().values(
            permission_version=memberships.c.permission_version + 1,
        )
    )


def upgrade() -> None:
    bind = op.get_bind()
    permissions, role_permissions, override_permissions, roles, overrides, memberships = _tables()
    permission_ids = {
        code: _ensure_permission(bind, permissions, code, description, category, category_name, order)
        for code, description, category, category_name, order in _NEW_PERMISSIONS
    }
    for code, sources in _COPIES:
        _grant(
            bind,
            role_permissions,
            owner_column=role_permissions.c.role_id,
            owner_ids=_owners_with_any(bind, permissions, role_permissions, role_permissions.c.role_id, sources),
            permission_id=permission_ids[code],
        )
        _grant(
            bind,
            override_permissions,
            owner_column=override_permissions.c.override_id,
            owner_ids=_owners_with_any(
                bind, permissions, override_permissions, override_permissions.c.override_id, sources,
            ),
            permission_id=permission_ids[code],
        )

    tenant_role_ids = list(
        bind.scalars(
            sa.select(roles.c.id).where(roles.c.scope == "tenant", roles.c.deleted_at.is_(None))
        ).all()
    )
    override_ids = list(
        bind.scalars(sa.select(overrides.c.id).where(overrides.c.deleted_at.is_(None))).all()
    )
    _grant(
        bind,
        role_permissions,
        owner_column=role_permissions.c.role_id,
        owner_ids=tenant_role_ids,
        permission_id=permission_ids["overview:read"],
    )
    _grant(
        bind,
        override_permissions,
        owner_column=override_permissions.c.override_id,
        owner_ids=override_ids,
        permission_id=permission_ids["overview:read"],
    )
    _rename(bind, permissions, _RENAMES)
    _bump_memberships(bind, memberships)


def downgrade() -> None:
    bind = op.get_bind()
    permissions, role_permissions, override_permissions, _roles, _overrides, memberships = _tables()
    codes = [code for code, *_rest in _NEW_PERMISSIONS]
    permission_ids = list(
        bind.scalars(sa.select(permissions.c.id).where(permissions.c.code.in_(codes))).all()
    )
    if permission_ids:
        bind.execute(role_permissions.delete().where(role_permissions.c.permission_id.in_(permission_ids)))
        bind.execute(
            override_permissions.delete().where(
                override_permissions.c.permission_id.in_(permission_ids)
            )
        )
        bind.execute(permissions.delete().where(permissions.c.id.in_(permission_ids)))
    _rename(bind, permissions, _PREVIOUS_NAMES)
    _bump_memberships(bind, memberships)
