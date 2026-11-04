"""项目运营的公司数据范围。

总公司看本租户全部项目和算量，包括未分配公司的历史数据。
分公司看自己和下属项目公司。项目公司只看自己。
没有项目运营角色的账号不按公司过滤。
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.identity.models import Organization, TenantMembership
from app.domains.projects.models import Project

PROJECT_OPS_ROLE = "project-ops"


@dataclass(frozen=True, slots=True)
class CompanyScope:
    unrestricted: bool
    organization_ids: frozenset[str]
    requires_company: bool

    @classmethod
    def allow_all(cls) -> "CompanyScope":
        return cls(True, frozenset(), False)


def is_project_ops_code(code: str) -> bool:
    return code == PROJECT_OPS_ROLE


def resolve_company_scope(db: Session, subject) -> CompanyScope:
    requires_company = is_project_ops_code_in(subject.roles)
    if not requires_company or not subject.membership_id or not subject.tenant_id:
        return CompanyScope(True, frozenset(), False)
    membership = db.get(TenantMembership, subject.membership_id)
    if (
        membership is None
        or membership.deleted_at is not None
        or membership.tenant_id != subject.tenant_id
    ):
        return CompanyScope(False, frozenset(), True)
    if membership.headquarters:
        return CompanyScope(True, frozenset(), True)
    if not membership.organization_id:
        return CompanyScope(False, frozenset(), True)
    org = db.get(Organization, membership.organization_id)
    if org is None or org.deleted_at is not None or org.tenant_id != subject.tenant_id:
        return CompanyScope(False, frozenset(), True)
    ids = {org.id}
    if org.kind == "branch":
        child_ids = db.scalars(
            select(Organization.id).where(
                Organization.tenant_id == subject.tenant_id,
                Organization.parent_id == org.id,
                Organization.deleted_at.is_(None),
            )
        ).all()
        ids.update(child_ids)
    return CompanyScope(False, frozenset(ids), True)


def is_project_ops_code_in(roles: list[str] | None) -> bool:
    return any(is_project_ops_code(code) for code in roles or [])


def visible_project_codes(
    db: Session, tenant_id: str | None, scope: CompanyScope
) -> set[str] | None:
    if scope.unrestricted or not tenant_id:
        return None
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
