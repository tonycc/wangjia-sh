import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import bcrypt
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.domains.brand_party.models import BrandParty, BrandPartyAccount
from app.domains.identity.auth_schemas import (
    LoginRequest,
    LoginResponse,
    RefreshRequest,
    SelectTenantRequest,
    SwitchEntryRequest,
    TenantOption,
    TokenSubject,
)
from app.domains.identity.jwt_utils import encode_access_token
from app.domains.identity.models import (
    AppClient,
    IdentityUser,
    PlatformUserRole,
    RefreshToken,
    Role,
    Tenant,
    TenantMembership,
    TenantMembershipRole,
    TenantModuleAccess,
    UserSession,
)
from app.domains.identity.role_grants import permission_codes_for_role

LOGIN_ENTRY_ROLES = frozenset({
    "tenant-admin",
    "project-ops",
    "brand-party",
    "design-supplier",
})
SUPPLIER_ENTRY_ROLES = frozenset({"brand-party", "design-supplier"})


def entry_role_matches(roles: list[str], entry_role: str | None) -> bool:
    """入口角色只约束已经拥有系统登录角色的账号。

    只有自定义角色的成员仍可从任一企业入口进入。企业管理员和项目运营必须从
    对应入口登录。产品供应商和设计供应商都从供应商入口进入。
    """
    if not entry_role:
        return True
    if entry_role not in {"tenant-admin", "project-ops", "brand-party"}:
        return False
    accepted = SUPPLIER_ENTRY_ROLES if entry_role == "brand-party" else frozenset({entry_role})
    if any(role in accepted for role in roles):
        return True
    return not any(role in LOGIN_ENTRY_ROLES for role in roles)


class AuthError(Exception):
    def __init__(
        self, code: str, message: str, status_code: int = 400,
        detail: dict | None = None,
    ) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        self.detail = detail


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def generate_refresh_token_value() -> str:
    return secrets.token_urlsafe(48)


def hash_token(token: str) -> str:
    import hashlib
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class AuthService:
    def __init__(self, db_session: Session, settings: Settings) -> None:
        self.db = db_session
        self.settings = settings

    # ------------------------------------------------------------------
    # login
    # ------------------------------------------------------------------
    def login(self, request: LoginRequest) -> LoginResponse:
        client = self._get_enabled_client(request.client_id)
        if client is None:
            raise AuthError("WRONG_CLIENT", "Unknown or disabled client", 403)

        user = self._find_user(request.account)
        if user is None or not verify_password(request.password, user.password_hash):
            raise AuthError("AUTH_INVALID", "Invalid credentials", 401)

        if user.status != "active":
            raise AuthError("AUTH_INVALID", "Account is disabled or locked", 401)
        if self._brand_party_login_blocked(user.id):
            raise AuthError("AUTH_INVALID", "Account is disabled or locked", 401)

        # Platform client: ignore tenant_id, issue platform token
        if client.client_type == "web" and client.client_id == "platform-admin-web":
            return self._issue_platform_token(user, client)

        # Tenant-scoped client: resolve membership
        return self._issue_tenant_token(user, client, request.tenant_id, request.entry_role)

    # ------------------------------------------------------------------
    # refresh
    # ------------------------------------------------------------------
    def refresh(self, request: RefreshRequest) -> LoginResponse:
        token_hash = hash_token(request.refresh_token)
        rt = self.db.scalar(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        )
        if rt is None:
            raise AuthError("AUTH_INVALID", "Refresh token not found", 401)
        if rt.revoked_at is not None:
            self._revoke_token_chain(rt)
            raise AuthError("AUTH_INVALID", "Token reuse detected — chain revoked", 401)
        if rt.used_at is not None:
            self._revoke_token_chain(rt)
            raise AuthError("AUTH_INVALID", "Token reuse detected — chain revoked", 401)
        expires_at = rt.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at < datetime.now(UTC):
            raise AuthError("AUTH_INVALID", "Refresh token expired", 401)

        session = self.db.get(UserSession, rt.session_id)
        session_expires_at = session.expires_at if session is not None else None
        if session_expires_at is not None and session_expires_at.tzinfo is None:
            session_expires_at = session_expires_at.replace(tzinfo=UTC)
        if (
            session is None
            or session.revoked_at is not None
            or session.deleted_at is not None
            or session_expires_at is None
            or session_expires_at <= datetime.now(UTC)
        ):
            raise AuthError("AUTH_INVALID", "Session revoked", 401)

        user = self.db.get(IdentityUser, session.identity_user_id)
        if user is None or user.status != "active" or self._brand_party_login_blocked(user.id):
            raise AuthError("AUTH_INVALID", "Account inactive", 401)

        # Check permission version match
        if session.membership_id:
            membership = self.db.get(TenantMembership, session.membership_id)
            if (
                membership is None
                or membership.status != "active"
                or membership.deleted_at is not None
                or membership.identity_user_id != user.id
                or membership.tenant_id != session.tenant_id
            ):
                raise AuthError("AUTH_INVALID", "Membership inactive", 401)
            if membership.permission_version != getattr(
                session, "_permission_version_at_issue", membership.permission_version
            ):
                raise AuthError(
                    "PERMISSION_VERSION_MISMATCH",
                    "Permission version changed, please re-login",
                    401,
                )

        # Mark old token used
        rt.used_at = datetime.now(UTC)
        self.db.flush()

        # Collect permissions and roles
        roles, permissions = self._resolve_permissions(
            user.id, session.tenant_id, session.membership_id
        )

        return self._create_token_response(
            user=user,
            session=session,
            roles=roles,
            permissions=permissions,
            membership_id=session.membership_id,
            client=AppClient(
                client_id=session.client_id, client_type=session.client_type
            ),
            tenant_id=session.tenant_id,
            new_session=False,
            parent_token_id=rt.id,
        )

    # ------------------------------------------------------------------
    # logout
    # ------------------------------------------------------------------
    def logout(self, session: UserSession) -> None:
        session.revoked_at = datetime.now(UTC)
        session.revoked_reason = "user_logout"
        self.db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.session_id == session.id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=datetime.now(UTC))
        )

    # ------------------------------------------------------------------
    # select-tenant
    # ------------------------------------------------------------------
    def select_tenant(
        self, user: IdentityUser, session: UserSession, request: SelectTenantRequest
    ) -> LoginResponse:
        client = self._get_enabled_client(session.client_id)
        if client is None:
            raise AuthError("WRONG_CLIENT", "Unknown client", 403)

        membership = self.db.scalar(
            select(TenantMembership).where(
                TenantMembership.identity_user_id == user.id,
                TenantMembership.tenant_id == request.tenant_id,
                TenantMembership.status == "active",
            )
        )
        if membership is None:
            raise AuthError("NO_MEMBERSHIP", "No active membership", 403)

        tenant = self.db.get(Tenant, request.tenant_id)
        if tenant is None or tenant.status != "active":
            raise AuthError("NO_MEMBERSHIP", "Tenant not found or suspended", 403)

        session.tenant_id = tenant.id
        session.membership_id = membership.id
        self.db.flush()

        roles, permissions = self._resolve_permissions(
            user.id, tenant.id, membership.id
        )
        return self._create_token_response(
            user=user,
            session=session,
            roles=roles,
            permissions=permissions,
            membership_id=membership.id,
            client=client,
            tenant_id=tenant.id,
        )

    # ------------------------------------------------------------------
    # switch-entry
    # ------------------------------------------------------------------
    def switch_entry(
        self, user: IdentityUser, session: UserSession, request: SwitchEntryRequest
    ) -> LoginResponse:
        if session.client_type != "web":
            raise AuthError("WRONG_CLIENT", "Only web clients can switch entry", 403)

        target_client = self._get_enabled_client(request.target_client_id)
        if target_client is None or target_client.client_type != "web":
            raise AuthError("WRONG_CLIENT", "Invalid target client", 403)

        # Rule 1: switch to platform-admin-web
        if request.target_client_id == "platform-admin-web":
            return self._issue_platform_token(user, target_client, new_session=False)

        # Rule 2-5: switch to supply-web
        if request.target_client_id == "supply-web":
            return self._switch_to_supply(user, session, request, target_client)

        raise AuthError("WRONG_CLIENT", "Unsupported target client", 403)

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _find_user(self, account: str) -> IdentityUser | None:
        normalized = account.strip()
        by_email = self.db.scalar(
            select(IdentityUser).where(
                func.lower(IdentityUser.email) == normalized.lower()
            )
        )
        if by_email is not None:
            return by_email
        by_phone = self.db.scalar(
            select(IdentityUser).where(IdentityUser.phone == normalized)
        )
        if by_phone is not None:
            return by_phone
        # 邮箱/手机号登录之前创建的账号，以及生产 smoke，仍使用 username 登录。
        return self.db.scalar(
            select(IdentityUser).where(IdentityUser.username == normalized)
        )

    def _brand_party_login_blocked(self, identity_user_id: str) -> bool:
        from app.domains.brand_party.service import login_blocked_by_brand_party

        return login_blocked_by_brand_party(self.db, identity_user_id)

    def _get_enabled_client(self, client_id: str) -> AppClient | None:
        return self.db.scalar(
            select(AppClient).where(
                AppClient.client_id == client_id,
                AppClient.enabled.is_(True),
            )
        )

    def _get_active_memberships(self, user_id: str) -> list[TenantMembership]:
        return list(
            self.db.scalars(
                select(TenantMembership).where(
                    TenantMembership.identity_user_id == user_id,
                    TenantMembership.status == "active",
                    TenantMembership.deleted_at.is_(None),
                )
            ).all()
        )

    def _resolve_permissions(
        self,
        user_id: str,
        tenant_id: str | None,
        membership_id: str | None,
    ) -> tuple[list[str], list[str]]:
        """Return (roles, permissions) for a user in context."""
        roles: list[str] = []
        permissions: list[str] = []

        if membership_id is None:
            # Platform scope: resolve THIS user's platform role bindings.
            # Must filter by user_id — granting all platform roles to any
            # authenticated user would make platform admin self-assignable.
            platform_roles = list(
                self.db.scalars(
                    select(Role)
                    .join(PlatformUserRole, PlatformUserRole.role_id == Role.id)
                    .where(
                        PlatformUserRole.identity_user_id == user_id,
                        PlatformUserRole.deleted_at.is_(None),
                        Role.tenant_id.is_(None),
                        Role.scope == "platform",
                        Role.deleted_at.is_(None),
                    )
                ).all()
            )
            roles = [r.code for r in platform_roles]
            permission_set: set[str] = set()
            for role in platform_roles:
                permission_set.update(permission_codes_for_role(self.db, role, None))
            permissions = list(permission_set)
        else:
            # Tenant scope: resolve via membership_roles
            role_ids = list(
                self.db.scalars(
                    select(TenantMembershipRole.role_id).where(
                        TenantMembershipRole.membership_id == membership_id,
                        TenantMembershipRole.deleted_at.is_(None),
                    )
                ).all()
            )
            resolved_roles = (
                list(self.db.scalars(
                    select(Role).where(
                        Role.id.in_(role_ids),
                        Role.deleted_at.is_(None),
                    )
                ).all())
                if role_ids
                else []
            )
            roles = [r.code for r in resolved_roles]
            permission_set: set[str] = set()
            for r in resolved_roles:
                permission_set.update(permission_codes_for_role(self.db, r, tenant_id))
            if self._is_supplier_admin(user_id, tenant_id):
                permission_set.add("brand_party:account:own:manage")
            permissions = list(permission_set)

        return roles, permissions

    def _is_supplier_admin(self, user_id: str, tenant_id: str | None) -> bool:
        if tenant_id is None:
            return False
        account_id = self.db.scalar(
            select(BrandPartyAccount.id)
            .join(BrandParty, BrandParty.id == BrandPartyAccount.brand_party_id)
            .where(
                BrandPartyAccount.identity_user_id == user_id,
                BrandPartyAccount.tenant_id == tenant_id,
                BrandPartyAccount.is_admin.is_(True),
                BrandPartyAccount.status == "active",
                BrandPartyAccount.deleted_at.is_(None),
                BrandParty.tenant_id == tenant_id,
                BrandParty.status == "active",
                BrandParty.deleted_at.is_(None),
            )
        )
        return account_id is not None

    def _resolve_permission_version(
        self, user: IdentityUser, membership_id: str | None
    ) -> int:
        if membership_id is None:
            return user.platform_permission_version
        membership = self.db.get(TenantMembership, membership_id)
        return membership.permission_version if membership else 1

    def _issue_platform_token(
        self,
        user: IdentityUser,
        client: AppClient,
        new_session: bool = True,
    ) -> LoginResponse:
        roles, permissions = self._resolve_permissions(
            user.id, tenant_id=None, membership_id=None
        )
        if not roles:
            raise AuthError(
                "NO_PLATFORM_ACCESS",
                "User is not a platform administrator",
                403,
            )
        return self._create_token_response(
            user=user,
            session=None,
            roles=roles,
            permissions=permissions,
            membership_id=None,
            client=client,
            tenant_id=None,
            new_session=new_session,
        )

    def _entry_allowed(
        self,
        user_id: str,
        membership: TenantMembership,
        entry_role: str | None,
    ) -> bool:
        if not entry_role:
            return True
        roles, _permissions = self._resolve_permissions(
            user_id, membership.tenant_id, membership.id
        )
        return entry_role_matches(roles, entry_role)

    def _issue_tenant_token(
        self,
        user: IdentityUser,
        client: AppClient,
        requested_tenant_id: str | None,
        entry_role: str | None = None,
    ) -> LoginResponse:
        memberships = self._get_active_memberships(user.id)

        if not memberships:
            raise AuthError("NO_MEMBERSHIP", "No active membership", 403)

        if requested_tenant_id:
            chosen = next(
                (item for item in memberships if item.tenant_id == requested_tenant_id), None
            )
            if chosen is None:
                raise AuthError(
                    "NO_MEMBERSHIP", "No active membership in this tenant", 403
                )
            if not self._entry_allowed(user.id, chosen, entry_role):
                raise AuthError("ROLE_MISMATCH", "这个账号不能从当前角色入口登录", 403)
            return self._validate_and_issue_tenant_token(user, client, chosen)

        memberships = [
            item for item in memberships if self._entry_allowed(user.id, item, entry_role)
        ]
        if not memberships:
            raise AuthError("ROLE_MISMATCH", "这个账号不能从当前角色入口登录", 403)
        if len(memberships) > 1:
            tenants = self.db.scalars(
                select(Tenant).where(
                    Tenant.id.in_([item.tenant_id for item in memberships])
                )
            ).all()
            tenant_map = {tenant.id: tenant for tenant in tenants}
            options = [
                TenantOption(
                    tenant_id=tenant.id,
                    tenant_name=tenant.name,
                    roles=[],
                )
                for item in memberships
                if (tenant := tenant_map.get(item.tenant_id))
            ]
            raise AuthError(
                "TENANT_SELECTION_REQUIRED",
                "Please select a tenant",
                400,
                detail={
                    "code": "TENANT_SELECTION_REQUIRED",
                    "message": "Please select a tenant",
                    "available_tenants": [option.model_dump() for option in options],
                },
            )
        return self._validate_and_issue_tenant_token(user, client, memberships[0])

    def _validate_and_issue_tenant_token(
        self,
        user: IdentityUser,
        client: AppClient,
        membership: TenantMembership,
    ) -> LoginResponse:
        tenant = self.db.get(Tenant, membership.tenant_id)
        if tenant is None or tenant.status != "active":
            raise AuthError("NO_MEMBERSHIP", "Tenant not found or suspended", 403)

        if client.client_id != "platform-admin-web":
            has_enabled = self.db.scalar(
                select(TenantModuleAccess).where(
                    TenantModuleAccess.tenant_id == tenant.id,
                    TenantModuleAccess.enabled.is_(True),
                )
            )
            if has_enabled is None:
                raise AuthError(
                    "MODULE_DISABLED",
                    "No modules enabled for this tenant",
                    403,
                )

        roles, permissions = self._resolve_permissions(
            user.id, tenant.id, membership.id
        )
        return self._create_token_response(
            user=user,
            session=None,
            roles=roles,
            permissions=permissions,
            membership_id=membership.id,
            client=client,
            tenant_id=tenant.id,
        )

    def _switch_to_supply(
        self,
        user: IdentityUser,
        session: UserSession,
        request: SwitchEntryRequest,
        target_client: AppClient,
    ) -> LoginResponse:
        memberships = self._get_active_memberships(user.id)
        if not memberships:
            raise AuthError("NO_MEMBERSHIP", "No active membership", 403)

        if request.target_tenant_id:
            membership = next(
                (m for m in memberships if m.tenant_id == request.target_tenant_id),
                None,
            )
            if membership is None:
                raise AuthError(
                    "NO_MEMBERSHIP", "No active membership in this tenant", 403
                )
            return self._validate_and_issue_tenant_token(
                user, target_client, membership
            )

        if len(memberships) > 1:
            tenants = self.db.scalars(
                select(Tenant).where(
                    Tenant.id.in_([m.tenant_id for m in memberships])
                )
            ).all()
            tenant_map = {t.id: t for t in tenants}
            options = [
                TenantOption(
                    tenant_id=t.id,
                    tenant_name=t.name,
                    roles=[],
                )
                for m in memberships
                if (t := tenant_map.get(m.tenant_id))
            ]
            raise AuthError(
                "TENANT_SELECTION_REQUIRED",
                "Please select a tenant",
                400,
                detail={
                    "code": "TENANT_SELECTION_REQUIRED",
                    "message": "Please select a tenant",
                    "available_tenants": [o.model_dump() for o in options],
                },
            )

        # Single membership — auto-select
        membership = memberships[0]
        return self._validate_and_issue_tenant_token(
            user, target_client, membership
        )

    def _create_token_response(
        self,
        *,
        user: IdentityUser,
        session: UserSession | None,
        roles: list[str],
        permissions: list[str],
        membership_id: str | None,
        client: AppClient,
        tenant_id: str | None,
        new_session: bool = True,
        parent_token_id: str | None = None,
    ) -> LoginResponse:
        if new_session or session is None:
            session = UserSession(
                id=str(uuid4()),
                identity_user_id=user.id,
                tenant_id=tenant_id,
                membership_id=membership_id,
                client_id=client.client_id,
                client_type=client.client_type,
                expires_at=datetime.now(UTC)
                + timedelta(days=self.settings.jwt_refresh_token_expire_days),
            )
            self.db.add(session)
            self.db.flush()

        subject_scope = "platform" if tenant_id is None else "tenant"
        permission_version = self._resolve_permission_version(user, membership_id)

        access_token = encode_access_token(
            subject_id=user.id,
            tenant_id=tenant_id,
            membership_id=membership_id,
            session_id=session.id,
            client_id=client.client_id,
            client_type=client.client_type,
            subject_scope=subject_scope,
            roles=roles,
            permissions=permissions,
            permission_version=permission_version,
            settings=self.settings,
        )

        refresh_value = generate_refresh_token_value()
        refresh_expires_at = datetime.now(UTC) + timedelta(
            days=self.settings.jwt_refresh_token_expire_days
        )
        session_expires_at = session.expires_at
        if session_expires_at.tzinfo is None:
            session_expires_at = session_expires_at.replace(tzinfo=UTC)
        refresh_expires_at = min(refresh_expires_at, session_expires_at)
        rt = RefreshToken(
            id=str(uuid4()),
            session_id=session.id,
            token_hash=hash_token(refresh_value),
            parent_token_id=parent_token_id,
            expires_at=refresh_expires_at,
        )
        self.db.add(rt)
        self.db.flush()

        user.last_login_at = datetime.now(UTC)
        self.db.flush()

        return LoginResponse(
            access_token=access_token,
            refresh_token=refresh_value,
            expires_in=self.settings.jwt_access_token_expire_minutes * 60,
            subject=TokenSubject(
                identity_user_id=user.id,
                tenant_id=tenant_id,
                membership_id=membership_id,
                subject_scope=subject_scope,
                client_id=client.client_id,
                roles=roles,
                permissions=permissions,
            ),
        )

    def _revoke_token_chain(self, rt: RefreshToken) -> None:
        session_id = rt.session_id
        self.db.execute(
            update(RefreshToken)
            .where(RefreshToken.session_id == session_id)
            .values(revoked_at=datetime.now(UTC))
        )
        session = self.db.get(UserSession, session_id)
        if session:
            session.revoked_at = datetime.now(UTC)
            session.revoked_reason = "token_reuse_detected"
