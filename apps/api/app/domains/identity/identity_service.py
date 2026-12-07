import re
from datetime import UTC, datetime
from uuid import uuid4

from pypinyin import Style, lazy_pinyin
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domains.identity.identity_schemas import (
    IdentityUserInfo,
    MemberInfo,
    MembershipInfo,
    MeResponse,
    ModuleAccessItem,
    PermissionCatalogItem,
    PermissionInfo,
    RoleResponse,
    SessionItem,
    TenantInfo,
    TenantManagementInfo,
    UserMembershipInfo,
)
from app.domains.identity.models import (
    IdentityUser,
    Organization,
    Permission,
    PlatformUserRole,
    RefreshToken,
    Role,
    RolePermission,
    Tenant,
    TenantMembership,
    TenantMembershipRole,
    TenantModuleAccess,
    TenantSystemRoleOverride,
    TenantSystemRoleOverridePermission,
    UserSession,
)
from app.domains.identity.modules import (
    TENANT_MODULE_CODE_SET,
    permission_allowed_for_modules,
)
from app.domains.identity.role_grants import (
    BRAND_PARTY_PERMISSIONS,
    is_tenant_editable_system_role,
    permission_codes_for_role,
)

_PROMOTION_BLACKLIST = {
    "platform:*",
    "tenant:role:manage",
    "tenant:member:manage",
    "tenant:profile:manage",
    "tenant:navigation:manage",
    "tenant:organization:manage",
    "tenant:user:manage",
    "tenant:session:manage",
    "tenant:permission:read",
    "tenant:invite",
    "brand_party:account:own:manage",
}

_ROLE_CODE_MAX_LENGTH = 64
_ROLE_CODE_PREFIX = "role-"
_ROLE_NAME_TOKEN_PATTERN = re.compile(r"[\u3400-\u9fff]+|[A-Za-z]+|\d+")


def _is_blacklisted(perm_code: str) -> bool:
    if perm_code.startswith("platform:"):
        return True
    return perm_code in _PROMOTION_BLACKLIST


class IdentityService:
    def __init__(self, db_session: Session) -> None:
        self.db = db_session

    # ------------------------------------------------------------------
    # platform administration
    # ------------------------------------------------------------------
    def list_tenants(self) -> list[TenantManagementInfo]:
        tenants = self.db.scalars(
            select(Tenant).where(Tenant.deleted_at.is_(None)).order_by(Tenant.created_at.desc())
        ).all()
        return [self._tenant_to_management_info(tenant) for tenant in tenants]

    def create_tenant(
        self,
        *,
        code: str,
        name: str,
        description: str | None,
        modules_enabled: list[str],
    ) -> TenantManagementInfo:
        existing = self.db.scalar(select(Tenant).where(Tenant.code == code))
        if existing is not None:
            raise ValueError("TENANT_CODE_EXISTS")
        if len(modules_enabled) != len(set(modules_enabled)):
            raise ValueError("INVALID_MODULES: duplicate module code")
        invalid = [code for code in modules_enabled if code not in TENANT_MODULE_CODE_SET]
        if invalid:
            raise ValueError(f"INVALID_MODULES: unsupported module code: {', '.join(invalid)}")
        tenant = Tenant(
            id=str(uuid4()),
            code=code,
            name=name,
            description=description,
            status="active",
        )
        self.db.add(tenant)
        self.db.flush()
        now = datetime.now(UTC)
        for module_code in modules_enabled:
            self.db.add(
                TenantModuleAccess(
                    id=str(uuid4()),
                    tenant_id=tenant.id,
                    module_code=module_code,
                    enabled=True,
                    enabled_at=now,
                )
            )
        self.db.flush()
        # 局部导入避免 identity ↔ workflow 循环依赖；新租户默认 1 级运营审核流程
        from app.domains.workflow.seed import ensure_default_definitions

        ensure_default_definitions(self.db, tenant.id)
        return self._tenant_to_management_info(tenant)

    def update_tenant(
        self,
        tenant_id: str,
        *,
        name: str | None,
        description: str | None,
        status: str | None,
        description_provided: bool = False,
    ) -> TenantManagementInfo:
        tenant = self.db.scalar(
            select(Tenant).where(
                Tenant.id == tenant_id,
                Tenant.deleted_at.is_(None),
            )
        )
        if tenant is None:
            raise ValueError("Tenant not found")
        if name is not None:
            tenant.name = name
        if description_provided or description is not None:
            tenant.description = description
        if status is not None and status != tenant.status:
            tenant.status = status
            self._bump_tenant_permission_versions(tenant_id)
        self.db.flush()
        return self._tenant_to_management_info(tenant)

    def list_identity_users(self) -> list[IdentityUserInfo]:
        users = self.db.scalars(
            select(IdentityUser)
            .where(IdentityUser.deleted_at.is_(None))
            .order_by(IdentityUser.created_at.desc())
        ).all()
        return [self._user_to_info(user) for user in users]

    def create_identity_user(
        self,
        *,
        email: str | None,
        phone: str | None,
        display_name: str | None,
        password_hash: str,
    ) -> IdentityUserInfo:
        existing = self.db.scalar(
            select(IdentityUser).where(
                or_(
                    IdentityUser.email == email if email else False,
                    IdentityUser.phone == phone if phone else False,
                )
            )
        )
        if existing is not None:
            raise ValueError("IDENTITY_USER_EXISTS")
        user = IdentityUser(
            id=str(uuid4()),
            email=email,
            phone=phone,
            display_name=display_name,
            password_hash=password_hash,
            status="active",
        )
        self.db.add(user)
        self.db.flush()
        return self._user_to_info(user)

    def update_identity_user(
        self,
        user_id: str,
        *,
        display_name: str | None,
        status: str | None,
        display_name_provided: bool = False,
        email: str | None = None,
        phone: str | None = None,
        email_provided: bool = False,
        phone_provided: bool = False,
    ) -> IdentityUserInfo:
        user = self.db.scalar(
            select(IdentityUser).where(
                IdentityUser.id == user_id,
                IdentityUser.deleted_at.is_(None),
            )
        )
        if user is None:
            raise ValueError("User not found")
        next_email = email if email_provided else user.email
        next_phone = phone if phone_provided else user.phone
        if not next_email and not next_phone:
            raise ValueError("LOGIN_IDENTIFIER_REQUIRED")
        if next_email != user.email or next_phone != user.phone:
            existing = self.db.scalar(
                select(IdentityUser.id).where(
                    IdentityUser.id != user_id,
                    or_(
                        IdentityUser.email == next_email if next_email else False,
                        IdentityUser.phone == next_phone if next_phone else False,
                    ),
                ).limit(1)
            )
            if existing is not None:
                raise ValueError("IDENTITY_USER_EXISTS")
            user.email = next_email
            user.phone = next_phone
        if display_name_provided or display_name is not None:
            user.display_name = display_name
        if status is not None and status != user.status:
            if status != "active" and self._is_last_platform_admin(user.id):
                raise ValueError("LAST_PLATFORM_ADMIN_REQUIRED")
            if status != "active" and self._is_last_tenant_admin(user.id):
                raise ValueError("LAST_TENANT_ADMIN_REQUIRED")
            user.status = status
            user.platform_permission_version += 1
            self.db.execute(
                update(TenantMembership)
                .where(
                    TenantMembership.identity_user_id == user.id,
                    TenantMembership.deleted_at.is_(None),
                )
                .values(permission_version=TenantMembership.permission_version + 1)
            )
        self.db.flush()
        return self._user_to_info(user)

    def set_platform_user_roles(self, user_id: str, role_ids: list[str]) -> IdentityUserInfo:
        user = self.db.scalar(
            select(IdentityUser).where(
                IdentityUser.id == user_id,
                IdentityUser.deleted_at.is_(None),
            )
        )
        if user is None:
            raise ValueError("User not found")
        if len(role_ids) != len(set(role_ids)):
            raise ValueError("INVALID_ROLE_IDS: duplicate role id")
        roles = self.db.scalars(
            select(Role).where(
                Role.id.in_(role_ids),
                Role.scope == "platform",
                Role.tenant_id.is_(None),
                Role.deleted_at.is_(None),
            )
        ).all()
        if len(roles) != len(role_ids):
            raise ValueError("Role not found")
        current_role_codes = set(
            self.db.scalars(
                select(Role.code)
                .select_from(PlatformUserRole)
                .join(Role, Role.id == PlatformUserRole.role_id)
                .where(
                    PlatformUserRole.identity_user_id == user.id,
                    PlatformUserRole.deleted_at.is_(None),
                    Role.deleted_at.is_(None),
                )
            ).all()
        )
        next_role_codes = {role.code for role in roles}
        if (
            "platform-admin" in current_role_codes
            and "platform-admin" not in next_role_codes
            and self._is_last_platform_admin(user.id)
        ):
            raise ValueError("LAST_PLATFORM_ADMIN_REQUIRED")
        self.db.execute(
            delete(PlatformUserRole).where(PlatformUserRole.identity_user_id == user.id)
        )
        for role in roles:
            self.db.add(
                PlatformUserRole(
                    id=str(uuid4()),
                    identity_user_id=user.id,
                    role_id=role.id,
                )
            )
        user.platform_permission_version += 1
        self.db.flush()
        return self._user_to_info(user)

    def list_platform_roles(self) -> list[RoleResponse]:
        roles = self.db.scalars(
            select(Role).where(
                Role.scope == "platform",
                Role.tenant_id.is_(None),
                Role.deleted_at.is_(None),
            )
        ).all()
        return [self._role_to_response(role) for role in roles]

    def create_membership(
        self,
        tenant_id: str,
        identity_user_id: str,
        role_ids: list[str],
        *,
        headquarters: bool = False,
        organization_id: str | None = None,
        organization_specified: bool = False,
    ) -> MemberInfo:
        tenant = self.db.scalar(
            select(Tenant).where(
                Tenant.id == tenant_id,
                Tenant.deleted_at.is_(None),
            )
        )
        if tenant is None:
            raise ValueError("Tenant not found")
        user = self.db.scalar(
            select(IdentityUser).where(
                IdentityUser.id == identity_user_id,
                IdentityUser.deleted_at.is_(None),
            )
        )
        if user is None:
            raise ValueError("User not found")
        existing = self.db.scalar(
            select(TenantMembership).where(
                TenantMembership.tenant_id == tenant_id,
                TenantMembership.identity_user_id == identity_user_id,
                TenantMembership.deleted_at.is_(None),
            )
        )
        if existing is not None:
            raise ValueError("MEMBERSHIP_EXISTS")
        archived = self.db.scalar(
            select(TenantMembership).where(
                TenantMembership.tenant_id == tenant_id,
                TenantMembership.identity_user_id == identity_user_id,
                TenantMembership.deleted_at.is_not(None),
            )
        )
        if archived is not None:
            archived.deleted_at = None
            archived.status = "active"
            archived.headquarters = False
            archived.organization_id = None
            self.db.flush()
            return self.set_member_roles(
                tenant_id,
                identity_user_id,
                role_ids,
                allow_remove_last_admin=True,
                headquarters=headquarters,
                organization_id=organization_id,
                organization_specified=organization_specified,
            )
        membership = TenantMembership(
            id=str(uuid4()),
            tenant_id=tenant_id,
            identity_user_id=identity_user_id,
            status="active",
        )
        self.db.add(membership)
        self.db.flush()
        return self.set_member_roles(
            tenant_id,
            identity_user_id,
            role_ids,
            allow_remove_last_admin=True,
            headquarters=headquarters,
            organization_id=organization_id,
            organization_specified=organization_specified,
        )

    def create_tenant_user(
        self,
        tenant_id: str,
        *,
        email: str | None,
        phone: str | None,
        display_name: str | None,
        password_hash: str,
        role_ids: list[str],
        headquarters: bool = False,
        organization_id: str | None = None,
        organization_specified: bool = False,
    ) -> MemberInfo:
        user = self.create_identity_user(
            email=email,
            phone=phone,
            display_name=display_name,
            password_hash=password_hash,
        )
        return self.create_membership(
            tenant_id,
            user.id,
            role_ids,
            headquarters=headquarters,
            organization_id=organization_id,
            organization_specified=organization_specified,
        )

    def invite_existing_user(
        self,
        tenant_id: str,
        account: str,
        role_ids: list[str],
        *,
        headquarters: bool = False,
        organization_id: str | None = None,
        organization_specified: bool = False,
    ) -> MemberInfo:
        user = self.db.scalar(
            select(IdentityUser).where(
                or_(IdentityUser.email == account, IdentityUser.phone == account),
                IdentityUser.deleted_at.is_(None),
            )
        )
        if user is None:
            raise ValueError("User not found")
        if user.status != "active":
            raise ValueError("IDENTITY_USER_INACTIVE")
        return self.create_membership(
            tenant_id,
            user.id,
            role_ids,
            headquarters=headquarters,
            organization_id=organization_id,
            organization_specified=organization_specified,
        )

    def reset_tenant_member_password(
        self, tenant_id: str, member_id: str, password_hash: str
    ) -> None:
        membership = self.db.scalar(
            select(TenantMembership).where(
                TenantMembership.tenant_id == tenant_id,
                TenantMembership.identity_user_id == member_id,
                TenantMembership.deleted_at.is_(None),
            )
        )
        user = self.db.get(IdentityUser, member_id)
        if membership is None or user is None or user.deleted_at is not None:
            raise ValueError("Member not found")

        other_tenant = self.db.scalar(
            select(TenantMembership.id).where(
                TenantMembership.identity_user_id == member_id,
                TenantMembership.tenant_id != tenant_id,
                TenantMembership.deleted_at.is_(None),
            ).limit(1)
        )
        platform_role = self.db.scalar(
            select(PlatformUserRole.id).where(
                PlatformUserRole.identity_user_id == member_id,
                PlatformUserRole.deleted_at.is_(None),
            ).limit(1)
        )
        if other_tenant is not None or platform_role is not None:
            raise ValueError("GLOBAL_IDENTITY_PASSWORD_RESET_DENIED")

        self._replace_password_and_revoke_sessions(user, password_hash)

    def delete_tenant_member(
        self,
        tenant_id: str,
        member_id: str,
        *,
        actor_id: str,
        allow_remove_last_admin: bool = False,
        allow_delete_self: bool = False,
    ) -> None:
        if not allow_delete_self and actor_id == member_id:
            raise ValueError("CANNOT_DELETE_SELF")
        tenant = self.db.scalar(
            select(Tenant).where(
                Tenant.id == tenant_id,
                Tenant.deleted_at.is_(None),
            )
        )
        membership = self.db.scalar(
            select(TenantMembership).where(
                TenantMembership.tenant_id == tenant_id,
                TenantMembership.identity_user_id == member_id,
                TenantMembership.deleted_at.is_(None),
            )
        )
        user = self.db.get(IdentityUser, member_id)
        if tenant is None or membership is None or user is None or user.deleted_at is not None:
            raise ValueError("Member not found")
        if (
            not allow_remove_last_admin
            and self._membership_is_last_tenant_admin(tenant_id, membership.id)
        ):
            raise ValueError("LAST_TENANT_ADMIN_REQUIRED")

        self._revoke_tenant_sessions(member_id, tenant_id, membership.id)
        self.db.execute(
            delete(TenantMembershipRole).where(
                TenantMembershipRole.membership_id == membership.id
            )
        )
        membership.status = "disabled"
        membership.headquarters = False
        membership.organization_id = None
        membership.permission_version += 1
        membership.deleted_at = datetime.now(UTC)
        self.db.flush()

    def _membership_is_last_tenant_admin(self, tenant_id: str, membership_id: str) -> bool:
        has_admin = self.db.scalar(
            select(TenantMembershipRole.id)
            .join(Role, Role.id == TenantMembershipRole.role_id)
            .where(
                TenantMembershipRole.membership_id == membership_id,
                TenantMembershipRole.deleted_at.is_(None),
                Role.code == "tenant-admin",
                Role.scope == "tenant",
                Role.tenant_id.is_(None),
                Role.is_system.is_(True),
                Role.deleted_at.is_(None),
            )
            .limit(1)
        )
        if has_admin is None:
            return False
        other_admins = self.db.scalar(
            select(func.count(TenantMembershipRole.id))
            .join(Role, Role.id == TenantMembershipRole.role_id)
            .where(
                Role.code == "tenant-admin",
                Role.scope == "tenant",
                Role.tenant_id.is_(None),
                Role.is_system.is_(True),
                Role.deleted_at.is_(None),
                TenantMembershipRole.deleted_at.is_(None),
                TenantMembershipRole.membership_id != membership_id,
                TenantMembershipRole.membership_id.in_(
                    select(TenantMembership.id).where(
                        TenantMembership.tenant_id == tenant_id,
                        TenantMembership.status == "active",
                        TenantMembership.deleted_at.is_(None),
                    )
                ),
            )
        )
        return other_admins == 0

    def _revoke_tenant_sessions(self, member_id: str, tenant_id: str, membership_id: str) -> None:
        now = datetime.now(UTC)
        session_ids = list(
            self.db.scalars(
                select(UserSession.id).where(
                    UserSession.identity_user_id == member_id,
                    UserSession.revoked_at.is_(None),
                    or_(
                        UserSession.tenant_id == tenant_id,
                        UserSession.membership_id == membership_id,
                    ),
                )
            ).all()
        )
        if not session_ids:
            return
        self.db.execute(
            update(UserSession)
            .where(UserSession.id.in_(session_ids))
            .values(revoked_at=now, revoked_reason="membership_deleted")
        )
        self.db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.session_id.in_(session_ids),
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )

    def update_tenant_member(
        self, tenant_id: str, member_id: str, *,
        email: str | None, phone: str | None, display_name: str | None,
        role_ids: list[str],
        headquarters: bool = False,
        organization_id: str | None = None,
        organization_specified: bool = False,
    ) -> MemberInfo:
        membership = self.db.scalar(
            select(TenantMembership).where(
                TenantMembership.tenant_id == tenant_id,
                TenantMembership.identity_user_id == member_id,
                TenantMembership.deleted_at.is_(None),
            )
        )
        user = self.db.get(IdentityUser, member_id)
        if membership is None or user is None or user.deleted_at is not None:
            raise ValueError("Member not found")

        profile_changed = (
            email != user.email or phone != user.phone or display_name != user.display_name
        )
        if profile_changed:
            other_tenant = self.db.scalar(
                select(TenantMembership.id).where(
                    TenantMembership.identity_user_id == member_id,
                    TenantMembership.tenant_id != tenant_id,
                    TenantMembership.deleted_at.is_(None),
                ).limit(1)
            )
            platform_role = self.db.scalar(
                select(PlatformUserRole.id).where(
                    PlatformUserRole.identity_user_id == member_id,
                    PlatformUserRole.deleted_at.is_(None),
                ).limit(1)
            )
            if other_tenant is not None or platform_role is not None:
                raise ValueError("GLOBAL_IDENTITY_PROFILE_EDIT_DENIED")
            existing = self.db.scalar(
                select(IdentityUser.id).where(
                    IdentityUser.id != member_id,
                    or_(
                        IdentityUser.email == email if email else False,
                        IdentityUser.phone == phone if phone else False,
                    ),
                ).limit(1)
            )
            if existing is not None:
                raise ValueError("IDENTITY_USER_EXISTS")
            user.email = email
            user.phone = phone
            user.display_name = display_name

        current_role_ids = self.db.scalars(
            select(TenantMembershipRole.role_id).where(
                TenantMembershipRole.membership_id == membership.id,
                TenantMembershipRole.deleted_at.is_(None),
            )
        ).all()
        if len(role_ids) == len(current_role_ids) and set(role_ids) == set(current_role_ids):
            roles = self.db.scalars(
                select(Role).where(Role.id.in_(current_role_ids), Role.deleted_at.is_(None))
            ).all() if current_role_ids else []
            self._apply_member_organization(
                membership,
                roles,
                headquarters=headquarters,
                organization_id=organization_id,
                specified=organization_specified,
            )
            self.db.flush()
            return self._member_info(membership, user, roles)
        return self.set_member_roles(
            tenant_id,
            member_id,
            role_ids,
            headquarters=headquarters,
            organization_id=organization_id,
            organization_specified=organization_specified,
        )

    def reset_identity_user_password(self, user_id: str, password_hash: str) -> None:
        user = self.db.get(IdentityUser, user_id)
        if user is None or user.deleted_at is not None:
            raise ValueError("User not found")
        self._replace_password_and_revoke_sessions(user, password_hash)

    def _replace_password_and_revoke_sessions(
        self, user: IdentityUser, password_hash: str
    ) -> None:
        now = datetime.now(UTC)
        user.password_hash = password_hash
        session_ids = select(UserSession.id).where(UserSession.identity_user_id == user.id)
        self.db.execute(
            update(UserSession)
            .where(UserSession.identity_user_id == user.id, UserSession.revoked_at.is_(None))
            .values(revoked_at=now, revoked_reason="password_reset")
        )
        self.db.execute(
            update(RefreshToken)
            .where(RefreshToken.session_id.in_(session_ids), RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        self.db.flush()

    def list_assignable_permissions(
        self, tenant_id: str | None = None
    ) -> list[PermissionInfo]:
        enabled_modules: set[str] | None = None
        if tenant_id is not None:
            enabled_modules = set(
                self.db.scalars(
                    select(TenantModuleAccess.module_code).where(
                        TenantModuleAccess.tenant_id == tenant_id,
                        TenantModuleAccess.enabled.is_(True),
                    )
                ).all()
            )
        permissions = self.db.scalars(
            select(Permission)
            .where(
                Permission.scope == "tenant",
                Permission.deleted_at.is_(None),
            )
            .order_by(Permission.category_order, Permission.code)
        ).all()
        return [
            PermissionInfo(
                code=permission.code,
                scope=permission.scope,
                category=permission.category,
                category_name=permission.category_name,
                category_order=permission.category_order,
                description=permission.description,
            )
            for permission in permissions
            if not _is_blacklisted(permission.code)
            and (
                enabled_modules is None
                or permission_allowed_for_modules(
                    permission.code, permission.category, enabled_modules
                )
            )
        ]

    def list_permission_catalog(self) -> list[PermissionCatalogItem]:
        permissions = self.db.scalars(
            select(Permission).order_by(
                Permission.scope,
                Permission.category_order,
                Permission.code,
            )
        ).all()
        role_bindings = self.db.execute(
            select(
                RolePermission.permission_id,
                Role.id,
                Role.code,
                Role.is_system,
            )
            .join(Role, Role.id == RolePermission.role_id)
            .where(
                RolePermission.deleted_at.is_(None),
                Role.deleted_at.is_(None),
            )
        ).all()
        bindings_by_permission: dict[str, list[tuple[str, str, bool]]] = {}
        for permission_id, role_id, role_code, is_system in role_bindings:
            bindings_by_permission.setdefault(permission_id, []).append(
                (role_id, role_code, is_system)
            )

        result: list[PermissionCatalogItem] = []
        for permission in permissions:
            bindings = bindings_by_permission.get(permission.id, [])
            system_roles = sorted({role_code for _, role_code, is_system in bindings if is_system})
            custom_role_count = len(
                {role_id for role_id, _, is_system in bindings if not is_system}
            )
            is_active = permission.deleted_at is None
            result.append(
                PermissionCatalogItem(
                    code=permission.code,
                    scope=permission.scope,
                    category=permission.category,
                    category_name=permission.category_name,
                    category_order=permission.category_order,
                    description=permission.description,
                    status="active" if is_active else "inactive",
                    assignable=(
                        is_active
                        and permission.scope == "tenant"
                        and not _is_blacklisted(permission.code)
                    ),
                    system_roles=system_roles,
                    custom_role_count=custom_role_count,
                )
            )
        return result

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
        organization_name = None
        modules: list[str] = []

        if tenant_id:
            t = self.db.get(Tenant, tenant_id)
            if t:
                tenant = TenantInfo(id=t.id, name=t.name, code=t.code)
            if membership_id:
                m = self.db.get(TenantMembership, membership_id)
                if m and m.tenant_id == tenant_id and m.deleted_at is None:
                    membership = MembershipInfo(id=m.id, joined_at=m.joined_at)
                    organization_name = self._organization_name(m, roles)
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
            email=user.email,
            phone=user.phone,
            display_name=user.display_name,
            subject_scope="platform" if tenant_id is None else "tenant",
            tenant=tenant,
            membership=membership,
            organization_name=organization_name,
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
    def list_my_sessions(self, identity_user_id: str, current_session_id: str) -> list[SessionItem]:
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

    def revoke_session(self, session_id: str, identity_user_id: str) -> None:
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

    def list_member_sessions(self, tenant_id: str, member_id: str) -> list[SessionItem]:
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

    def revoke_member_session(self, session_id: str, tenant_id: str) -> None:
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
        if module_code not in TENANT_MODULE_CODE_SET:
            raise ValueError(f"INVALID_MODULES: unsupported module code: {module_code}")
        tenant = self.db.scalar(
            select(Tenant).where(
                Tenant.id == tenant_id,
                Tenant.deleted_at.is_(None),
            )
        )
        if tenant is None:
            raise ValueError("Tenant not found")
        access = self.db.scalar(
            select(TenantModuleAccess).where(
                TenantModuleAccess.tenant_id == tenant_id,
                TenantModuleAccess.module_code == module_code,
            )
        )
        changed = access is None or access.enabled != enabled
        if access is None:
            access = TenantModuleAccess(
                id=str(uuid4()),
                tenant_id=tenant_id,
                module_code=module_code,
                enabled=enabled,
            )
            self.db.add(access)
        elif changed:
            access.enabled = enabled

        if not changed:
            return ModuleAccessItem(
                module_code=access.module_code,
                enabled=access.enabled,
                enabled_at=access.enabled_at,
                disabled_at=access.disabled_at,
            )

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
                | (Role.tenant_id.is_(None) & (Role.scope == "tenant")),
                Role.deleted_at.is_(None),
            )
        ).all()
        return [self._role_to_response(r, tenant_id) for r in roles]

    def create_tenant_role(
        self,
        tenant_id: str,
        name: str,
        description: str | None,
        permissions: list[str],
    ) -> RoleResponse:
        resolved_permissions = self._resolve_assignable_permissions(permissions)
        role: Role | None = None
        for _ in range(10_000):
            code = self._generate_tenant_role_code(tenant_id, name)
            candidate = Role(
                id=str(uuid4()),
                tenant_id=tenant_id,
                code=code,
                scope="tenant",
                name=name,
                description=description,
                is_system=False,
            )
            try:
                # The availability check above is advisory; a concurrent request can
                # claim the same code before this INSERT. Keep the failed INSERT in
                # a savepoint so the outer request transaction remains usable.
                with self.db.begin_nested():
                    self.db.add(candidate)
                    self.db.flush()
            except IntegrityError as exc:
                if not self._is_role_code_conflict(exc):
                    raise
                continue
            role = candidate
            break

        if role is None:
            raise RuntimeError("Unable to generate a unique role code")

        for perm in resolved_permissions:
            self.db.add(RolePermission(id=str(uuid4()), role_id=role.id, permission_id=perm.id))
        self.db.flush()
        return self._role_to_response(role)

    def update_tenant_role(
        self,
        tenant_id: str,
        role_id: str,
        name: str | None,
        description: str | None,
        permissions: list[str] | None,
        description_provided: bool = False,
    ) -> RoleResponse:
        role = self.db.scalar(
            select(Role).where(
                Role.id == role_id,
                Role.deleted_at.is_(None),
            )
        )
        if role is None or (role.tenant_id != tenant_id and not role.is_system):
            raise ValueError("Role not found")
        if role.is_system:
            if not is_tenant_editable_system_role(role):
                raise ValueError("SYSTEM_ROLE_IMMUTABLE")
            self._update_system_role_grant(
                tenant_id,
                role,
                name,
                description,
                permissions,
                description_provided,
            )
            return self._role_to_response(role, tenant_id)
        if role.tenant_id != tenant_id:
            raise ValueError("Role not found")

        if name is not None:
            role.name = name
        if description_provided or description is not None:
            role.description = description

        if permissions is not None:
            resolved_permissions = self._resolve_assignable_permissions(permissions)

            # Remove old bindings (hard-delete for join table to respect UNIQUE)
            self.db.execute(delete(RolePermission).where(RolePermission.role_id == role_id))
            # Add new bindings
            for perm in resolved_permissions:
                self.db.add(RolePermission(id=str(uuid4()), role_id=role.id, permission_id=perm.id))

            # Bump all memberships bound to this role
            self._bump_membership_versions_for_role(role_id)

        self.db.flush()
        return self._role_to_response(role, tenant_id)

    def _update_system_role_grant(
        self,
        tenant_id: str,
        role: Role,
        name: str | None,
        description: str | None,
        permissions: list[str] | None,
        description_provided: bool,
    ) -> None:
        if name is not None and name != role.name:
            raise ValueError("SYSTEM_ROLE_IMMUTABLE")
        if (description_provided or description is not None) and description != role.description:
            raise ValueError("SYSTEM_ROLE_IMMUTABLE")
        if permissions is None:
            return

        resolved_permissions = self._resolve_system_role_permissions(role, permissions)
        override = self.db.scalar(
            select(TenantSystemRoleOverride).where(
                TenantSystemRoleOverride.tenant_id == tenant_id,
                TenantSystemRoleOverride.role_id == role.id,
                TenantSystemRoleOverride.deleted_at.is_(None),
            )
        )
        if override is None:
            override = TenantSystemRoleOverride(
                id=str(uuid4()),
                tenant_id=tenant_id,
                role_id=role.id,
            )
            self.db.add(override)
            self.db.flush()
        else:
            self.db.execute(
                delete(TenantSystemRoleOverridePermission).where(
                    TenantSystemRoleOverridePermission.override_id == override.id
                )
            )
            override.version += 1

        for perm in resolved_permissions:
            self.db.add(
                TenantSystemRoleOverridePermission(
                    id=str(uuid4()),
                    override_id=override.id,
                    permission_id=perm.id,
                )
            )
        self._bump_tenant_membership_versions_for_role(tenant_id, role.id)
        self.db.flush()

    def _resolve_system_role_permissions(
        self,
        role: Role,
        permissions: list[str],
    ) -> list[Permission]:
        if role.code == "brand-party" and set(permissions) != BRAND_PARTY_PERMISSIONS:
            if len(permissions) != len(set(permissions)):
                raise ValueError("INVALID_PERMISSIONS: duplicate permission code")
            raise ValueError("SYSTEM_ROLE_PERMISSION_LOCKED")
        return self._resolve_assignable_permissions(permissions)

    def delete_tenant_role(self, tenant_id: str, role_id: str) -> None:
        role = self.db.scalar(
            select(Role).where(
                Role.id == role_id,
                Role.deleted_at.is_(None),
            )
        )
        if role is None or (role.tenant_id != tenant_id and not role.is_system):
            raise ValueError("Role not found")
        if role.is_system:
            raise ValueError("SYSTEM_ROLE_IMMUTABLE")
        if role.tenant_id != tenant_id:
            raise ValueError("Role not found")

        # Bump before deleting
        self._bump_membership_versions_for_role(role_id)

        # Unbind all membership-role links (hard-delete for join table)
        self.db.execute(delete(TenantMembershipRole).where(TenantMembershipRole.role_id == role_id))
        # Soft-delete role
        role.deleted_at = datetime.now(UTC)
        self.db.flush()

    # ------------------------------------------------------------------
    # memberships
    # ------------------------------------------------------------------
    def _apply_member_organization(
        self,
        membership: TenantMembership,
        roles: list[Role],
        *,
        headquarters: bool,
        organization_id: str | None,
        specified: bool,
    ) -> None:
        has_project_ops = any(
            role.code == "project-ops" and role.is_system and role.tenant_id is None
            for role in roles
        )
        if not has_project_ops:
            membership.headquarters = False
            membership.organization_id = None
            return
        if not specified:
            if membership.headquarters or membership.organization_id:
                return
            raise ValueError("项目运营必须选择所属公司")
        if headquarters and organization_id:
            raise ValueError("所属公司只能选择一个")
        if headquarters:
            membership.headquarters = True
            membership.organization_id = None
            return
        if not organization_id:
            raise ValueError("项目运营必须选择所属公司")
        org = self.db.get(Organization, organization_id)
        if org is None or org.deleted_at is not None or org.tenant_id != membership.tenant_id:
            raise ValueError("所属公司不存在")
        membership.headquarters = False
        membership.organization_id = org.id

    def _organization_name(self, membership: TenantMembership, role_codes: list[str]) -> str | None:
        """所属公司：总公司和企业管理员用租户名称，下级组织用组织名称，供应商账号用供应商名称。"""
        if membership.headquarters or (
            membership.organization_id is None and "tenant-admin" in role_codes
        ):
            tenant = self.db.get(Tenant, membership.tenant_id)
            return tenant.name if tenant is not None and tenant.deleted_at is None else None
        if membership.organization_id:
            org = self.db.get(Organization, membership.organization_id)
            if (
                org is not None
                and org.deleted_at is None
                and org.tenant_id == membership.tenant_id
            ):
                return org.name
        return self._supplier_company_name(membership)

    def _supplier_company_name(self, membership: TenantMembership) -> str | None:
        from app.domains.brand_party.models import BrandParty, BrandPartyAccount

        return self.db.scalar(
            select(BrandParty.name)
            .join(BrandPartyAccount, BrandPartyAccount.brand_party_id == BrandParty.id)
            .where(
                BrandPartyAccount.identity_user_id == membership.identity_user_id,
                BrandPartyAccount.tenant_id == membership.tenant_id,
                BrandPartyAccount.deleted_at.is_(None),
                BrandParty.deleted_at.is_(None),
            )
        )

    def _member_info(
        self,
        membership: TenantMembership,
        user: IdentityUser | None,
        roles: list[Role],
    ) -> MemberInfo:
        return MemberInfo(
            membership_id=membership.id,
            identity_user_id=membership.identity_user_id,
            phone=user.phone if user else None,
            display_name=user.display_name if user else None,
            email=user.email if user else None,
            status=membership.status,
            identity_status=user.status if user else "disabled",
            roles=[role.code for role in roles],
            headquarters=membership.headquarters,
            organization_id=membership.organization_id,
            organization_name=self._organization_name(membership, [role.code for role in roles]),
            joined_at=membership.joined_at,
            last_login_at=user.last_login_at if user else None,
            mfa_enabled=user.mfa_enabled if user else False,
        )

    def list_tenant_members(self, tenant_id: str) -> list[MemberInfo]:
        memberships = self.db.scalars(
            select(TenantMembership).where(
                TenantMembership.tenant_id == tenant_id,
                TenantMembership.deleted_at.is_(None),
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
                    TenantMembershipRole.deleted_at.is_(None),
                )
            ).all()
            resolved_roles = (
                self.db.scalars(
                    select(Role).where(
                        Role.id.in_(role_ids),
                        Role.deleted_at.is_(None),
                    )
                ).all()
                if role_ids
                else []
            )
            result.append(self._member_info(m, user, resolved_roles))
        return result

    def set_member_roles(
        self,
        tenant_id: str,
        member_id: str,
        role_ids: list[str],
        *,
        allow_remove_last_admin: bool = False,
        headquarters: bool = False,
        organization_id: str | None = None,
        organization_specified: bool = False,
    ) -> MemberInfo:
        membership = self.db.scalar(
            select(TenantMembership).where(
                TenantMembership.identity_user_id == member_id,
                TenantMembership.tenant_id == tenant_id,
                TenantMembership.deleted_at.is_(None),
            )
        )
        if membership is None:
            raise ValueError("Member not found")

        # Validate roles belong to this tenant or are platform templates
        if len(role_ids) != len(set(role_ids)):
            raise ValueError("INVALID_ROLE_IDS: duplicate role id")
        roles = self.db.scalars(
            select(Role).where(
                Role.id.in_(role_ids),
                Role.deleted_at.is_(None),
            )
        ).all()
        if len(roles) != len(role_ids):
            raise ValueError("Role not found")
        for role in roles:
            if role.scope != "tenant":
                raise ValueError("CROSS_TENANT_ROLE")
            if role.tenant_id is not None and role.tenant_id != tenant_id:
                raise ValueError("CROSS_TENANT_ROLE")

        # Check last tenant-admin constraint
        current_tenant_admin_roles = self.db.scalars(
            select(TenantMembershipRole)
            .join(Role, Role.id == TenantMembershipRole.role_id)
            .where(
                TenantMembershipRole.membership_id == membership.id,
                TenantMembershipRole.deleted_at.is_(None),
                Role.code == "tenant-admin",
                Role.scope == "tenant",
                Role.tenant_id.is_(None),
                Role.is_system.is_(True),
                Role.deleted_at.is_(None),
            )
        ).all()
        new_has_tenant_admin = any(
            r.code == "tenant-admin" and r.scope == "tenant" and r.tenant_id is None and r.is_system
            for r in roles
        )
        if current_tenant_admin_roles and not new_has_tenant_admin and not allow_remove_last_admin:
            # Check this is the last tenant-admin
            other_admins = self.db.scalar(
                select(func.count(TenantMembershipRole.id))
                .join(Role, Role.id == TenantMembershipRole.role_id)
                .where(
                    Role.code == "tenant-admin",
                    Role.scope == "tenant",
                    Role.tenant_id.is_(None),
                    Role.is_system.is_(True),
                    Role.deleted_at.is_(None),
                    TenantMembershipRole.deleted_at.is_(None),
                    TenantMembershipRole.membership_id != membership.id,
                )
                .where(
                    TenantMembershipRole.membership_id.in_(
                        select(TenantMembership.id).where(
                            TenantMembership.tenant_id == tenant_id,
                            TenantMembership.status == "active",
                            TenantMembership.deleted_at.is_(None),
                        )
                    )
                )
            )
            if other_admins == 0:
                raise ValueError("LAST_TENANT_ADMIN_REQUIRED")

        # Remove old bindings (hard-delete for join table to respect UNIQUE)
        self.db.execute(
            delete(TenantMembershipRole).where(TenantMembershipRole.membership_id == membership.id)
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

        self._apply_member_organization(
            membership,
            roles,
            headquarters=headquarters,
            organization_id=organization_id,
            specified=organization_specified,
        )
        membership.permission_version += 1
        self.db.flush()

        user = self.db.get(IdentityUser, membership.identity_user_id)
        return self._member_info(membership, user, roles)

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _generate_tenant_role_code(self, tenant_id: str, name: str) -> str:
        abbreviation_parts: list[str] = []
        for token in _ROLE_NAME_TOKEN_PATTERN.findall(name):
            if token.isascii() and token.isalpha():
                abbreviation_parts.append(token[0].lower())
            elif token.isdigit():
                abbreviation_parts.append(token)
            else:
                abbreviation_parts.extend(
                    initial[0].lower()
                    for initial in lazy_pinyin(
                        token,
                        style=Style.FIRST_LETTER,
                        strict=False,
                        errors="ignore",
                    )
                    if initial
                )

        abbreviation = "".join(abbreviation_parts) or "custom"
        base_code = f"{_ROLE_CODE_PREFIX}{abbreviation}"
        for sequence in range(1, 10_000):
            suffix = "" if sequence == 1 else f"-{sequence}"
            candidate = f"{base_code[: _ROLE_CODE_MAX_LENGTH - len(suffix)]}{suffix}"
            existing = self.db.scalar(
                select(Role.id).where(
                    Role.code == candidate,
                    (Role.tenant_id == tenant_id) | Role.tenant_id.is_(None),
                    Role.deleted_at.is_(None),
                )
            )
            if existing is None:
                return candidate
        raise RuntimeError("Unable to generate a unique role code")

    @staticmethod
    def _is_role_code_conflict(exc: IntegrityError) -> bool:
        constraint_name = getattr(getattr(exc, "orig", None), "diag", None)
        constraint_name = getattr(constraint_name, "constraint_name", None)
        if constraint_name in {"uq_roles_platform_code", "uq_roles_tenant_code"}:
            return True
        message = str(exc).lower()
        return "uq_roles_platform_code" in message or "uq_roles_tenant_code" in message

    def _resolve_assignable_permissions(
        self,
        permission_codes: list[str],
    ) -> list[Permission]:
        if len(permission_codes) != len(set(permission_codes)):
            raise ValueError("INVALID_PERMISSIONS: duplicate permission code")
        for code in permission_codes:
            if _is_blacklisted(code):
                raise ValueError(f"PERMISSION_PROMOTION_DENIED: {code}")

        permissions = self.db.scalars(
            select(Permission).where(
                Permission.code.in_(permission_codes),
                Permission.scope == "tenant",
                Permission.deleted_at.is_(None),
            )
        ).all()
        permission_by_code = {permission.code: permission for permission in permissions}
        unknown_codes = [code for code in permission_codes if code not in permission_by_code]
        if unknown_codes:
            raise ValueError(f"Unknown permission: {unknown_codes[0]}")
        return [permission_by_code[code] for code in permission_codes]

    def _tenant_to_management_info(self, tenant: Tenant) -> TenantManagementInfo:
        modules = self.db.scalars(
            select(TenantModuleAccess.module_code).where(
                TenantModuleAccess.tenant_id == tenant.id,
                TenantModuleAccess.enabled.is_(True),
                TenantModuleAccess.deleted_at.is_(None),
            )
        ).all()
        return TenantManagementInfo(
            id=tenant.id,
            code=tenant.code,
            name=tenant.name,
            status=tenant.status,
            description=tenant.description,
            modules_enabled=list(modules),
        )

    def _is_last_platform_admin(self, user_id: str) -> bool:
        has_platform_admin = self.db.scalar(
            select(PlatformUserRole.id)
            .join(Role, Role.id == PlatformUserRole.role_id)
            .where(
                PlatformUserRole.identity_user_id == user_id,
                PlatformUserRole.deleted_at.is_(None),
                Role.code == "platform-admin",
                Role.deleted_at.is_(None),
            )
        )
        if has_platform_admin is None:
            return False
        other_admin_count = self.db.scalar(
            select(func.count(func.distinct(PlatformUserRole.identity_user_id)))
            .select_from(PlatformUserRole)
            .join(Role, Role.id == PlatformUserRole.role_id)
            .join(
                IdentityUser,
                IdentityUser.id == PlatformUserRole.identity_user_id,
            )
            .where(
                PlatformUserRole.identity_user_id != user_id,
                PlatformUserRole.deleted_at.is_(None),
                Role.code == "platform-admin",
                Role.deleted_at.is_(None),
                IdentityUser.status == "active",
                IdentityUser.deleted_at.is_(None),
            )
        )
        return (other_admin_count or 0) == 0

    def _is_last_tenant_admin(self, user_id: str) -> bool:
        admin_tenant_ids = self.db.scalars(
            select(TenantMembership.tenant_id)
            .join(TenantMembershipRole, TenantMembershipRole.membership_id == TenantMembership.id)
            .join(Role, Role.id == TenantMembershipRole.role_id)
            .where(
                TenantMembership.identity_user_id == user_id,
                TenantMembership.status == "active",
                TenantMembership.deleted_at.is_(None),
                TenantMembershipRole.deleted_at.is_(None),
                Role.code == "tenant-admin",
                Role.scope == "tenant",
                Role.tenant_id.is_(None),
                Role.is_system.is_(True),
                Role.deleted_at.is_(None),
            )
        ).all()
        for tenant_id in set(admin_tenant_ids):
            other_admin_count = self.db.scalar(
                select(func.count(func.distinct(TenantMembership.identity_user_id)))
                .select_from(TenantMembership)
                .join(IdentityUser, IdentityUser.id == TenantMembership.identity_user_id)
                .join(
                    TenantMembershipRole,
                    TenantMembershipRole.membership_id == TenantMembership.id,
                )
                .join(Role, Role.id == TenantMembershipRole.role_id)
                .where(
                    TenantMembership.tenant_id == tenant_id,
                    TenantMembership.identity_user_id != user_id,
                    TenantMembership.status == "active",
                    TenantMembership.deleted_at.is_(None),
                    IdentityUser.status == "active",
                    IdentityUser.deleted_at.is_(None),
                    TenantMembershipRole.deleted_at.is_(None),
                    Role.code == "tenant-admin",
                    Role.scope == "tenant",
                    Role.tenant_id.is_(None),
                    Role.is_system.is_(True),
                    Role.deleted_at.is_(None),
                )
            )
            if not other_admin_count:
                return True
        return False

    def _user_to_info(self, user: IdentityUser) -> IdentityUserInfo:
        platform_roles = self.db.scalars(
            select(Role.code)
            .select_from(PlatformUserRole)
            .join(Role, Role.id == PlatformUserRole.role_id)
            .where(
                PlatformUserRole.identity_user_id == user.id,
                PlatformUserRole.deleted_at.is_(None),
                Role.deleted_at.is_(None),
            )
        ).all()
        memberships = self.db.scalars(
            select(TenantMembership).where(
                TenantMembership.identity_user_id == user.id,
                TenantMembership.deleted_at.is_(None),
            )
        ).all()
        membership_infos: list[UserMembershipInfo] = []
        for membership in memberships:
            tenant = self.db.get(Tenant, membership.tenant_id)
            if tenant is None or tenant.deleted_at is not None:
                continue
            role_codes = self.db.scalars(
                select(Role.code)
                .select_from(TenantMembershipRole)
                .join(Role, Role.id == TenantMembershipRole.role_id)
                .where(
                    TenantMembershipRole.membership_id == membership.id,
                    TenantMembershipRole.deleted_at.is_(None),
                    Role.deleted_at.is_(None),
                )
            ).all()
            membership_infos.append(
                UserMembershipInfo(
                    membership_id=membership.id,
                    tenant_id=tenant.id,
                    tenant_name=tenant.name,
                    status=membership.status,
                    roles=list(role_codes),
                )
            )
        return IdentityUserInfo(
            id=user.id,
            email=user.email,
            phone=user.phone,
            display_name=user.display_name,
            status=user.status,
            platform_roles=list(platform_roles),
            memberships=membership_infos,
            last_login_at=user.last_login_at,
            mfa_enabled=user.mfa_enabled,
        )

    def _role_to_response(self, role: Role, tenant_id: str | None = None) -> RoleResponse:
        return RoleResponse(
            id=role.id,
            code=role.code,
            scope=role.scope,
            name=role.name,
            is_system=role.is_system,
            tenant_id=role.tenant_id,
            description=role.description,
            permissions=permission_codes_for_role(self.db, role, tenant_id),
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

    def _bump_tenant_membership_versions_for_role(self, tenant_id: str, role_id: str) -> None:
        member_ids = self.db.scalars(
            select(TenantMembershipRole.membership_id)
            .join(TenantMembership, TenantMembership.id == TenantMembershipRole.membership_id)
            .where(
                TenantMembershipRole.role_id == role_id,
                TenantMembershipRole.deleted_at.is_(None),
                TenantMembership.tenant_id == tenant_id,
                TenantMembership.deleted_at.is_(None),
            )
        ).all()
        if member_ids:
            self.db.execute(
                update(TenantMembership)
                .where(TenantMembership.id.in_(member_ids))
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
                .values(permission_version=TenantMembership.permission_version + 1)
            )
