"""审核人资格判定：角色可用性、审核权限、在职成员与供应商隔离。

供应商角色（brand-party、design-supplier）与绑定在本租户供应商主体下的账号
（含已解绑的历史账号）一律不得参与审批：保存配置、转交与审批执行三处共用本模块。

「有效审核成员」统一口径（成员人数、可指定人员、指定人员是否失效、待办可见性与审批
鉴权共用）：本租户启用成员 + 启用账号 + 持有对应角色 + 不是供应商账号。
"""

from collections import defaultdict

from sqlalchemy import ColumnElement, exists, or_, select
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
from app.domains.workflow.models import WorkflowTask, WorkflowTaskAssignee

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


def _eligible_member_conditions(tenant_id: str) -> list[ColumnElement[bool]]:
    """有效审核成员的公共条件（需与 TenantMembershipRole、TenantMembership、IdentityUser 连接）。"""
    return [
        TenantMembership.id == TenantMembershipRole.membership_id,
        IdentityUser.id == TenantMembership.identity_user_id,
        TenantMembershipRole.deleted_at.is_(None),
        TenantMembership.tenant_id == tenant_id,
        TenantMembership.status == "active",
        TenantMembership.deleted_at.is_(None),
        IdentityUser.status == "active",
        IdentityUser.deleted_at.is_(None),
        ~_supplier_account_clause(tenant_id),
    ]


def role_member_counts(db: Session, tenant_id: str, role_ids: list[str]) -> dict[str, int]:
    """各角色在本租户的有效审核成员数。"""
    return {
        role_id: len(members) for role_id, members in role_members(db, tenant_id, role_ids).items()
    }


def role_members(
    db: Session, tenant_id: str, role_ids: list[str] | set[str]
) -> dict[str, list[tuple[str, str]]]:
    """各角色的有效审核成员 ``role_id -> [(identity_user_id, 显示名)]``，按显示名排序。"""
    if not role_ids:
        return {}
    rows = db.execute(
        select(TenantMembershipRole.role_id, IdentityUser)
        .select_from(TenantMembershipRole)
        .join(TenantMembership, TenantMembership.id == TenantMembershipRole.membership_id)
        .join(IdentityUser, IdentityUser.id == TenantMembership.identity_user_id)
        .where(
            TenantMembershipRole.role_id.in_(list(role_ids)),
            *_eligible_member_conditions(tenant_id),
        )
    ).all()
    members: dict[str, dict[str, str]] = defaultdict(dict)
    for role_id, user in rows:
        members[str(role_id)][user.id] = display_name(user)
    return {
        role_id: sorted(users.items(), key=lambda pair: (pair[1], pair[0]))
        for role_id, users in members.items()
    }


def validate_approvers(db: Session, tenant_id: str, role: Role, user_ids: list[str]) -> list[str]:
    """节点与转交共用：指定审批人必须是该角色的有效审核成员，返回去重后的列表。"""
    unique_ids = list(dict.fromkeys(user_id for user_id in user_ids if user_id))
    if not unique_ids:
        return []
    eligible = {user_id for user_id, _ in role_members(db, tenant_id, [role.id]).get(role.id, [])}
    invalid = [user_id for user_id in unique_ids if user_id not in eligible]
    if invalid:
        users = {
            user.id: user
            for user in db.scalars(select(IdentityUser).where(IdentityUser.id.in_(invalid))).all()
        }
        details = []
        for user_id in invalid:
            user = users.get(user_id)
            if user is None:
                reason = "账号不存在"
            elif is_supplier_account(db, tenant_id, user_id):
                reason = "供应商账号不能参与审批"
            else:
                reason = f"不是角色「{role.name}」的在职成员"
            details.append({"user_id": user_id, "name": display_name(user), "reason": reason})
        names = "、".join(f"{item['name']}（{item['reason']}）" for item in details[:5])
        raise bad_request(
            "WORKFLOW_APPROVER_INVALID",
            f"指定审批人不合规：{names}",
            detail={"users": details},
        )
    return unique_ids


def _valid_assignee_exists(tenant_id: str) -> ColumnElement[bool]:
    """当前待办（关联外层 WorkflowTask）仍存在至少 1 名有效的指定审批人。"""
    return exists().where(
        WorkflowTaskAssignee.task_id == WorkflowTask.id,
        WorkflowTaskAssignee.deleted_at.is_(None),
        TenantMembership.identity_user_id == WorkflowTaskAssignee.identity_user_id,
        TenantMembershipRole.role_id == WorkflowTask.assignee_role_id,
        *_eligible_member_conditions(tenant_id),
    )


def task_open_to_user(tenant_id: str, identity_user_id: str) -> ColumnElement[bool]:
    """待办对该用户开放（关联外层 WorkflowTask）：未指定人员、指定人员已全部失效，或本人在名单中。

    只表达「指定人员」这一层；角色归属、审核权限与供应商隔离由调用方另行校验。
    """
    in_list = exists().where(
        WorkflowTaskAssignee.task_id == WorkflowTask.id,
        WorkflowTaskAssignee.identity_user_id == identity_user_id,
        WorkflowTaskAssignee.deleted_at.is_(None),
    )
    return or_(~_valid_assignee_exists(tenant_id), in_list)


def task_assignee_states(
    db: Session, tenant_id: str, tasks: list[WorkflowTask]
) -> dict[str, tuple[str, list[str]]]:
    """各待办的派发方式与指定人员 ``task_id -> (assignee_mode, [指定人员显示名])``。"""
    if not tasks:
        return {}
    rows = db.execute(
        select(WorkflowTaskAssignee.task_id, IdentityUser)
        .join(IdentityUser, IdentityUser.id == WorkflowTaskAssignee.identity_user_id)
        .where(
            WorkflowTaskAssignee.task_id.in_([task.id for task in tasks]),
            WorkflowTaskAssignee.deleted_at.is_(None),
        )
        .order_by(WorkflowTaskAssignee.created_at, WorkflowTaskAssignee.id)
    ).all()
    assigned: dict[str, list[IdentityUser]] = defaultdict(list)
    for task_id, user in rows:
        assigned[str(task_id)].append(user)
    members = role_members(db, tenant_id, {task.assignee_role_id for task in tasks})
    states: dict[str, tuple[str, list[str]]] = {}
    for task in tasks:
        users = assigned.get(task.id, [])
        if not users:
            states[task.id] = ("role", [])
            continue
        eligible = {user_id for user_id, _ in members.get(task.assignee_role_id, [])}
        mode = "users" if any(user.id in eligible for user in users) else "fallback"
        states[task.id] = (mode, [display_name(user) for user in users])
    return states


def tasks_open_to_user(
    db: Session, tenant_id: str, task_ids: list[str], identity_user_id: str
) -> set[str]:
    """批量判断哪些待办在「指定人员」层面对该用户开放。"""
    if not task_ids:
        return set()
    return set(
        db.scalars(
            select(WorkflowTask.id).where(
                WorkflowTask.id.in_(task_ids),
                task_open_to_user(tenant_id, identity_user_id),
            )
        ).all()
    )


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
