from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.identity.models import (
    AppClient,
    Permission,
    Role,
    RolePermission,
    Tenant,
    TenantModuleAccess,
)

DEFAULT_TENANT_ID = "system_default"
DEFAULT_TENANT_CODE = "system_default"
DEFAULT_TENANT_NAME = "系统默认租户"

_APP_CLIENTS = [
    {
        "client_id": "platform-admin-web",
        "client_type": "web",
        "display_name": "平台管理后台",
        "description": "平台管理后台 SPA",
        "enabled": True,
    },
    {
        "client_id": "supply-web",
        "client_type": "web",
        "display_name": "供应链后台",
        "description": "供应链业务后台 SPA",
        "enabled": True,
    },
    {
        "client_id": "su-plugin",
        "client_type": "plugin",
        "display_name": "SketchUp 算量插件",
        "description": "桌面 SketchUp 插件客户端",
        "enabled": True,
    },
    {
        "client_id": "wechat-mini-app",
        "client_type": "wechat",
        "display_name": "微信小程序（占位）",
        "description": "C 端微信小程序，本期不签发 token",
        "enabled": False,
    },
    {
        "client_id": "wechat-h5",
        "client_type": "browser",
        "display_name": "微信公众号 H5（占位）",
        "description": "C 端 H5，本期不签发 token",
        "enabled": False,
    },
]

_PERMISSIONS = [
    ("platform:tenant:manage", "platform", "创建/禁用租户、维护租户基础信息"),
    ("platform:module:manage", "platform", "配置租户可用模块"),
    ("platform:user:manage", "platform", "管理平台级 subject 自身"),
    ("platform:membership:manage", "platform", "跨租户管理 membership 与 role 绑定"),
    ("tenant:member:manage", "tenant", "管理租户成员与成员会话"),
    ("tenant:role:manage", "tenant", "创建/修改/删除本租户自定义 role"),
    ("tenant:invite", "tenant", "邀请新成员加入本租户"),
    ("material:read", "tenant", "材料库读取"),
    ("material:write", "tenant", "材料库写入"),
    ("material:price:write", "tenant", "价格写入"),
    ("quote:read", "tenant", "报价读取"),
    ("quote:write", "tenant", "报价写入"),
    ("quote:export", "tenant", "报价导出"),
    ("quote:ingest", "tenant", "报价录入（SU 推送）"),
    ("analytics:dashboard:read", "tenant", "看板查看"),
]

_PLATFORM_ADMIN_PERMISSIONS = {
    "platform:tenant:manage",
    "platform:module:manage",
    "platform:user:manage",
    "platform:membership:manage",
}

_TENANT_ADMIN_PERMISSIONS = {
    "tenant:member:manage",
    "tenant:role:manage",
    "tenant:invite",
}

_MODULE_SUPPLY = "supply"


def seed_identity(db_session: Session) -> None:
    _seed_default_tenant(db_session)
    _seed_permissions(db_session)
    _seed_roles(db_session)
    _seed_app_clients(db_session)
    _seed_module_access(db_session)
    db_session.commit()


def _seed_default_tenant(db_session: Session) -> Tenant:
    existing = db_session.scalar(
        select(Tenant).where(Tenant.code == DEFAULT_TENANT_CODE)
    )
    if existing is not None:
        return existing
    tenant = Tenant(
        id=DEFAULT_TENANT_ID,
        code=DEFAULT_TENANT_CODE,
        name=DEFAULT_TENANT_NAME,
        status="active",
        description="系统默认租户，平台管理员入口",
    )
    db_session.add(tenant)
    db_session.flush()
    return tenant


def _seed_permissions(db_session: Session) -> dict[str, Permission]:
    existing = list(db_session.scalars(select(Permission)).all())
    existing_codes = {p.code for p in existing}
    permission_map: dict[str, Permission] = {p.code: p for p in existing}

    for code, scope, description in _PERMISSIONS:
        if code not in existing_codes:
            perm = Permission(
                id=str(uuid4()), code=code, scope=scope, description=description
            )
            db_session.add(perm)
            permission_map[code] = perm
    db_session.flush()
    return permission_map


def _seed_roles(db_session: Session) -> None:
    existing = list(db_session.scalars(select(Role)).all())
    existing_codes = {r.code for r in existing if r.tenant_id is None}

    if "platform-admin" not in existing_codes:
        role = Role(
            id=str(uuid4()),
            tenant_id=None,
            code="platform-admin",
            scope="platform",
            name="平台管理员",
            description="平台运营人员，跨租户管理",
            is_system=True,
        )
        db_session.add(role)
        db_session.flush()
        _bind_role_permissions(db_session, role.id, _PLATFORM_ADMIN_PERMISSIONS)

    if "tenant-admin" not in existing_codes:
        role = Role(
            id=str(uuid4()),
            tenant_id=None,
            code="tenant-admin",
            scope="tenant",
            name="租户管理员",
            description="租户内的组织管理员，只管成员与角色",
            is_system=True,
        )
        db_session.add(role)
        db_session.flush()
        _bind_role_permissions(db_session, role.id, _TENANT_ADMIN_PERMISSIONS)


def _bind_role_permissions(
    db_session: Session, role_id: str, permission_codes: set[str]
) -> None:
    perms = list(
        db_session.scalars(
            select(Permission).where(Permission.code.in_(permission_codes))
        ).all()
    )
    existing_rps = {
        rp.permission_id
        for rp in db_session.scalars(
            select(RolePermission).where(RolePermission.role_id == role_id)
        ).all()
    }
    for perm in perms:
        if perm.id not in existing_rps:
            db_session.add(
                RolePermission(id=str(uuid4()), role_id=role_id, permission_id=perm.id)
            )
    db_session.flush()


def _seed_app_clients(db_session: Session) -> None:
    existing = {
        c.client_id for c in db_session.scalars(select(AppClient)).all()
    }
    for client_data in _APP_CLIENTS:
        if client_data["client_id"] not in existing:
            db_session.add(AppClient(id=str(uuid4()), **client_data))
    db_session.flush()


def _seed_module_access(db_session: Session) -> None:
    existing = db_session.scalar(
        select(TenantModuleAccess).where(
            TenantModuleAccess.tenant_id == DEFAULT_TENANT_ID,
            TenantModuleAccess.module_code == _MODULE_SUPPLY,
        )
    )
    if existing is not None:
        return
    db_session.add(
        TenantModuleAccess(
            id=str(uuid4()),
            tenant_id=DEFAULT_TENANT_ID,
            module_code=_MODULE_SUPPLY,
            enabled=True,
        )
    )
    db_session.flush()
