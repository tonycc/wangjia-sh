"""本租户对项目运营、产品供应商和设计供应商的权限覆盖。

全局角色模板保持不变。某个租户保存过覆盖后，该租户成员只使用覆盖里的权限。
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.identity.models import (
    Permission,
    Role,
    RolePermission,
    TenantSystemRoleOverride,
    TenantSystemRoleOverridePermission,
)

EDITABLE_SYSTEM_ROLE_CODES = frozenset({"project-ops", "brand-party", "design-supplier"})
BRAND_PARTY_PERMISSIONS = frozenset({
    "overview:read",
    "material:read",
    "material:own:write",
    "material:brand:manage",
    "material:product:manage",
})


def is_tenant_editable_system_role(role: Role) -> bool:
    return (
        role.is_system
        and role.tenant_id is None
        and role.scope == "tenant"
        and role.code in EDITABLE_SYSTEM_ROLE_CODES
    )


def permission_codes_for_role(db: Session, role: Role, tenant_id: str | None) -> list[str]:
    if tenant_id and is_tenant_editable_system_role(role):
        override = db.scalar(
            select(TenantSystemRoleOverride).where(
                TenantSystemRoleOverride.tenant_id == tenant_id,
                TenantSystemRoleOverride.role_id == role.id,
                TenantSystemRoleOverride.deleted_at.is_(None),
            )
        )
        if override is not None:
            codes = db.scalars(
                select(Permission.code)
                .join(
                    TenantSystemRoleOverridePermission,
                    TenantSystemRoleOverridePermission.permission_id == Permission.id,
                )
                .where(
                    TenantSystemRoleOverridePermission.override_id == override.id,
                    TenantSystemRoleOverridePermission.deleted_at.is_(None),
                    Permission.deleted_at.is_(None),
                )
            ).all()
            return sorted(codes)

    codes = db.scalars(
        select(Permission.code)
        .select_from(RolePermission)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(
            RolePermission.role_id == role.id,
            RolePermission.deleted_at.is_(None),
            Permission.deleted_at.is_(None),
        )
    ).all()
    return sorted(codes)
