from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.identity.auth_service import hash_password
from app.domains.identity.models import (
    AppClient,
    IdentityUser,
    Permission,
    PlatformUserRole,
    Role,
    RolePermission,
    Tenant,
    TenantMembership,
    TenantMembershipRole,
    TenantModuleAccess,
    TenantSystemRoleOverride,
    TenantSystemRoleOverridePermission,
)
from app.domains.identity.modules import TENANT_MODULE_CODES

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
    (
        "platform:tenant:manage",
        "platform",
        "创建/禁用租户、维护租户基础信息",
        "platform",
        "平台管理",
        10,
    ),
    ("platform:module:manage", "platform", "配置租户可用模块", "platform", "平台管理", 10),
    ("platform:user:manage", "platform", "管理平台级 subject 自身", "platform", "平台管理", 10),
    (
        "platform:membership:manage",
        "platform",
        "跨租户管理 membership 与 role 绑定",
        "platform",
        "平台管理",
        10,
    ),
    (
        "platform:style:manage",
        "platform",
        "管理全局设计风格模板与全局封面",
        "platform",
        "平台管理",
        10,
    ),
    ("tenant:member:manage", "tenant", "管理租户成员与成员会话", "system", "系统设置", 60),
    ("tenant:profile:manage", "tenant", "基础信息", "system", "系统设置", 60),
    ("tenant:navigation:manage", "tenant", "菜单管理", "system", "系统设置", 60),
    ("tenant:organization:manage", "tenant", "组织架构", "system", "系统设置", 60),
    ("tenant:user:manage", "tenant", "用户管理", "system", "系统设置", 60),
    ("tenant:session:manage", "tenant", "用户会话", "system", "系统设置", 60),
    ("tenant:permission:read", "tenant", "权限目录", "system", "系统设置", 60),
    ("tenant:role:manage", "tenant", "角色管理", "system", "系统设置", 60),
    ("tenant:invite", "tenant", "邀请新成员加入本租户", "system", "系统设置", 60),
    ("overview:read", "tenant", "概览", "overview", "概览", 10),
    ("analytics:dashboard:read", "tenant", "运营概览查看", "overview", "概览", 10),
    ("admin:read", "tenant", "业务管理只读", "business", "业务管理", 20),
    ("render:job:read", "tenant", "渲染任务", "business", "业务管理", 20),
    ("admin:user:read", "tenant", "用户管理", "business", "业务管理", 20),
    ("admin:leads:write", "tenant", "线索管理", "business", "业务管理", 20),
    ("support:reply", "tenant", "工单列表", "support", "客服工单", 25),
    ("design_asset:read", "tenant", "3D 家具库", "business", "业务管理", 20),
    ("design_asset:write", "tenant", "3D 家具编辑与上传", "business", "业务管理", 20),
    ("design_asset:review", "tenant", "3D 家具质量审核", "business", "业务管理", 20),
    ("design_asset:publish", "tenant", "3D 家具发布与生命周期管理", "business", "业务管理", 20),
    ("ops:plan_layout:write", "tenant", "户型布局", "business", "业务管理", 20),
    ("style:manage", "tenant", "设计风格", "business", "业务管理", 20),
    ("project:read", "tenant", "项目列表", "project", "项目管理", 30),
    ("project:write", "tenant", "项目创建、编辑与产品维护", "project", "项目管理", 30),
    ("quantity:read", "tenant", "算量单列表", "project", "项目管理", 30),
    ("quantity:sync:read", "tenant", "同步记录", "project", "项目管理", 30),
    ("quantity:write", "tenant", "智能算量匹配与调整", "project", "项目管理", 30),
    ("quantity:price:read", "tenant", "智能算量价格读取", "project", "项目管理", 30),
    ("quantity:export", "tenant", "智能算量导出", "project", "项目管理", 30),
    ("quantity:ingest", "tenant", "智能算量 SU 同步", "project", "项目管理", 30),
    ("material:read", "tenant", "材料库读取", "material", "物料中心", 50),
    ("material:write", "tenant", "材料库写入", "material", "物料中心", 50),
    ("material:own:write", "tenant", "维护本供应商的品牌和产品", "material", "物料中心", 50),
    ("material:category:manage", "tenant", "类目管理", "material", "物料中心", 50),
    ("material:tag:manage", "tenant", "标签管理", "material", "物料中心", 50),
    ("material:brand:manage", "tenant", "品牌管理", "material", "物料中心", 50),
    ("material:product:manage", "tenant", "产品管理", "material", "物料中心", 50),
    ("material:product:review", "tenant", "产品审核", "material", "物料中心", 50),
    ("brand_party:manage", "tenant", "产品供应商和设计供应商", "supplier", "供应商管理", 45),
    (
        "brand_party:account:own:manage",
        "tenant",
        "供应商管理员管理本供应商登录账号。登录时授予唯一管理员，不能写入角色。",
        "supplier",
        "供应商管理",
        45,
    ),
    ("material:price:write", "tenant", "价格写入", "material", "物料中心", 50),
    ("admin:config:write", "tenant", "运营配置", "system", "系统设置", 60),
    ("workflow:config:manage", "tenant", "审批流配置", "system", "系统设置", 60),
]

# 报价域已切换到智能算量，重试渲染场景也不再有对应功能。这些权限没有目录分组，
# 会落在角色编辑的「其他」里，启动时停用并撤销授权。
_RETIRED_PERMISSION_CODES = frozenset({
    "admin:tasks:write",
    "quote:export",
    "quote:ingest",
    "quote:read",
    "quote:write",
})
_RETIRED_PERMISSION_ACTOR = "retired-permissions"

_PLATFORM_ADMIN_PERMISSIONS = {
    "platform:tenant:manage",
    "platform:module:manage",
    "platform:user:manage",
    "platform:membership:manage",
    "platform:style:manage",
}

_TENANT_ADMIN_PERMISSIONS = {
    "tenant:member:manage",
    "tenant:profile:manage",
    "tenant:navigation:manage",
    "tenant:organization:manage",
    "tenant:user:manage",
    "tenant:session:manage",
    "tenant:permission:read",
    "tenant:role:manage",
    "tenant:invite",
    "workflow:config:manage",
    "overview:read",
}

_BRAND_PARTY_PERMISSIONS = {
    "material:read",
    "material:own:write",
    "material:brand:manage",
    "material:product:manage",
    "overview:read",
}
# 设计供应商单独成角：默认含供应商物料权限、项目只读及算量查看/推送权限，可按租户覆盖。
_DESIGN_SUPPLIER_PERMISSIONS = set(_BRAND_PARTY_PERMISSIONS) | {
    "project:read",
    "quantity:read",
    "quantity:sync:read",
    "quantity:ingest",
}

_OPS_ADMIN_PERMISSIONS = {
    "admin:read",
    "admin:config:write",
    "admin:leads:write",
    "support:reply",
    "design_asset:read",
    "design_asset:write",
    "design_asset:review",
    "design_asset:publish",
    "ops:plan_layout:write",
    "style:manage",
    "render:job:read",
    "admin:user:read",
    "overview:read",
    "material:read",
    "material:write",
    "material:category:manage",
    "material:tag:manage",
    "material:brand:manage",
    "material:product:manage",
    "material:product:review",
    "material:price:write",
    "quantity:sync:read",
    "brand_party:manage",
    "project:read",
    "project:write",
    "quantity:read",
    "quantity:write",
    "quantity:price:read",
    "quantity:export",
    "quantity:ingest",
    "analytics:dashboard:read",
}

_DEV_ADMIN_EMAIL = "admin@wangjia.ai"
_DEV_ADMIN_PASSWORD = "admin123"
_DEV_ADMIN_DISPLAY_NAME = "管理员"

_ALL_MODULES = list(TENANT_MODULE_CODES)


def seed_identity(db_session: Session, *, environment: str = "local") -> None:
    _seed_default_tenant(db_session)
    _seed_permissions(db_session)
    _seed_roles(db_session)
    _seed_app_clients(db_session)
    _seed_module_access(db_session)
    if environment == "local":
        _seed_dev_admin(db_session)
    elif environment == "production":
        _seed_initial_admin(db_session)
    db_session.commit()


def _seed_default_tenant(db_session: Session) -> Tenant:
    existing = db_session.scalar(select(Tenant).where(Tenant.code == DEFAULT_TENANT_CODE))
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

    for code, scope, description, category, category_name, category_order in _PERMISSIONS:
        if code not in existing_codes:
            perm = Permission(
                id=str(uuid4()),
                code=code,
                scope=scope,
                description=description,
                category=category,
                category_name=category_name,
                category_order=category_order,
            )
            db_session.add(perm)
            permission_map[code] = perm
        else:
            permission = permission_map[code]
            permission.scope = scope
            permission.description = description
            permission.category = category
            permission.category_name = category_name
            permission.category_order = category_order
    _retire_removed_permissions(db_session)
    db_session.flush()
    return permission_map


def _retire_removed_permissions(db_session: Session) -> None:
    permissions = list(
        db_session.scalars(
            select(Permission).where(
                Permission.code.in_(_RETIRED_PERMISSION_CODES),
                Permission.deleted_at.is_(None),
            )
        ).all()
    )
    if not permissions:
        return
    now = datetime.now(UTC)
    permission_ids = [permission.id for permission in permissions]
    for permission in permissions:
        permission.deleted_at = now
        permission.updated_by = _RETIRED_PERMISSION_ACTOR

    role_ids: set[str] = set()
    grants = db_session.scalars(
        select(RolePermission).where(
            RolePermission.permission_id.in_(permission_ids),
            RolePermission.deleted_at.is_(None),
        )
    ).all()
    for grant in grants:
        grant.deleted_at = now
        grant.updated_by = _RETIRED_PERMISSION_ACTOR
        role_ids.add(grant.role_id)

    override_grants = db_session.scalars(
        select(TenantSystemRoleOverridePermission).where(
            TenantSystemRoleOverridePermission.permission_id.in_(permission_ids),
            TenantSystemRoleOverridePermission.deleted_at.is_(None),
        )
    ).all()
    override_ids = {grant.override_id for grant in override_grants}
    for grant in override_grants:
        grant.deleted_at = now
        grant.updated_by = _RETIRED_PERMISSION_ACTOR
    if override_ids:
        role_ids.update(
            db_session.scalars(
                select(TenantSystemRoleOverride.role_id).where(
                    TenantSystemRoleOverride.id.in_(override_ids),
                    TenantSystemRoleOverride.deleted_at.is_(None),
                )
            ).all()
        )

    if not role_ids:
        return
    memberships = db_session.scalars(
        select(TenantMembership)
        .join(
            TenantMembershipRole,
            TenantMembershipRole.membership_id == TenantMembership.id,
        )
        .where(
            TenantMembershipRole.role_id.in_(role_ids),
            TenantMembershipRole.deleted_at.is_(None),
            TenantMembership.deleted_at.is_(None),
        )
    ).all()
    seen: set[str] = set()
    for membership in memberships:
        if membership.id in seen:
            continue
        seen.add(membership.id)
        membership.permission_version += 1
        membership.updated_by = _RETIRED_PERMISSION_ACTOR


def _seed_roles(db_session: Session) -> None:
    legacy = db_session.scalar(
        select(Role).where(
            Role.code == "ops-admin",
            Role.tenant_id.is_(None),
            Role.deleted_at.is_(None),
        )
    )
    if legacy is not None:
        taken = db_session.scalar(
            select(Role.id).where(
                Role.code == "project-ops",
                Role.tenant_id.is_(None),
                Role.deleted_at.is_(None),
                Role.id != legacy.id,
            )
        )
        if taken is None:
            legacy.code = "project-ops"
            legacy.name = "项目运营"
            legacy.description = "原运营管理员。项目和算量按所属公司查看，其余业务权限保持不变。"
            db_session.flush()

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
            name="企业管理员",
            description="管理本企业的成员与角色",
            is_system=True,
        )
        db_session.add(role)
        db_session.flush()
        _bind_role_permissions(db_session, role.id, _TENANT_ADMIN_PERMISSIONS)

    tenant_admin = db_session.scalar(
        select(Role).where(Role.code == "tenant-admin", Role.tenant_id.is_(None))
    )
    if tenant_admin is not None:
        tenant_admin.name = "企业管理员"
        tenant_admin.description = "管理本企业的成员与角色"

    if "project-ops" not in existing_codes:
        role = Role(
            id=str(uuid4()),
            tenant_id=None,
            code="project-ops",
            scope="tenant",
            name="项目运营",
            description="原运营管理员。项目和算量按所属公司查看，其余业务权限保持不变。",
            is_system=True,
        )
        db_session.add(role)
        db_session.flush()
        _bind_role_permissions(db_session, role.id, _OPS_ADMIN_PERMISSIONS)

    project_ops = db_session.scalar(
        select(Role).where(Role.code == "project-ops", Role.tenant_id.is_(None))
    )
    if project_ops is not None:
        project_ops.name = "项目运营"
        project_ops.description = "原运营管理员。项目和算量按所属公司查看，其余业务权限保持不变。"

    if "brand-party" not in existing_codes:
        role = Role(
            id=str(uuid4()),
            tenant_id=None,
            code="brand-party",
            scope="tenant",
            name="供应商",
            description="维护本供应商的品牌和产品",
            is_system=True,
        )
        db_session.add(role)
        db_session.flush()
        _bind_role_permissions(db_session, role.id, _BRAND_PARTY_PERMISSIONS)

    supplier = db_session.scalar(
        select(Role).where(Role.code == "brand-party", Role.tenant_id.is_(None))
    )
    if supplier is not None:
        supplier.name = "供应商"
        supplier.description = "维护本供应商的品牌和产品"

    if "design-supplier" not in existing_codes:
        role = Role(
            id=str(uuid4()),
            tenant_id=None,
            code="design-supplier",
            scope="tenant",
            name="设计供应商",
            description="设计供应商登录账号。默认可维护本供应商物料，只读查看关联项目及算量并推送算量数据，可按租户单独调整。",
            is_system=True,
        )
        db_session.add(role)
        db_session.flush()
        _bind_role_permissions(db_session, role.id, _DESIGN_SUPPLIER_PERMISSIONS)

    design_supplier = db_session.scalar(
        select(Role).where(Role.code == "design-supplier", Role.tenant_id.is_(None))
    )
    if design_supplier is not None:
        design_supplier.name = "设计供应商"
        design_supplier.description = (
            "设计供应商登录账号。默认可维护本供应商物料，只读查看关联项目及算量并推送算量数据，可按租户单独调整。"
        )

    for role_code, permission_codes in {
        "platform-admin": _PLATFORM_ADMIN_PERMISSIONS,
        "tenant-admin": _TENANT_ADMIN_PERMISSIONS,
        "project-ops": _OPS_ADMIN_PERMISSIONS,
        "brand-party": _BRAND_PARTY_PERMISSIONS,
        "design-supplier": _DESIGN_SUPPLIER_PERMISSIONS,
    }.items():
        role = db_session.scalar(
            select(Role).where(Role.code == role_code, Role.tenant_id.is_(None))
        )
        if role is not None:
            _bind_role_permissions(db_session, role.id, permission_codes)


def _bind_role_permissions(db_session: Session, role_id: str, permission_codes: set[str]) -> None:
    perms = list(
        db_session.scalars(select(Permission).where(Permission.code.in_(permission_codes))).all()
    )
    existing_rps = {
        rp.permission_id
        for rp in db_session.scalars(
            select(RolePermission).where(RolePermission.role_id == role_id)
        ).all()
    }
    for perm in perms:
        if perm.id not in existing_rps:
            db_session.add(RolePermission(id=str(uuid4()), role_id=role_id, permission_id=perm.id))
    db_session.flush()


def _bind_platform_admin(db_session: Session, user_id: str) -> None:
    """Grant the platform-admin role to a user (idempotent).

    This is the only thing that makes a user a platform administrator; without
    a row here the platform entry rejects the login.
    """
    role = db_session.scalar(
        select(Role).where(Role.code == "platform-admin", Role.tenant_id.is_(None))
    )
    if role is None:
        return
    existing = db_session.scalar(
        select(PlatformUserRole).where(
            PlatformUserRole.identity_user_id == user_id,
            PlatformUserRole.role_id == role.id,
        )
    )
    if existing is None:
        db_session.add(
            PlatformUserRole(
                id=str(uuid4()),
                identity_user_id=user_id,
                role_id=role.id,
            )
        )
    db_session.flush()


def _seed_app_clients(db_session: Session) -> None:
    existing = {c.client_id for c in db_session.scalars(select(AppClient)).all()}
    for client_data in _APP_CLIENTS:
        if client_data["client_id"] not in existing:
            db_session.add(AppClient(id=str(uuid4()), **client_data))
    db_session.flush()


def _seed_module_access(db_session: Session) -> None:
    for module_code in _ALL_MODULES:
        existing = db_session.scalar(
            select(TenantModuleAccess).where(
                TenantModuleAccess.tenant_id == DEFAULT_TENANT_ID,
                TenantModuleAccess.module_code == module_code,
            )
        )
        if existing is not None:
            continue
        db_session.add(
            TenantModuleAccess(
                id=str(uuid4()),
                tenant_id=DEFAULT_TENANT_ID,
                module_code=module_code,
                enabled=True,
            )
        )
    db_session.flush()


def _seed_initial_admin(db_session: Session) -> None:
    """Create the initial admin from config settings (production/staging)."""
    settings = get_settings()
    if not settings.admin_local_password:
        return

    username = settings.admin_local_username
    email = f"{username}@internal"
    existing = db_session.scalar(
        select(IdentityUser).where(
            (IdentityUser.email == email) | (IdentityUser.username == username),
            IdentityUser.deleted_at.is_(None),
        )
    )
    if existing is not None:
        # Repair the platform-admin binding for an already-seeded admin
        _bind_platform_admin(db_session, existing.id)
        return

    # 已有任意有效平台管理员（例如初始 admin 改了邮箱/用户名）时，不再重复创建
    has_platform_admin = db_session.scalar(
        select(PlatformUserRole.id)
        .join(Role, Role.id == PlatformUserRole.role_id)
        .join(IdentityUser, IdentityUser.id == PlatformUserRole.identity_user_id)
        .where(
            Role.code == "platform-admin",
            Role.tenant_id.is_(None),
            Role.deleted_at.is_(None),
            PlatformUserRole.deleted_at.is_(None),
            IdentityUser.deleted_at.is_(None),
        )
    )
    if has_platform_admin is not None:
        return

    user = IdentityUser(
        id=str(uuid4()),
        username=username,
        email=email,
        password_hash=hash_password(settings.admin_local_password),
        display_name=settings.admin_local_display_name,
        status="active",
    )
    db_session.add(user)
    db_session.flush()

    membership = TenantMembership(
        id=str(uuid4()),
        identity_user_id=user.id,
        tenant_id=DEFAULT_TENANT_ID,
        status="active",
    )
    db_session.add(membership)
    db_session.flush()

    for role_code in ("tenant-admin", "project-ops"):
        role = db_session.scalar(
            select(Role).where(Role.code == role_code, Role.tenant_id.is_(None))
        )
        if role:
            db_session.add(
                TenantMembershipRole(
                    id=str(uuid4()),
                    membership_id=membership.id,
                    role_id=role.id,
                )
            )
    membership.headquarters = True
    # Bootstrap: the seeded admin is also the first platform administrator
    _bind_platform_admin(db_session, user.id)
    db_session.flush()


def _seed_dev_admin(db_session: Session) -> None:
    existing = db_session.scalar(select(IdentityUser).where(IdentityUser.email == _DEV_ADMIN_EMAIL))
    if existing is not None:
        # Repair the platform-admin binding for an already-seeded admin
        _bind_platform_admin(db_session, existing.id)
        return

    user = IdentityUser(
        id=str(uuid4()),
        email=_DEV_ADMIN_EMAIL,
        password_hash=hash_password(_DEV_ADMIN_PASSWORD),
        display_name=_DEV_ADMIN_DISPLAY_NAME,
        status="active",
    )
    db_session.add(user)
    db_session.flush()

    membership = TenantMembership(
        id=str(uuid4()),
        identity_user_id=user.id,
        tenant_id=DEFAULT_TENANT_ID,
        status="active",
    )
    db_session.add(membership)
    db_session.flush()

    for role_code in ("tenant-admin", "project-ops"):
        role = db_session.scalar(
            select(Role).where(Role.code == role_code, Role.tenant_id.is_(None))
        )
        if role:
            db_session.add(
                TenantMembershipRole(
                    id=str(uuid4()),
                    membership_id=membership.id,
                    role_id=role.id,
                )
            )
    membership.headquarters = True
    # Bootstrap: the seeded dev admin is also the first platform administrator
    _bind_platform_admin(db_session, user.id)
    db_session.flush()
