"""审核人资格判定：角色可用性、审核权限、在职成员与供应商隔离。

供应商角色（brand-party、design-supplier）与绑定在本租户供应商主体下的账号
（含已解绑的历史账号）一律不得参与审批：保存配置、转交与审批执行三处共用本模块。
"""

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.domains.brand_party.models import BrandPartyAccount
from app.domains.identity.models import (
    IdentityUser,
    Role,
    TenantMembership,
    TenantMembershipRole,
    TenantModuleAccess,
)
from app.domains.identity.role_grants import permission_codes_for_role
from app.domains.workflow.errors import bad_request, forbidden, not_found

SUPPLIER_ROLE_CODES = frozenset({"brand-party", "design-supplier"})


def display_name(user: IdentityUser | None) -> str:
    if user is None:
        return "未知用户"
    return user.display_name or user.username or user.email or user.phone or user.id


def is_supplier_role(role: Role) -> bool:
    return role.tenant_id is None and role.code in SUPPLIER_ROLE_CODES


def _supplier_account_clause(tenant_id: str):
    """本租户内绑定过供应商主体的账号（含历史解绑记录）。"""
    return exists().where(
        BrandPartyAccount.identity_user_id == TenantMembership.identity_user_id,
        BrandPartyAccount.tenant_id == tenant_id,
    )


def is_supplier_account(db: Session, tenant_id: str, identity_user_id: str) -> bool:
    return (
        db.scalar(
            select(BrandPartyAccount.id)
            .where(
                BrandPartyAccount.identity_user_id == identity_user_id,
                BrandPartyAccount.tenant_id == tenant_id,
            )
            .limit(1)
        )
        is not None
    )


def require_review_module(db: Session, tenant_id: str, module_code: str) -> None:
    enabled = db.scalar(
        select(TenantModuleAccess.id).where(
            TenantModuleAccess.tenant_id == tenant_id,
            TenantModuleAccess.module_code == module_code,
            TenantModuleAccess.enabled.is_(True),
        )
    )
    if enabled is None:
        raise forbidden("MODULE_DISABLED", f"Required module not enabled: {module_code}")


def membership_roles(db: Session, membership_id: str | None) -> list[Role]:
    if not membership_id:
        return []
    return list(
        db.scalars(
            select(Role)
            .join(TenantMembershipRole, TenantMembershipRole.role_id == Role.id)
            .where(
                TenantMembershipRole.membership_id == membership_id,
                TenantMembershipRole.deleted_at.is_(None),
                Role.deleted_at.is_(None),
            )
        ).all()
    )


def is_supplier_subject(
    db: Session, tenant_id: str, identity_user_id: str, roles: list[Role]
) -> bool:
    if any(is_supplier_role(role) for role in roles):
        return True
    return is_supplier_account(db, tenant_id, identity_user_id)


def tenant_roles(db: Session, tenant_id: str) -> list[Role]:
    """本租户可用角色：租户级系统角色 + 本租户自定义角色。"""
    return list(
        db.scalars(
            select(Role)
            .where(
                ((Role.tenant_id == tenant_id) | Role.tenant_id.is_(None)),
                Role.scope == "tenant",
                Role.deleted_at.is_(None),
            )
            .order_by(Role.is_system.desc(), Role.name)
        ).all()
    )


def tenant_role(db: Session, tenant_id: str, role_id: str) -> Role | None:
    role = db.get(Role, role_id)
    if (
        role is None
        or role.deleted_at is not None
        or role.scope != "tenant"
        or role.tenant_id not in (None, tenant_id)
    ):
        return None
    return role


def role_member_counts(db: Session, tenant_id: str, role_ids: list[str]) -> dict[str, int]:
    """各角色在本租户的有效审核成员数：启用成员 + 启用账号，且不是供应商账号。"""
    if not role_ids:
        return {}
    rows = db.execute(
        select(
            TenantMembershipRole.role_id,
            func.count(func.distinct(TenantMembership.id)),
        )
        .join(TenantMembership, TenantMembership.id == TenantMembershipRole.membership_id)
        .join(IdentityUser, IdentityUser.id == TenantMembership.identity_user_id)
        .where(
            TenantMembershipRole.role_id.in_(role_ids),
            TenantMembershipRole.deleted_at.is_(None),
            TenantMembership.tenant_id == tenant_id,
            TenantMembership.status == "active",
            TenantMembership.deleted_at.is_(None),
            IdentityUser.status == "active",
            IdentityUser.deleted_at.is_(None),
            ~_supplier_account_clause(tenant_id),
        )
        .group_by(TenantMembershipRole.role_id)
    ).all()
    return {str(role_id): int(count) for role_id, count in rows}


def role_has_permission(db: Session, role: Role, tenant_id: str, permission: str) -> bool:
    return permission in permission_codes_for_role(db, role, tenant_id)


def validate_reviewer_role(
    db: Session, tenant_id: str, role_id: str, review_permission: str
) -> Role:
    """保存配置与转交共用的目标角色校验。"""
    role = tenant_role(db, tenant_id, role_id)
    if role is None:
        raise not_found("WORKFLOW_ROLE_NOT_FOUND", "审核角色不存在或不属于本租户")
    if is_supplier_role(role):
        raise bad_request(
            "WORKFLOW_ROLE_SUPPLIER_FORBIDDEN", f"供应商角色「{role.name}」不能参与审批"
        )
    if not role_has_permission(db, role, tenant_id, review_permission):
        raise bad_request(
            "WORKFLOW_ROLE_LACKS_PERMISSION",
            f"角色「{role.name}」未授予审核权限 {review_permission}",
        )
    if role_member_counts(db, tenant_id, [role.id]).get(role.id, 0) < 1:
        raise bad_request(
            "WORKFLOW_ROLE_HAS_NO_MEMBERS",
            f"角色「{role.name}」当前没有可审核的在职成员，请先分配成员",
        )
    return role
