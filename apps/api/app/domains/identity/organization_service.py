from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domains.identity.models import (
    Organization,
    Role,
    Tenant,
    TenantMembership,
    TenantMembershipRole,
)
from app.domains.identity.org_scope import CompanyScope
from app.domains.identity.organization_schemas import (
    CreateOrganizationRequest,
    OrganizationNode,
    OrganizationTreeResponse,
    TenantProfile,
    UpdateOrganizationRequest,
    UpdateTenantProfileRequest,
)


class OrganizationService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_profile(self, tenant_id: str) -> TenantProfile:
        tenant = self._tenant(tenant_id)
        return self._profile(tenant)

    def update_profile(self, tenant_id: str, data: UpdateTenantProfileRequest) -> TenantProfile:
        tenant = self._tenant(tenant_id)
        tenant.name = data.name.strip()
        tenant.contact_name = data.contact_name
        tenant.phone = data.phone
        tenant.address = data.address
        tenant.description = data.description
        tenant.version += 1
        self.db.flush()
        return self._profile(tenant)

    def list_nodes(self, tenant_id: str, scope: CompanyScope) -> OrganizationTreeResponse:
        tenant = self._tenant(tenant_id)
        organizations = list(
            self.db.scalars(
                select(Organization).where(
                    Organization.tenant_id == tenant_id,
                    Organization.deleted_at.is_(None),
                )
            ).all()
        )
        memberships = list(
            self.db.scalars(
                select(TenantMembership).where(
                    TenantMembership.tenant_id == tenant_id,
                    TenantMembership.deleted_at.is_(None),
                )
            ).all()
        )
        admin_membership_ids = self._tenant_admin_membership_ids(memberships)
        hq_count = sum(
            1
            for member in memberships
            if member.headquarters
            or (member.organization_id is None and member.id in admin_membership_ids)
        )
        counts: dict[str, int] = {}
        for member in memberships:
            if member.organization_id:
                counts[member.organization_id] = counts.get(member.organization_id, 0) + 1
        visible_ids = None if scope.unrestricted else scope.organization_ids
        nodes = [
            OrganizationNode(
                id=tenant.id,
                kind="headquarters",
                name=tenant.name,
                status="active",
                direct_member_count=hq_count,
            )
        ]
        if visible_ids is None or visible_ids:
            for org in organizations:
                if visible_ids is not None and org.id not in visible_ids:
                    continue
                nodes.append(
                    OrganizationNode(
                        id=org.id,
                        parent_id=org.parent_id,
                        kind="branch" if org.kind == "branch" else "project",
                        name=org.name,
                        status="active" if org.status == "active" else "disabled",
                        remark=org.remark,
                        direct_member_count=counts.get(org.id, 0),
                    )
                )
        if visible_ids is not None:
            nodes = [node for node in nodes if node.kind != "headquarters"]
        return OrganizationTreeResponse(
            nodes=nodes,
            can_select_headquarters=scope.unrestricted,
        )

    def create(
        self, tenant_id: str, data: CreateOrganizationRequest, actor_id: str
    ) -> OrganizationNode:
        self._tenant(tenant_id)
        name = data.name.strip()
        parent_id = data.parent_id
        if data.kind == "branch":
            if parent_id:
                raise ValueError("直接挂在总公司下的公司不能再指定上级")
            parent_id = None
        else:
            parent = self._active_org(tenant_id, parent_id)
            parent_id = parent.id
        self._ensure_unique_name(tenant_id, parent_id, name)
        org = Organization(
            id=str(uuid4()),
            tenant_id=tenant_id,
            parent_id=parent_id,
            kind=data.kind,
            name=name,
            status="active",
            remark=data.remark,
            created_by=actor_id,
            updated_by=actor_id,
        )
        self.db.add(org)
        self.db.flush()
        return self._node(org, 0)

    def update(
        self,
        tenant_id: str,
        organization_id: str,
        data: UpdateOrganizationRequest,
        actor_id: str,
    ) -> OrganizationNode:
        org = self._org(tenant_id, organization_id)
        if data.name is not None and data.name.strip() != org.name:
            self._ensure_unique_name(tenant_id, org.parent_id, data.name.strip(), exclude_id=org.id)
            org.name = data.name.strip()
        if "remark" in data.model_fields_set:
            org.remark = data.remark
        if data.status is not None:
            org.status = data.status
        org.updated_by = actor_id
        org.version += 1
        self.db.flush()
        count = self.db.scalar(
            select(func.count())
            .select_from(TenantMembership)
            .where(
                TenantMembership.organization_id == org.id,
                TenantMembership.deleted_at.is_(None),
            )
        )
        return self._node(org, int(count or 0))

    def _tenant(self, tenant_id: str) -> Tenant:
        tenant = self.db.scalar(
            select(Tenant).where(Tenant.id == tenant_id, Tenant.deleted_at.is_(None))
        )
        if tenant is None:
            raise ValueError("Tenant not found")
        return tenant

    def _org(self, tenant_id: str, organization_id: str | None) -> Organization:
        if not organization_id:
            raise ValueError("请选择上级公司")
        org = self.db.get(Organization, organization_id)
        if org is None or org.deleted_at is not None or org.tenant_id != tenant_id:
            raise ValueError("所属公司不存在")
        return org

    def _active_org(self, tenant_id: str, organization_id: str | None) -> Organization:
        org = self._org(tenant_id, organization_id)
        if org.status != "active":
            raise ValueError("所属公司已停用")
        return org

    def _ensure_unique_name(
        self,
        tenant_id: str,
        parent_id: str | None,
        name: str,
        exclude_id: str | None = None,
    ) -> None:
        stmt = select(Organization.id).where(
            Organization.tenant_id == tenant_id,
            Organization.name == name,
            Organization.deleted_at.is_(None),
        )
        if parent_id is None:
            stmt = stmt.where(Organization.parent_id.is_(None))
        else:
            stmt = stmt.where(Organization.parent_id == parent_id)
        if exclude_id:
            stmt = stmt.where(Organization.id != exclude_id)
        if self.db.scalar(stmt.limit(1)) is not None:
            raise ValueError("同一上级下已有同名公司")

    def _tenant_admin_membership_ids(self, memberships: list[TenantMembership]) -> set[str]:
        membership_ids = [member.id for member in memberships]
        if not membership_ids:
            return set()
        return set(
            self.db.scalars(
                select(TenantMembershipRole.membership_id)
                .join(Role, Role.id == TenantMembershipRole.role_id)
                .where(
                    TenantMembershipRole.membership_id.in_(membership_ids),
                    TenantMembershipRole.deleted_at.is_(None),
                    Role.code == "tenant-admin",
                    Role.deleted_at.is_(None),
                    Role.tenant_id.is_(None),
                )
            ).all()
        )

    @staticmethod
    def _profile(tenant: Tenant) -> TenantProfile:
        return TenantProfile(
            id=tenant.id,
            code=tenant.code,
            name=tenant.name,
            contact_name=tenant.contact_name,
            phone=tenant.phone,
            address=tenant.address,
            description=tenant.description,
        )

    @staticmethod
    def _node(org: Organization, member_count: int) -> OrganizationNode:
        return OrganizationNode(
            id=org.id,
            parent_id=org.parent_id,
            kind="branch" if org.kind == "branch" else "project",
            name=org.name,
            status="active" if org.status == "active" else "disabled",
            remark=org.remark,
            direct_member_count=member_count,
        )
