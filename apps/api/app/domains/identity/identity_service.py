from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.domains.identity.identity_schemas import (
    MemberInfo,
    MembershipInfo,
    MeResponse,
    ModuleAccessItem,
    RoleResponse,
    SessionItem,
    TenantInfo,
)
from app.domains.identity.models import (
    IdentityUser,
    Permission,
    RefreshToken,
    Role,
    RolePermission,
    Tenant,
    TenantMembership,
    TenantMembershipRole,
    TenantModuleAccess,
    UserSession,
)

_PROMOTION_BLACKLIST = {
    "platform:*",
    "tenant:role:manage",
    "tenant:member:manage",
    "tenant:invite",
}


def _is_blacklisted(perm_code: str) -> bool:
    if perm_code.startswith("platform:"):
        return True
    return perm_code in _PROMOTION_BLACKLIST


class IdentityService:
    def __init__(self, db_session: Session) -> None:
        self.db = db_session

    # ------------------------------------------------------------------
    # me
    # ------------------------------------------------------------------
    def get_me(
        self,
        identity_user_id: str,
        tenant_id: str | None,
        membership_id: str | None,
        client_id: str,
        client_type: str,
        roles: list[str],
        permissions: list[str],
        session_id: str,
        session_expires_at: datetime,
    ) -> MeResponse:
        user = self.db.get(IdentityUser, identity_user_id)
        if user is None:
            raise ValueError("User not found")

        tenant = None
        membership = None
        modules: list[str] = []

        if tenant_id:
            t = self.db.get(Tenant, tenant_id)
            if t:
                tenant = TenantInfo(id=t.id, name=t.name, code=t.code)
            if membership_id:
                m = self.db.get(TenantMembership, membership_id)
                if m:
                    membership = MembershipInfo(id=m.id, joined_at=m.joined_at)
            # Get enabled modules
            module_accesses = self.db.scalars(
                select(TenantModuleAccess).where(
                    TenantModuleAccess.tenant_id == tenant_id,
                    TenantModuleAccess.enabled.is_(True),
                )
            ).all()
            modules = [ma.module_code for ma in module_accesses]

        return MeResponse(
            identity_user_id=user.id,
            username=user.username,
            display_name=user.display_name,
            subject_scope="platform" if tenant_id is None else "tenant",
            tenant=tenant,
            membership=membership,
            client_id=client_id,
            client_type=client_type,
            roles=roles,
            permissions=permissions,
            modules_enabled=modules,
            session_id=session_id,
            session_expires_at=session_expires_at,
        )

    # ------------------------------------------------------------------
    # sessions
    # ------------------------------------------------------------------
    def list_my_sessions(
        self, identity_user_id: str, current_session_id: str
    ) -> list[SessionItem]:
        sessions = self.db.scalars(
            select(UserSession).where(
                UserSession.identity_user_id == identity_user_id,
            )
        ).all()
        return [
            SessionItem(
                id=s.id,
                client_id=s.client_id,
                client_type=s.client_type,
                device_label=s.device_label,
                user_agent=s.user_agent,
                ip_address=s.ip_address,
                issued_at=s.issued_at,
                last_seen_at=s.last_seen_at,
                expires_at=s.expires_at,
                is_current=s.id == current_session_id,
                revoked_at=s.revoked_at,
            )
            for s in sessions
        ]

    def revoke_session(
        self, session_id: str, identity_user_id: str
    ) -> None:
        session = self.db.get(UserSession, session_id)
        if session is None or session.identity_user_id != identity_user_id:
            raise ValueError("Session not found")
        session.revoked_at = datetime.now(UTC)
        session.revoked_reason = "user_action"
        self.db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.session_id == session_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=datetime.now(UTC))
        )

    def list_member_sessions(
        self, tenant_id: str, member_id: str
    ) -> list[SessionItem]:
        # Verify member belongs to tenant
        membership = self.db.scalar(
            select(TenantMembership).where(
                TenantMembership.identity_user_id == member_id,
                TenantMembership.tenant_id == tenant_id,
            )
        )
        if membership is None:
            raise ValueError("Member not found in this tenant")

        sessions = self.db.scalars(
            select(UserSession).where(
                UserSession.identity_user_id == member_id,
                UserSession.tenant_id == tenant_id,
            )
        ).all()
        return [
            SessionItem(
                id=s.id,
                client_id=s.client_id,
                client_type=s.client_type,
                device_label=s.device_label,
                user_agent=s.user_agent,
                ip_address=s.ip_address,
                issued_at=s.issued_at,
                last_seen_at=s.last_seen_at,
                expires_at=s.expires_at,
                is_current=False,
                revoked_at=s.revoked_at,
            )
            for s in sessions
        ]

    def revoke_member_session(
        self, session_id: str, tenant_id: str
    ) -> None:
        session = self.db.get(UserSession, session_id)
        if session is None or session.tenant_id != tenant_id:
            raise ValueError("Session not found")
        session.revoked_at = datetime.now(UTC)
        session.revoked_reason = "admin_revoke"
        self.db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.session_id == session_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=datetime.now(UTC))
        )

    # ------------------------------------------------------------------
    # module access
    # ------------------------------------------------------------------
    def get_tenant_modules(self, tenant_id: str) -> list[ModuleAccessItem]:
        accesses = self.db.scalars(
            select(TenantModuleAccess).where(
                TenantModuleAccess.tenant_id == tenant_id,
            )
        ).all()
        return [
            ModuleAccessItem(
                module_code=a.module_code,
                enabled=a.enabled,
                enabled_at=a.enabled_at,
                disabled_at=a.disabled_at,
            )
            for a in accesses
        ]

    def set_tenant_module(
        self, tenant_id: str, module_code: str, enabled: bool
    ) -> ModuleAccessItem:
        access = self.db.scalar(
            select(TenantModuleAccess).where(
                TenantModuleAccess.tenant_id == tenant_id,
                TenantModuleAccess.module_code == module_code,
            )
        )
        if access is None:
            access = TenantModuleAccess(
                id=str(uuid4()),
                tenant_id=tenant_id,
                module_code=module_code,
                enabled=enabled,
            )
            self.db.add(access)
        else:
            access.enabled = enabled

        now = datetime.now(UTC)
        if enabled:
            access.enabled_at = now
            access.disabled_at = None
        else:
            access.disabled_at = now
            access.enabled_at = None

        self.db.flush()

        # Bump permission_version for all members in this tenant
        self._bump_tenant_permission_versions(tenant_id)

        return ModuleAccessItem(
            module_code=access.module_code,
            enabled=access.enabled,
            enabled_at=access.enabled_at,
            disabled_at=access.disabled_at,
        )

    # ------------------------------------------------------------------
    # roles
    # ------------------------------------------------------------------
    def list_tenant_roles(self, tenant_id: str) -> list[RoleResponse]:
        roles = self.db.scalars(
            select(Role).where(
                (Role.tenant_id == tenant_id)
                | (Role.tenant_id.is_(None)),  # platform template roles
            )
        ).all()
        return [self._role_to_response(r) for r in roles]

    def create_tenant_role(
        self, tenant_id: str, code: str, name: str,
        description: str | None, permissions: list[str],
    ) -> RoleResponse:
        # Check code uniqueness
        existing = self.db.scalar(
            select(Role).where(
                (Role.tenant_id == tenant_id) & (Role.code == code)
            )
        )
        if existing:
            raise ValueError("ROLE_CODE_EXISTS")

        # Validate permissions exist
        all_perms = self.db.scalars(
            select(Permission).where(Permission.code.in_(permissions))
        ).all()
        found_codes = {p.code for p in all_perms}
        for p in permissions:
            if p not in found_codes:
                raise ValueError(f"Unknown permission: {p}")
            if _is_blacklisted(p):
                raise ValueError(f"PERMISSION_PROMOTION_DENIED: {p}")

        role = Role(
            id=str(uuid4()),
            tenant_id=tenant_id,
            code=code,
            scope="tenant",
            name=name,
            description=description,
            is_system=False,
        )
        self.db.add(role)
        self.db.flush()

        for perm_code in permissions:
            perm = next(p for p in all_perms if p.code == perm_code)
            self.db.add(
                RolePermission(
                    id=str(uuid4()), role_id=role.id, permission_id=perm.id
                )
            )
        self.db.flush()
        return self._role_to_response(role)

    def update_tenant_role(
        self, tenant_id: str, role_id: str,
        name: str | None, description: str | None,
        permissions: list[str] | None,
    ) -> RoleResponse:
        role = self.db.get(Role, role_id)
        if role is None or (
            role.tenant_id is not None and role.tenant_id != tenant_id
        ):
            raise ValueError("Role not found")
        if role.is_system:
            raise ValueError("SYSTEM_ROLE_IMMUTABLE")

        if name is not None:
            role.name = name
        if description is not None:
            role.description = description

        if permissions is not None:
            # Validate
            all_perms = self.db.scalars(
                select(Permission).where(Permission.code.in_(permissions))
            ).all()
            found_codes = {p.code for p in all_perms}
            for p in permissions:
                if p not in found_codes:
                    raise ValueError(f"Unknown permission: {p}")
                if _is_blacklisted(p):
                    raise ValueError(f"PERMISSION_PROMOTION_DENIED: {p}")

            # Remove old bindings (hard-delete for join table to respect UNIQUE)
            self.db.execute(
                delete(RolePermission).where(RolePermission.role_id == role_id)
            )
            # Add new bindings
            for perm_code in permissions:
                perm = next(p for p in all_perms if p.code == perm_code)
                self.db.add(
                    RolePermission(
                        id=str(uuid4()), role_id=role.id, permission_id=perm.id
                    )
                )

            # Bump all memberships bound to this role
            self._bump_membership_versions_for_role(role_id)

        self.db.flush()
        return self._role_to_response(role)

    def delete_tenant_role(self, tenant_id: str, role_id: str) -> None:
        role = self.db.get(Role, role_id)
        if role is None or (
            role.tenant_id is not None and role.tenant_id != tenant_id
        ):
            raise ValueError("Role not found")
        if role.is_system:
            raise ValueError("SYSTEM_ROLE_IMMUTABLE")

        # Bump before deleting
        self._bump_membership_versions_for_role(role_id)

        # Unbind all membership-role links (hard-delete for join table)
        self.db.execute(
            delete(TenantMembershipRole).where(
                TenantMembershipRole.role_id == role_id
            )
        )
        # Soft-delete role
        role.deleted_at = datetime.now(UTC)
        self.db.flush()

    # ------------------------------------------------------------------
    # memberships
    # ------------------------------------------------------------------
    def list_tenant_members(self, tenant_id: str) -> list[MemberInfo]:
        memberships = self.db.scalars(
            select(TenantMembership).where(
                TenantMembership.tenant_id == tenant_id,
            )
        ).all()
        result: list[MemberInfo] = []
        for m in memberships:
            user = self.db.get(IdentityUser, m.identity_user_id)
            if user is None:
                continue
            # Get roles
            role_ids = self.db.scalars(
                select(TenantMembershipRole.role_id).where(
                    TenantMembershipRole.membership_id == m.id,
                )
            ).all()
            resolved_roles = (
                self.db.scalars(select(Role).where(Role.id.in_(role_ids))).all()
                if role_ids
                else []
            )
            result.append(
                MemberInfo(
                    membership_id=m.id,
                    identity_user_id=user.id,
                    username=user.username,
                    display_name=user.display_name,
                    email=user.email,
                    status=m.status,
                    roles=[r.code for r in resolved_roles],
                    joined_at=m.joined_at,
                    last_login_at=user.last_login_at,
                    mfa_enabled=user.mfa_enabled,
                )
            )
        return result

    def set_member_roles(
        self, tenant_id: str, member_id: str, role_ids: list[str]
    ) -> MemberInfo:
        membership = self.db.scalar(
            select(TenantMembership).where(
                TenantMembership.identity_user_id == member_id,
                TenantMembership.tenant_id == tenant_id,
            )
        )
        if membership is None:
            raise ValueError("Member not found")

        # Validate roles belong to this tenant or are platform templates
        roles = self.db.scalars(
            select(Role).where(Role.id.in_(role_ids))
        ).all()
        for role in roles:
            if role.scope == "platform" and role.code != "tenant-admin":
                raise ValueError("CROSS_TENANT_ROLE")
            if role.tenant_id is not None and role.tenant_id != tenant_id:
                raise ValueError("CROSS_TENANT_ROLE")

        # Check last tenant-admin constraint
        current_tenant_admin_roles = self.db.scalars(
            select(TenantMembershipRole).join(
                Role, Role.id == TenantMembershipRole.role_id
            ).where(
                TenantMembershipRole.membership_id == membership.id,
                Role.code == "tenant-admin",
            )
        ).all()
        new_has_tenant_admin = any(
            r.code == "tenant-admin" for r in roles
        )
        if current_tenant_admin_roles and not new_has_tenant_admin:
            # Check this is the last tenant-admin
            other_admins = self.db.scalar(
                select(func.count(TenantMembershipRole.id))
                .join(Role, Role.id == TenantMembershipRole.role_id)
                .where(
                    Role.code == "tenant-admin",
                    TenantMembershipRole.membership_id != membership.id,
                )
                .where(
                    TenantMembershipRole.membership_id.in_(
                        select(TenantMembership.id).where(
                            TenantMembership.tenant_id == tenant_id,
                        )
                    )
                )
            )
            if other_admins == 0:
                raise ValueError("LAST_TENANT_ADMIN_REQUIRED")

        # Remove old bindings (hard-delete for join table to respect UNIQUE)
        self.db.execute(
            delete(TenantMembershipRole).where(
                TenantMembershipRole.membership_id == membership.id
            )
        )
        # Add new bindings
        for role_id in role_ids:
            self.db.add(
                TenantMembershipRole(
                    id=str(uuid4()),
                    membership_id=membership.id,
                    role_id=role_id,
                )
            )

        # Bump
        membership.permission_version += 1
        self.db.flush()

        user = self.db.get(IdentityUser, membership.identity_user_id)
        return MemberInfo(
            membership_id=membership.id,
            identity_user_id=membership.identity_user_id,
            display_name=user.display_name if user else None,
            email=user.email if user else "",
            status=membership.status,
            roles=[r.code for r in roles],
            joined_at=membership.joined_at,
        )

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _role_to_response(self, role: Role) -> RoleResponse:
        rps = self.db.scalars(
            select(RolePermission).where(RolePermission.role_id == role.id)
        ).all()
        perm_ids = [rp.permission_id for rp in rps]
        perms = (
            self.db.scalars(
                select(Permission).where(Permission.id.in_(perm_ids))
            ).all()
            if perm_ids
            else []
        )
        return RoleResponse(
            id=role.id,
            code=role.code,
            scope=role.scope,
            name=role.name,
            is_system=role.is_system,
            tenant_id=role.tenant_id,
            description=role.description,
            permissions=[p.code for p in perms],
        )

    def _bump_tenant_permission_versions(self, tenant_id: str) -> None:
        self.db.execute(
            update(TenantMembership)
            .where(
                TenantMembership.tenant_id == tenant_id,
                TenantMembership.status == "active",
            )
            .values(permission_version=TenantMembership.permission_version + 1)
        )

    def _bump_membership_versions_for_role(self, role_id: str) -> None:
        member_ids = self.db.scalars(
            select(TenantMembershipRole.membership_id).where(
                TenantMembershipRole.role_id == role_id,
            )
        ).all()
        if member_ids:
            self.db.execute(
                update(TenantMembership)
                .where(TenantMembership.id.in_(member_ids))
                .values(
                    permission_version=TenantMembership.permission_version + 1
                )
            )
