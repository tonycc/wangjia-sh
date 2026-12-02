"""项目运营与设计供应商的数据范围。

总公司看本租户全部项目和算量，包括未分配公司的历史数据。
其他公司看自己和全部下级公司，不再区分分公司和项目公司。
设计供应商账号只看关联到本设计供应商的项目和算量。是否属于设计供应商以账号关联
（brand_party_accounts 绑定到 supplier_category=design 的主体）为准，不依赖角色编码，
因此只配自定义角色的设计师账号同样受限；关联或供应商停用后范围为空，不会放开。
非管理员自定义角色若既未关联设计供应商、也未归属总公司或有效组织，默认范围为空，
不会放开到本租户全部项目。
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.brand_party.models import BrandParty, BrandPartyAccount
from app.domains.identity.models import Organization, TenantMembership
from app.domains.projects.models import Project

PROJECT_OPS_ROLE = "project-ops"
DESIGN_SUPPLIER_ROLE = "design-supplier"
_UNRESTRICTED_ADMIN_ROLES = frozenset({"platform-admin", "tenant-admin"})


@dataclass(frozen=True, slots=True)
class CompanyScope:
    unrestricted: bool
    organization_ids: frozenset[str]
    requires_company: bool
    design_supplier_id: str | None = None
    design_supplier_scoped: bool = False

    @classmethod
    def allow_all(cls) -> "CompanyScope":
        return cls(True, frozenset(), False)


def is_project_ops_code(code: str) -> bool:
    return code == PROJECT_OPS_ROLE


def is_design_supplier_code(code: str) -> bool:
    return code == DESIGN_SUPPLIER_ROLE


def _company_and_descendant_ids(db: Session, tenant_id: str, root_id: str) -> set[str]:
    ids = {root_id}
    frontier = [root_id]
    while frontier:
        child_ids = db.scalars(
            select(Organization.id).where(
                Organization.tenant_id == tenant_id,
                Organization.parent_id.in_(frontier),
                Organization.deleted_at.is_(None),
            )
        ).all()
        frontier = [child_id for child_id in child_ids if child_id not in ids]
        ids.update(frontier)
    return ids


def _resolve_design_supplier_id(db: Session, subject) -> str | None:
    if not subject.tenant_id or not subject.identity_user_id:
        return None
    return db.scalar(
        select(BrandParty.id)
        .join(BrandPartyAccount, BrandPartyAccount.brand_party_id == BrandParty.id)
        .where(
            BrandPartyAccount.identity_user_id == subject.identity_user_id,
            BrandPartyAccount.tenant_id == subject.tenant_id,
            BrandPartyAccount.status == "active",
            BrandPartyAccount.deleted_at.is_(None),
            BrandParty.tenant_id == subject.tenant_id,
            BrandParty.supplier_category == "design",
            BrandParty.status == "active",
            BrandParty.deleted_at.is_(None),
        )
    )


def _is_linked_to_design_supplier(db: Session, subject) -> bool:
    """账号是否仍绑定在某个设计供应商下。

    只要关联未删除就算，不看账号或供应商是否启用：停用不能让账号退回到不受限。
    """
    if not subject.tenant_id or not subject.identity_user_id:
        return False
    return (
        db.scalar(
            select(BrandPartyAccount.id)
            .join(BrandParty, BrandPartyAccount.brand_party_id == BrandParty.id)
            .where(
                BrandPartyAccount.identity_user_id == subject.identity_user_id,
                BrandPartyAccount.tenant_id == subject.tenant_id,
                BrandPartyAccount.deleted_at.is_(None),
                BrandParty.tenant_id == subject.tenant_id,
                BrandParty.supplier_category == "design",
            )
            .limit(1)
        )
        is not None
    )


def _resolve_membership_org_scope(
    db: Session,
    subject,
    *,
    requires_company: bool,
) -> CompanyScope:
    if not subject.membership_id or not subject.tenant_id:
        return (
            CompanyScope(True, frozenset(), False)
            if requires_company
            else CompanyScope(False, frozenset(), False)
        )
    membership = db.get(TenantMembership, subject.membership_id)
    if (
        membership is None
        or membership.deleted_at is not None
        or membership.tenant_id != subject.tenant_id
    ):
        return CompanyScope(False, frozenset(), requires_company)
    if membership.headquarters:
        return CompanyScope(True, frozenset(), requires_company)
    if not membership.organization_id:
        return CompanyScope(False, frozenset(), requires_company)
    org = db.get(Organization, membership.organization_id)
    if org is None or org.deleted_at is not None or org.tenant_id != subject.tenant_id:
        return CompanyScope(False, frozenset(), requires_company)
    visible_ids = _company_and_descendant_ids(db, subject.tenant_id, org.id)
    return CompanyScope(False, frozenset(visible_ids), requires_company)


def resolve_company_scope(db: Session, subject) -> CompanyScope:
    roles = subject.roles or []
    if not roles or any(code in _UNRESTRICTED_ADMIN_ROLES for code in roles):
        return CompanyScope(True, frozenset(), False)

    if is_project_ops_code_in(roles):
        return _resolve_membership_org_scope(db, subject, requires_company=True)

    if is_design_supplier_code_in(roles) or _is_linked_to_design_supplier(db, subject):
        supplier_id = _resolve_design_supplier_id(db, subject)
        return CompanyScope(
            unrestricted=False,
            organization_ids=frozenset(),
            requires_company=False,
            design_supplier_id=supplier_id,
            design_supplier_scoped=True,
        )

    # 非管理员自定义角色：既未绑定设计供应商，则仅按成员所属公司/总公司授权；
    # 未归属总公司或有效组织时范围为空，避免漏配设计供应商时看到全租户项目。
    return _resolve_membership_org_scope(db, subject, requires_company=False)


def is_project_ops_code_in(roles: list[str] | None) -> bool:
    return any(is_project_ops_code(code) for code in roles or [])


def is_design_supplier_code_in(roles: list[str] | None) -> bool:
    return any(is_design_supplier_code(code) for code in roles or [])


def visible_project_codes(
    db: Session, tenant_id: str | None, scope: CompanyScope
) -> set[str] | None:
    if scope.unrestricted or not tenant_id:
        return None
    if scope.design_supplier_scoped:
        if not scope.design_supplier_id:
            return set()
        return set(
            db.scalars(
                select(Project.code).where(
                    Project.tenant_id == tenant_id,
                    Project.deleted_at.is_(None),
                    Project.design_supplier_id == scope.design_supplier_id,
                )
            ).all()
        )
    if not scope.organization_ids:
        return set()
    return set(
        db.scalars(
            select(Project.code).where(
                Project.tenant_id == tenant_id,
                Project.deleted_at.is_(None),
                Project.organization_id.in_(scope.organization_ids),
            )
        ).all()
    )
