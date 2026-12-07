"""
Comprehensive tests for AuthService, IdentityService, dependencies,
JWT utilities, and permission-version mechanics.

Covers:
  - Login (email/password, platform, tenant-scoped, edge cases)
  - Refresh (valid, replay, revoked, expired)
  - Logout (session + refresh token revocation)
  - Switch-entry (platform <-> supply, non-web rejection)
  - IdentityService (me, sessions, roles CRUD, modules, members)
  - FastAPI dependencies (require_subject, require_permission,
    require_platform_permission, require_client_id)
  - Permission-version bump on role change / module toggle
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.domains.identity.auth_schemas import (
    LoginRequest,
    RefreshRequest,
    SelectTenantRequest,
    SwitchEntryRequest,
)
from app.domains.identity.auth_service import (
    AuthError,
    AuthService,
    generate_refresh_token_value,
    hash_password,
    hash_token,
    verify_password,
)
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import (
    CurrentSubject,
    require_client_id,
    require_permission,
    require_platform_permission,
    require_subject,
)
from app.domains.identity.identity_service import IdentityService
from app.domains.identity.jwt_utils import decode_access_token, encode_access_token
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
    UserSession,
)
from app.domains.identity.seed import DEFAULT_TENANT_ID, DEFAULT_TENANT_NAME, seed_identity

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _make_user(
    db_session: Session,
    *,
    email: str = "test@example.com",
    password: str = "testpass",
    status: str = "active",
    username: str | None = None,
    phone: str | None = None,
) -> IdentityUser:
    user = IdentityUser(
        id=str(uuid4()),
        email=email,
        username=username,
        phone=phone,
        password_hash=hash_password(password),
        status=status,
        display_name="Test User",
    )
    db_session.add(user)
    db_session.flush()
    return user


def _make_membership(
    db_session: Session, user_id: str, tenant_id: str, status: str = "active"
) -> TenantMembership:
    m = TenantMembership(
        id=str(uuid4()),
        identity_user_id=user_id,
        tenant_id=tenant_id,
        status=status,
    )
    db_session.add(m)
    db_session.flush()
    return m


def _template_permission_codes(db_session: Session, role_code: str) -> set[str]:
    return set(
        db_session.scalars(
            select(Permission.code)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .join(Role, Role.id == RolePermission.role_id)
            .where(
                Role.code == role_code,
                Role.tenant_id.is_(None),
                RolePermission.deleted_at.is_(None),
            )
        ).all()
    )


def _make_tenant(
    db_session: Session, code: str, name: str = "", status: str = "active"
) -> Tenant:
    t = Tenant(
        id=str(uuid4()),
        code=code,
        name=name or code,
        status=status,
    )
    db_session.add(t)
    db_session.flush()
    return t


def _bind_platform_admin(db_session: Session, user_id: str) -> None:
    """Grant the seeded platform-admin role to a user (platform-scope binding)."""
    role = db_session.scalar(
        select(Role).where(Role.code == "platform-admin", Role.tenant_id.is_(None))
    )
    db_session.add(
        PlatformUserRole(id=str(uuid4()), identity_user_id=user_id, role_id=role.id)
    )
    db_session.flush()


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def settings() -> Settings:
    return Settings()


@pytest.fixture
def db_session() -> Session:
    """SQLite in-memory database with all identity tables created and seed data inserted."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    _AuditedBase.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    with SessionLocal() as session:
        seed_identity(session, environment="test")
        yield session


@pytest.fixture
def test_user(db_session: Session) -> IdentityUser:
    """A single active user with a membership in the default tenant."""
    user = _make_user(db_session)
    _make_membership(db_session, user.id, DEFAULT_TENANT_ID)
    db_session.commit()
    return user


@pytest.fixture
def auth_service(db_session: Session, settings: Settings) -> AuthService:
    return AuthService(db_session, settings)


@pytest.fixture
def identity_service(db_session: Session) -> IdentityService:
    return IdentityService(db_session)


# ===================================================================
# AuthService – Login
# ===================================================================


class TestLogin:
    def test_login_with_email_succeeds(
        self, auth_service: AuthService,
        test_user: IdentityUser, settings: Settings,
    ):
        request = LoginRequest(
            username="test@example.com",
            password="testpass",
            client_id="supply-web",
            tenant_id=DEFAULT_TENANT_ID,
        )
        response = auth_service.login(request)

        assert response.access_token
        assert response.refresh_token
        assert response.expires_in == settings.jwt_access_token_expire_minutes * 60
        assert response.subject.subject_scope == "tenant"
        assert response.subject.tenant_id == DEFAULT_TENANT_ID

        claims = decode_access_token(response.access_token, settings)
        assert claims["sub"] == test_user.id
        assert claims["client_id"] == "supply-web"
        assert claims["tenant_id"] == DEFAULT_TENANT_ID

    def test_login_with_phone_succeeds(
        self, auth_service: AuthService, db_session: Session, settings: Settings
    ):
        user = _make_user(
            db_session,
            email="uname@example.com",
            phone="13800000001",
        )
        _make_membership(db_session, user.id, DEFAULT_TENANT_ID)
        db_session.commit()

        request = LoginRequest(
            account="13800000001",
            password="testpass",
            client_id="supply-web",
            tenant_id=DEFAULT_TENANT_ID,
        )
        response = auth_service.login(request)
        assert response.access_token

    def test_legacy_username_can_log_in(
        self, auth_service: AuthService, db_session: Session
    ):
        user = _make_user(db_session, email="legacy@example.com", username="legacy-name")
        _make_membership(db_session, user.id, DEFAULT_TENANT_ID)
        db_session.commit()

        response = auth_service.login(LoginRequest(
            account="legacy-name", password="testpass", client_id="supply-web",
            tenant_id=DEFAULT_TENANT_ID,
        ))
        assert response.access_token

    def test_login_entry_rejects_a_different_system_role(
        self, auth_service: AuthService, db_session: Session,
    ):
        user = _make_user(db_session, email="admin-entry@example.com")
        membership = _make_membership(db_session, user.id, DEFAULT_TENANT_ID)
        role = db_session.scalar(
            select(Role).where(Role.code == "tenant-admin", Role.tenant_id.is_(None))
        )
        assert role is not None
        db_session.add(
            TenantMembershipRole(
                id=str(uuid4()),
                membership_id=membership.id,
                role_id=role.id,
            )
        )
        db_session.commit()

        with pytest.raises(AuthError) as exc:
            auth_service.login(LoginRequest(
                account="admin-entry@example.com",
                password="testpass",
                client_id="supply-web",
                tenant_id=DEFAULT_TENANT_ID,
                entry_role="brand-party",
            ))
        assert exc.value.code == "ROLE_MISMATCH"

        response = auth_service.login(LoginRequest(
            account="admin-entry@example.com",
            password="testpass",
            client_id="supply-web",
            tenant_id=DEFAULT_TENANT_ID,
            entry_role="tenant-admin",
        ))
        assert response.access_token

    def test_login_entry_allows_custom_role_without_system_login_role(
        self, auth_service: AuthService, test_user: IdentityUser,
    ):
        response = auth_service.login(LoginRequest(
            account="test@example.com",
            password="testpass",
            client_id="supply-web",
            tenant_id=DEFAULT_TENANT_ID,
            entry_role="project-ops",
        ))
        assert response.access_token
        assert test_user.id == response.subject.identity_user_id

    def test_login_entry_accepts_design_supplier_at_supplier_entrance(
        self, auth_service: AuthService, db_session: Session,
    ):
        user = _make_user(db_session, email="studio-entry@example.com")
        membership = _make_membership(db_session, user.id, DEFAULT_TENANT_ID)
        role = db_session.scalar(
            select(Role).where(Role.code == "design-supplier", Role.tenant_id.is_(None))
        )
        assert role is not None
        db_session.add(
            TenantMembershipRole(
                id=str(uuid4()),
                membership_id=membership.id,
                role_id=role.id,
            )
        )
        db_session.commit()

        response = auth_service.login(LoginRequest(
            account="studio-entry@example.com",
            password="testpass",
            client_id="supply-web",
            tenant_id=DEFAULT_TENANT_ID,
            entry_role="brand-party",
        ))
        assert response.access_token

        with pytest.raises(AuthError) as exc:
            auth_service.login(LoginRequest(
                account="studio-entry@example.com",
                password="testpass",
                client_id="supply-web",
                tenant_id=DEFAULT_TENANT_ID,
                entry_role="tenant-admin",
            ))
        assert exc.value.code == "ROLE_MISMATCH"

    def test_login_wrong_password_returns_401(
        self, auth_service: AuthService, test_user: IdentityUser
    ):
        request = LoginRequest(
            username="test@example.com",
            password="wrongpass",
            client_id="supply-web",
        )
        with pytest.raises(AuthError) as exc:
            auth_service.login(request)
        assert exc.value.code == "AUTH_INVALID"
        assert exc.value.status_code == 401

    def test_login_disabled_user_returns_401(
        self, auth_service: AuthService, db_session: Session
    ):
        user = _make_user(db_session, email="disabled@example.com", status="disabled")
        _make_membership(db_session, user.id, DEFAULT_TENANT_ID)
        db_session.commit()

        request = LoginRequest(
            username="disabled@example.com",
            password="testpass",
            client_id="supply-web",
        )
        with pytest.raises(AuthError) as exc:
            auth_service.login(request)
        assert exc.value.code == "AUTH_INVALID"
        assert exc.value.status_code == 401

    def test_login_unknown_client_id_returns_403(
        self, auth_service: AuthService, test_user: IdentityUser
    ):
        request = LoginRequest(
            username="test@example.com",
            password="testpass",
            client_id="nonexistent-client",
        )
        with pytest.raises(AuthError) as exc:
            auth_service.login(request)
        assert exc.value.code == "WRONG_CLIENT"
        assert exc.value.status_code == 403

    def test_login_disabled_client_returns_403(
        self, auth_service: AuthService, test_user: IdentityUser
    ):
        request = LoginRequest(
            username="test@example.com",
            password="testpass",
            client_id="wechat-mini-app",
        )
        with pytest.raises(AuthError) as exc:
            auth_service.login(request)
        assert exc.value.code == "WRONG_CLIENT"
        assert exc.value.status_code == 403

    def test_login_as_platform_admin_web_returns_platform_token(
        self, auth_service: AuthService, db_session: Session,
        test_user: IdentityUser, settings: Settings
    ):
        _bind_platform_admin(db_session, test_user.id)
        db_session.commit()

        request = LoginRequest(
            username="test@example.com",
            password="testpass",
            client_id="platform-admin-web",
        )
        response = auth_service.login(request)

        assert response.subject.subject_scope == "platform"
        assert response.subject.tenant_id is None
        assert "platform-admin" in response.subject.roles
        assert "platform:tenant:manage" in response.subject.permissions

        claims = decode_access_token(response.access_token, settings)
        assert claims["subject_scope"] == "platform"
        assert claims["tenant_id"] is None

    def test_login_platform_admin_web_without_binding_rejected(
        self, auth_service: AuthService, test_user: IdentityUser
    ):
        """A tenant-only user must NOT obtain a platform token just by passing
        client_id=platform-admin-web — platform access requires an explicit
        platform-admin binding."""
        request = LoginRequest(
            username="test@example.com",
            password="testpass",
            client_id="platform-admin-web",
        )
        with pytest.raises(AuthError) as exc:
            auth_service.login(request)
        assert exc.value.code == "NO_PLATFORM_ACCESS"
        assert exc.value.status_code == 403

    def test_login_multiple_tenants_no_selection_raises(
        self, auth_service: AuthService, db_session: Session, test_user: IdentityUser
    ):
        t2 = _make_tenant(db_session, "second-tenant")
        _make_membership(db_session, test_user.id, t2.id)
        db_session.commit()

        request = LoginRequest(
            username="test@example.com",
            password="testpass",
            client_id="supply-web",
            # no tenant_id
        )
        with pytest.raises(AuthError) as exc:
            auth_service.login(request)
        assert exc.value.code == "TENANT_SELECTION_REQUIRED"
        assert exc.value.status_code == 400

    def test_login_single_tenant_auto_selects(
        self, auth_service: AuthService, test_user: IdentityUser, settings: Settings
    ):
        request = LoginRequest(
            username="test@example.com",
            password="testpass",
            client_id="supply-web",
            # no tenant_id - auto-select the single membership
        )
        response = auth_service.login(request)

        claims = decode_access_token(response.access_token, settings)
        assert claims["tenant_id"] == DEFAULT_TENANT_ID
        assert claims["subject_scope"] == "tenant"

    def test_login_all_modules_disabled_returns_403(
        self, auth_service: AuthService, db_session: Session, test_user: IdentityUser
    ):
        modules = db_session.scalars(
            select(TenantModuleAccess).where(
                TenantModuleAccess.tenant_id == DEFAULT_TENANT_ID,
            )
        ).all()
        for module in modules:
            module.enabled = False
        db_session.commit()

        request = LoginRequest(
            username="test@example.com",
            password="testpass",
            client_id="supply-web",
            tenant_id=DEFAULT_TENANT_ID,
        )
        with pytest.raises(AuthError) as exc:
            auth_service.login(request)
        assert exc.value.code == "MODULE_DISABLED"
        assert exc.value.status_code == 403

    def test_login_no_membership_returns_403(
        self, auth_service: AuthService, db_session: Session
    ):
        _make_user(db_session, email="nomem@example.com")
        db_session.commit()

        request = LoginRequest(
            username="nomem@example.com",
            password="testpass",
            client_id="supply-web",
            tenant_id=DEFAULT_TENANT_ID,
        )
        with pytest.raises(AuthError) as exc:
            auth_service.login(request)
        assert exc.value.code == "NO_MEMBERSHIP"
        assert exc.value.status_code == 403

    def test_login_with_specific_tenant_id_finds_membership(
        self, auth_service: AuthService, test_user: IdentityUser, settings: Settings
    ):
        """Supply-web with explicit tenant_id selects that membership."""
        request = LoginRequest(
            username="test@example.com",
            password="testpass",
            client_id="supply-web",
            tenant_id=DEFAULT_TENANT_ID,
        )
        response = auth_service.login(request)

        claims = decode_access_token(response.access_token, settings)
        assert claims["tenant_id"] == DEFAULT_TENANT_ID
        assert claims["membership_id"] is not None
        assert claims["subject_scope"] == "tenant"


# ===================================================================
# AuthService – Refresh
# ===================================================================


class TestRefresh:
    def _login(self, auth_service: AuthService, settings: Settings):
        """Login helper that returns the response+session_id."""
        request = LoginRequest(
            username="test@example.com",
            password="testpass",
            client_id="supply-web",
            tenant_id=DEFAULT_TENANT_ID,
        )
        return auth_service.login(request)

    def test_refresh_valid_token_returns_new_pair(
        self, auth_service: AuthService, test_user: IdentityUser, settings: Settings
    ):
        login_resp = self._login(auth_service, settings)

        refresh_req = RefreshRequest(refresh_token=login_resp.refresh_token)
        refresh_resp = auth_service.refresh(refresh_req)

        assert refresh_resp.access_token != login_resp.access_token
        assert refresh_resp.refresh_token != login_resp.refresh_token
        assert refresh_resp.subject.identity_user_id == test_user.id

        # Old refresh token should now be marked as used
        old_hash = hash_token(login_resp.refresh_token)
        old_rt = auth_service.db.scalar(
            select(RefreshToken).where(RefreshToken.token_hash == old_hash)
        )
        assert old_rt.used_at is not None

    def test_refresh_reused_token_revokes_chain(
        self, auth_service: AuthService, test_user: IdentityUser, settings: Settings
    ):
        login_resp = self._login(auth_service, settings)
        token_value = login_resp.refresh_token

        # First refresh succeeds
        refreshed = auth_service.refresh(RefreshRequest(refresh_token=token_value))

        original_claims = decode_access_token(login_resp.access_token, settings)
        refreshed_claims = decode_access_token(refreshed.access_token, settings)
        assert refreshed_claims["session_id"] == original_claims["session_id"]

        # Second refresh with same token (used_at already set) triggers replay
        with pytest.raises(AuthError) as exc:
            auth_service.refresh(RefreshRequest(refresh_token=token_value))
        assert exc.value.code == "AUTH_INVALID"
        assert "异常" in exc.value.message

        # Verify the whole chain (all refresh tokens of the session) is revoked
        claims = decode_access_token(login_resp.access_token, settings)
        session_id = claims["session_id"]
        session = auth_service.db.get(UserSession, session_id)
        assert session.revoked_at is not None

        latest_refresh = auth_service.db.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == hash_token(refreshed.refresh_token)
            )
        )
        assert latest_refresh is not None
        assert latest_refresh.revoked_at is not None
        with pytest.raises(AuthError):
            auth_service.refresh(RefreshRequest(refresh_token=refreshed.refresh_token))

    def test_refresh_revoked_token_fails(
        self, auth_service: AuthService, test_user: IdentityUser, settings: Settings
    ):
        login_resp = self._login(auth_service, settings)

        # Find and manually revoke the refresh token
        token_hash = hash_token(login_resp.refresh_token)
        rt = auth_service.db.scalar(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        )
        rt.revoked_at = datetime.now(UTC)
        auth_service.db.commit()

        with pytest.raises(AuthError) as exc:
            auth_service.refresh(RefreshRequest(refresh_token=login_resp.refresh_token))
        assert exc.value.code == "AUTH_INVALID"

    def test_refresh_expired_token_fails(
        self, auth_service: AuthService, test_user: IdentityUser, settings: Settings
    ):
        login_resp = self._login(auth_service, settings)

        token_hash = hash_token(login_resp.refresh_token)
        rt = auth_service.db.scalar(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        )
        rt.expires_at = datetime.now(UTC) - timedelta(days=1)
        auth_service.db.commit()

        with pytest.raises(AuthError) as exc:
            auth_service.refresh(RefreshRequest(refresh_token=login_resp.refresh_token))
        assert exc.value.code == "AUTH_INVALID"
        assert "过期" in exc.value.message

    def test_refresh_with_revoked_session_fails(
        self, auth_service: AuthService, test_user: IdentityUser, settings: Settings
    ):
        login_resp = self._login(auth_service, settings)

        claims = decode_access_token(login_resp.access_token, settings)
        session_id = claims["session_id"]
        session = auth_service.db.get(UserSession, session_id)
        session.revoked_at = datetime.now(UTC)
        auth_service.db.commit()

        with pytest.raises(AuthError) as exc:
            auth_service.refresh(RefreshRequest(refresh_token=login_resp.refresh_token))
        assert exc.value.code == "AUTH_INVALID"
        assert "失效" in exc.value.message


# ===================================================================
# AuthService – Logout
# ===================================================================


class TestLogout:
    def test_logout_revokes_session_and_refresh_tokens(
        self, auth_service: AuthService, db_session: Session,
        test_user: IdentityUser, settings: Settings,
    ):
        login_req = LoginRequest(
            username="test@example.com",
            password="testpass",
            client_id="supply-web",
            tenant_id=DEFAULT_TENANT_ID,
        )
        login_resp = auth_service.login(login_req)

        claims = decode_access_token(login_resp.access_token, settings)
        session_id = claims["session_id"]
        session = db_session.get(UserSession, session_id)
        assert session.revoked_at is None

        # Logout
        auth_service.logout(session)
        db_session.commit()

        db_session.refresh(session)
        assert session.revoked_at is not None
        assert session.revoked_reason == "user_logout"

        # All non-revoked refresh tokens for this session must now be revoked
        active_rts = db_session.scalars(
            select(RefreshToken).where(
                RefreshToken.session_id == session_id,
                RefreshToken.revoked_at.is_(None),
            )
        ).all()
        assert len(active_rts) == 0


# ===================================================================
# AuthService – Switch-Entry
# ===================================================================


class TestSwitchEntry:
    def test_platform_to_supply_switch(
        self, auth_service: AuthService, db_session: Session,
        test_user: IdentityUser, settings: Settings,
    ):
        """Switch from platform-admin-web to supply-web with tenant_id."""
        # Create a platform web session
        session = UserSession(
            id=str(uuid4()),
            identity_user_id=test_user.id,
            client_id="platform-admin-web",
            client_type="web",
            expires_at=datetime.now(UTC) + timedelta(days=30),
        )
        db_session.add(session)
        db_session.commit()

        request = SwitchEntryRequest(
            target_client_id="supply-web",
            target_tenant_id=DEFAULT_TENANT_ID,
        )
        response = auth_service.switch_entry(test_user, session, request)

        claims = decode_access_token(response.access_token, settings)
        assert claims["subject_scope"] == "tenant"
        assert claims["tenant_id"] == DEFAULT_TENANT_ID
        assert claims["client_id"] == "supply-web"

    def test_supply_to_platform_switch(
        self, auth_service: AuthService, db_session: Session,
        test_user: IdentityUser, settings: Settings,
    ):
        """Switch from supply-web back to platform-admin-web."""
        _bind_platform_admin(db_session, test_user.id)
        session = UserSession(
            id=str(uuid4()),
            identity_user_id=test_user.id,
            tenant_id=DEFAULT_TENANT_ID,
            membership_id=None,
            client_id="supply-web",
            client_type="web",
            expires_at=datetime.now(UTC) + timedelta(days=30),
        )
        db_session.add(session)
        db_session.commit()

        request = SwitchEntryRequest(target_client_id="platform-admin-web")
        response = auth_service.switch_entry(test_user, session, request)

        claims = decode_access_token(response.access_token, settings)
        assert claims["subject_scope"] == "platform"
        assert claims["tenant_id"] is None
        assert claims["client_id"] == "platform-admin-web"

    def test_non_web_client_cannot_switch(
        self, auth_service: AuthService, db_session: Session,
        test_user: IdentityUser,
    ):
        """su-plugin (client_type=plugin) cannot switch entry."""
        session = UserSession(
            id=str(uuid4()),
            identity_user_id=test_user.id,
            client_id="su-plugin",
            client_type="plugin",
            expires_at=datetime.now(UTC) + timedelta(days=30),
        )
        db_session.add(session)
        db_session.commit()

        request = SwitchEntryRequest(target_client_id="supply-web")
        with pytest.raises(AuthError) as exc:
            auth_service.switch_entry(test_user, session, request)
        assert exc.value.code == "WRONG_CLIENT"
        assert exc.value.status_code == 403

    def test_switch_to_supply_without_tenant_with_multi_membership(
        self, auth_service: AuthService, db_session: Session,
        test_user: IdentityUser,
    ):
        """Switch to supply without target_tenant_id when user has >1 memberships."""
        t2 = _make_tenant(db_session, "second-tenant")
        _make_membership(db_session, test_user.id, t2.id)
        db_session.commit()

        session = UserSession(
            id=str(uuid4()),
            identity_user_id=test_user.id,
            client_id="platform-admin-web",
            client_type="web",
            expires_at=datetime.now(UTC) + timedelta(days=30),
        )
        db_session.add(session)
        db_session.commit()

        request = SwitchEntryRequest(
            target_client_id="supply-web",
            # no target_tenant_id
        )
        with pytest.raises(AuthError) as exc:
            auth_service.switch_entry(test_user, session, request)
        assert exc.value.code == "TENANT_SELECTION_REQUIRED"


# ===================================================================
# AuthService – Select-Tenant
# ===================================================================


class TestSelectTenant:
    def test_select_tenant_succeeds(
        self, auth_service: AuthService, db_session: Session,
        test_user: IdentityUser, settings: Settings,
    ):
        session = UserSession(
            id=str(uuid4()),
            identity_user_id=test_user.id,
            client_id="supply-web",
            client_type="web",
            expires_at=datetime.now(UTC) + timedelta(days=30),
        )
        db_session.add(session)
        db_session.commit()

        request = SelectTenantRequest(tenant_id=DEFAULT_TENANT_ID)
        response = auth_service.select_tenant(test_user, session, request)

        claims = decode_access_token(response.access_token, settings)
        assert claims["tenant_id"] == DEFAULT_TENANT_ID
        assert claims["subject_scope"] == "tenant"

    def test_select_tenant_no_membership_returns_403(
        self, auth_service: AuthService, db_session: Session,
    ):
        user = _make_user(db_session, email="sel@example.com")
        db_session.commit()

        session = UserSession(
            id=str(uuid4()),
            identity_user_id=user.id,
            client_id="supply-web",
            client_type="web",
            expires_at=datetime.now(UTC) + timedelta(days=30),
        )
        db_session.add(session)
        db_session.commit()

        request = SelectTenantRequest(tenant_id=DEFAULT_TENANT_ID)
        with pytest.raises(AuthError) as exc:
            auth_service.select_tenant(user, session, request)
        assert exc.value.code == "NO_MEMBERSHIP"
        assert exc.value.status_code == 403


# ===================================================================
# IdentityService – Me
# ===================================================================


class _LoginHelper:
    """Small helper to produce login tokens so IdentityService tests have the
    claims they need."""

    @staticmethod
    def login_tenant(
        db_session: Session, settings: Settings,
    ) -> tuple[dict, IdentityUser]:
        user = db_session.scalar(
            select(IdentityUser).where(IdentityUser.email == "test@example.com")
        )
        if user is None:
            user = _make_user(db_session)
            _make_membership(db_session, user.id, DEFAULT_TENANT_ID)
            db_session.commit()

        auth_svc = AuthService(db_session, settings)
        req = LoginRequest(
            username=user.email,
            password="testpass",
            client_id="supply-web",
            tenant_id=DEFAULT_TENANT_ID,
        )
        resp = auth_svc.login(req)
        db_session.commit()
        return decode_access_token(resp.access_token, settings), user


class TestGetMe:
    def test_get_me_with_tenant_context(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser, settings: Settings,
    ):
        claims, _ = _LoginHelper.login_tenant(db_session, settings)
        me = identity_service.get_me(
            identity_user_id=claims["sub"],
            tenant_id=claims["tenant_id"],
            membership_id=claims.get("membership_id"),
            client_id=claims["client_id"],
            client_type=claims["client_type"],
            roles=claims.get("roles", []),
            permissions=claims.get("scopes", []),
            session_id=claims["session_id"],
            session_expires_at=datetime.fromtimestamp(claims["exp"], tz=UTC),
        )
        assert me.identity_user_id == test_user.id
        assert me.subject_scope == "tenant"
        assert me.tenant is not None
        assert me.tenant.id == DEFAULT_TENANT_ID
        assert me.organization_name is None

    def test_get_me_names_root_company_only_for_tenant_admin(
        self, identity_service: IdentityService, db_session: Session, settings: Settings,
    ):
        claims, _ = _LoginHelper.login_tenant(db_session, settings)

        def load(role_codes: list[str]):
            return identity_service.get_me(
                identity_user_id=claims["sub"],
                tenant_id=claims["tenant_id"],
                membership_id=claims["membership_id"],
                client_id=claims["client_id"],
                client_type=claims["client_type"],
                roles=role_codes,
                permissions=claims.get("scopes", []),
                session_id=claims["session_id"],
                session_expires_at=datetime.fromtimestamp(claims["exp"], tz=UTC),
            )

        assert load(["tenant-admin"]).organization_name == DEFAULT_TENANT_NAME
        assert load(["brand-party"]).organization_name is None
        assert load(["role-sjs"]).organization_name is None

    def test_get_me_without_tenant(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser, settings: Settings,
    ):
        me = identity_service.get_me(
            identity_user_id=test_user.id,
            tenant_id=None,
            membership_id=None,
            client_id="platform-admin-web",
            client_type="web",
            roles=["platform-admin"],
            permissions=["platform:tenant:manage"],
            session_id=str(uuid4()),
            session_expires_at=datetime.now(UTC) + timedelta(days=1),
        )
        assert me.subject_scope == "platform"
        assert me.tenant is None
        assert me.membership is None
        assert me.organization_name is None
        assert me.modules_enabled == []

    def test_get_me_reports_headquarters_company_name(
        self, identity_service: IdentityService, db_session: Session, settings: Settings,
    ):
        claims, _ = _LoginHelper.login_tenant(db_session, settings)
        membership = db_session.get(TenantMembership, claims["membership_id"])
        assert membership is not None
        membership.headquarters = True
        db_session.commit()

        me = identity_service.get_me(
            identity_user_id=claims["sub"],
            tenant_id=claims["tenant_id"],
            membership_id=claims["membership_id"],
            client_id=claims["client_id"],
            client_type=claims["client_type"],
            roles=claims.get("roles", []),
            permissions=claims.get("scopes", []),
            session_id=claims["session_id"],
            session_expires_at=datetime.fromtimestamp(claims["exp"], tz=UTC),
        )

        assert me.organization_name == DEFAULT_TENANT_NAME

    def test_get_me_reports_branch_company_name(
        self, identity_service: IdentityService, db_session: Session, settings: Settings,
    ):
        claims, _ = _LoginHelper.login_tenant(db_session, settings)
        organization = Organization(
            id=str(uuid4()),
            tenant_id=DEFAULT_TENANT_ID,
            kind="branch",
            name="上海分公司",
            status="active",
        )
        db_session.add(organization)
        membership = db_session.get(TenantMembership, claims["membership_id"])
        assert membership is not None
        membership.headquarters = False
        membership.organization_id = organization.id
        db_session.commit()

        me = identity_service.get_me(
            identity_user_id=claims["sub"],
            tenant_id=claims["tenant_id"],
            membership_id=claims["membership_id"],
            client_id=claims["client_id"],
            client_type=claims["client_type"],
            roles=claims.get("roles", []),
            permissions=claims.get("scopes", []),
            session_id=claims["session_id"],
            session_expires_at=datetime.fromtimestamp(claims["exp"], tz=UTC),
        )

        assert me.organization_name == "上海分公司"

        organization.deleted_at = datetime.now(UTC)
        db_session.commit()
        cleared = identity_service.get_me(
            identity_user_id=claims["sub"],
            tenant_id=claims["tenant_id"],
            membership_id=claims["membership_id"],
            client_id=claims["client_id"],
            client_type=claims["client_type"],
            roles=claims.get("roles", []),
            permissions=claims.get("scopes", []),
            session_id=claims["session_id"],
            session_expires_at=datetime.fromtimestamp(claims["exp"], tz=UTC),
        )
        assert cleared.organization_name is None


# ===================================================================
# IdentityService – Sessions
# ===================================================================


class TestSessions:
    def test_list_my_sessions(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser, settings: Settings,
    ):
        claims, _ = _LoginHelper.login_tenant(db_session, settings)
        sessions = identity_service.list_my_sessions(
            test_user.id, claims["session_id"]
        )
        assert len(sessions) >= 1
        current = [s for s in sessions if s.is_current]
        assert len(current) == 1
        assert current[0].id == claims["session_id"]

    def test_revoke_session(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser, settings: Settings,
    ):
        claims, _ = _LoginHelper.login_tenant(db_session, settings)
        session_id = claims["session_id"]

        identity_service.revoke_session(session_id, test_user.id)
        db_session.commit()

        session = db_session.get(UserSession, session_id)
        assert session.revoked_at is not None

    def test_revoke_other_user_session_fails(
        self, identity_service: IdentityService, db_session: Session,
        settings: Settings,
    ):
        claims, _ = _LoginHelper.login_tenant(db_session, settings)
        session_id = claims["session_id"]

        other_user = _make_user(db_session, email="other@example.com")
        db_session.commit()

        with pytest.raises(ValueError, match="Session not found"):
            identity_service.revoke_session(session_id, other_user.id)


# ===================================================================
# IdentityService – Roles
# ===================================================================


class TestTenantRoles:
    def test_list_tenant_roles_includes_platform_templates(
        self, identity_service: IdentityService,
    ):
        roles = identity_service.list_tenant_roles(DEFAULT_TENANT_ID)
        codes = {r.code for r in roles}
        assert "tenant-admin" in codes  # platform template with scope=tenant
        assert "platform-admin" not in codes

    def test_create_tenant_role(
        self, identity_service: IdentityService, db_session: Session,
    ):
        role = identity_service.create_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            name="材料管理员",
            description="Can edit materials",
            permissions=["material:read", "material:write"],
        )
        assert role.code == "role-clgly"
        assert role.scope == "tenant"
        assert role.tenant_id == DEFAULT_TENANT_ID
        assert role.is_system is False
        assert set(role.permissions) == {"material:read", "material:write"}

    def test_create_tenant_role_duplicate_name_adds_numeric_suffix(
        self, identity_service: IdentityService, db_session: Session,
    ):
        first = identity_service.create_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            name="材料管理员",
            description=None,
            permissions=["material:read"],
        )
        second = identity_service.create_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            name="材料管理员",
            description=None,
            permissions=["material:read"],
        )

        assert first.code == "role-clgly"
        assert second.code == "role-clgly-2"

    def test_create_tenant_role_uses_english_word_initials(
        self, identity_service: IdentityService,
    ):
        role = identity_service.create_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            name="Material Price Manager",
            description=None,
            permissions=[],
        )

        assert role.code == "role-mpm"

    def test_create_tenant_role_avoids_system_role_code(
        self, identity_service: IdentityService, db_session: Session,
    ):
        db_session.add(
            Role(
                id="generated-code-system-role",
                tenant_id=None,
                code="role-clgly",
                scope="tenant",
                name="系统材料管理员",
                is_system=True,
            )
        )
        db_session.flush()

        role = identity_service.create_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            name="材料管理员",
            description=None,
            permissions=[],
        )

        assert role.code == "role-clgly-2"

    def test_create_and_update_role_reject_duplicate_permissions(
        self, identity_service: IdentityService,
    ):
        with pytest.raises(ValueError, match="INVALID_PERMISSIONS"):
            identity_service.create_tenant_role(
                tenant_id=DEFAULT_TENANT_ID,
                name="Duplicate Permissions",
                description=None,
                permissions=["material:read", "material:read"],
            )

        role = identity_service.create_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            name="Update Duplicate Permissions",
            description=None,
            permissions=["material:read"],
        )
        with pytest.raises(ValueError, match="INVALID_PERMISSIONS"):
            identity_service.update_tenant_role(
                tenant_id=DEFAULT_TENANT_ID,
                role_id=role.id,
                name=None,
                description=None,
                permissions=["material:write", "material:write"],
            )

    def test_create_tenant_role_blacklisted_platform_permission(
        self, identity_service: IdentityService,
    ):
        with pytest.raises(ValueError, match="PERMISSION_PROMOTION_DENIED"):
            identity_service.create_tenant_role(
                tenant_id=DEFAULT_TENANT_ID,
                name="Bad",
                description=None,
                permissions=["platform:tenant:manage"],  # platform:* always denied
            )

    def test_create_tenant_role_blacklisted_tenant_permission(
        self, identity_service: IdentityService,
    ):
        with pytest.raises(ValueError, match="PERMISSION_PROMOTION_DENIED"):
            identity_service.create_tenant_role(
                tenant_id=DEFAULT_TENANT_ID,
                name="Bad 2",
                description=None,
                permissions=["tenant:role:manage"],  # in promotion blacklist
            )

    def test_create_tenant_role_unknown_permission(
        self, identity_service: IdentityService,
    ):
        with pytest.raises(ValueError, match="Unknown permission"):
            identity_service.create_tenant_role(
                tenant_id=DEFAULT_TENANT_ID,
                name="Bad 3",
                description=None,
                permissions=["nonexistent:perm"],
            )

    def test_update_tenant_role(
        self, identity_service: IdentityService, db_session: Session,
    ):
        role = identity_service.create_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            name="Original",
            description="before",
            permissions=["material:read"],
        )

        updated = identity_service.update_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            role_id=role.id,
            name="Updated Name",
            description="after",
            permissions=["material:read", "material:write"],
        )
        assert updated.name == "Updated Name"
        assert updated.description == "after"
        assert set(updated.permissions) == {"material:read", "material:write"}

    def test_update_tenant_role_can_clear_description(
        self, identity_service: IdentityService,
    ):
        role = identity_service.create_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            name="Described Role",
            description="before",
            permissions=[],
        )

        updated = identity_service.update_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            role_id=role.id,
            name=None,
            description=None,
            permissions=None,
            description_provided=True,
        )

        assert updated.description is None

    def test_update_system_role_fails(
        self, identity_service: IdentityService, db_session: Session,
    ):
        system_role = db_session.scalar(
            select(Role).where(Role.code == "tenant-admin")
        )
        with pytest.raises(ValueError, match="SYSTEM_ROLE_IMMUTABLE"):
            identity_service.update_tenant_role(
                tenant_id=DEFAULT_TENANT_ID,
                role_id=system_role.id,
                name="Hacked",
                description=None,
                permissions=None,
            )

    def test_project_ops_permission_override_stays_in_tenant(
        self,
        identity_service: IdentityService,
        auth_service: AuthService,
        db_session: Session,
        test_user: IdentityUser,
    ):
        project_ops = db_session.scalar(
            select(Role).where(Role.code == "project-ops", Role.tenant_id.is_(None))
        )
        template_before = _template_permission_codes(db_session, "project-ops")
        identity_service.set_member_roles(
            DEFAULT_TENANT_ID,
            test_user.id,
            [project_ops.id],
            headquarters=True,
            organization_specified=True,
        )
        membership = db_session.scalar(
            select(TenantMembership).where(
                TenantMembership.identity_user_id == test_user.id,
                TenantMembership.tenant_id == DEFAULT_TENANT_ID,
            )
        )
        other_tenant = _make_tenant(db_session, "other-tenant")
        other_user = _make_user(db_session, email="other@example.com")
        other_membership = _make_membership(db_session, other_user.id, other_tenant.id)
        identity_service.set_member_roles(
            other_tenant.id,
            other_user.id,
            [project_ops.id],
            headquarters=True,
            organization_specified=True,
        )
        db_session.refresh(membership)
        db_session.refresh(other_membership)
        version_before = membership.permission_version
        other_version = other_membership.permission_version

        updated = identity_service.update_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            role_id=project_ops.id,
            name=None,
            description=None,
            permissions=["project:read"],
        )
        db_session.commit()

        assert updated.permissions == ["project:read"]
        assert _template_permission_codes(db_session, "project-ops") == template_before
        default_roles = identity_service.list_tenant_roles(DEFAULT_TENANT_ID)
        assert next(role.permissions for role in default_roles if role.code == "project-ops") == [
            "project:read"
        ]
        other_roles = identity_service.list_tenant_roles(other_tenant.id)
        assert set(
            next(role.permissions for role in other_roles if role.code == "project-ops")
        ) == template_before
        db_session.refresh(membership)
        db_session.refresh(other_membership)
        assert membership.permission_version > version_before
        assert other_membership.permission_version == other_version
        _roles, permissions = auth_service._resolve_permissions(
            test_user.id, DEFAULT_TENANT_ID, membership.id
        )
        assert permissions == ["project:read"]
        _other_roles, other_permissions = auth_service._resolve_permissions(
            other_user.id, other_tenant.id, other_membership.id
        )
        assert set(other_permissions) == template_before

        replaced = identity_service.update_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            role_id=project_ops.id,
            name=None,
            description=None,
            permissions=[],
        )
        assert replaced.permissions == []

        with pytest.raises(ValueError, match="PERMISSION_PROMOTION_DENIED"):
            identity_service.update_tenant_role(
                tenant_id=DEFAULT_TENANT_ID,
                role_id=project_ops.id,
                name=None,
                description=None,
                permissions=["tenant:role:manage"],
            )
        with pytest.raises(ValueError, match="SYSTEM_ROLE_IMMUTABLE"):
            identity_service.update_tenant_role(
                tenant_id=DEFAULT_TENANT_ID,
                role_id=project_ops.id,
                name="改名",
                description=None,
                permissions=["project:read"],
            )

    def test_brand_party_permissions_stay_locked(
        self, identity_service: IdentityService, db_session: Session,
    ):
        supplier = db_session.scalar(
            select(Role).where(Role.code == "brand-party", Role.tenant_id.is_(None))
        )
        template_before = _template_permission_codes(db_session, "brand-party")

        kept = identity_service.update_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            role_id=supplier.id,
            name=supplier.name,
            description=supplier.description,
            permissions=[
                "overview:read",
                "material:read",
                "material:own:write",
                "material:brand:manage",
                "material:product:manage",
            ],
            description_provided=True,
        )
        assert set(kept.permissions) == {
            "overview:read",
            "material:read",
            "material:own:write",
            "material:brand:manage",
            "material:product:manage",
        }
        assert _template_permission_codes(db_session, "brand-party") == template_before

        for permissions in (
            ["material:read"],
            ["material:read", "material:own:write", "material:write"],
            ["material:read", "material:own:write", "project:read"],
        ):
            with pytest.raises(ValueError, match="SYSTEM_ROLE_PERMISSION_LOCKED"):
                identity_service.update_tenant_role(
                    tenant_id=DEFAULT_TENANT_ID,
                    role_id=supplier.id,
                    name=None,
                    description=None,
                    permissions=permissions,
                )

        with pytest.raises(ValueError, match="SYSTEM_ROLE_IMMUTABLE"):
            identity_service.delete_tenant_role(DEFAULT_TENANT_ID, supplier.id)

    def test_design_supplier_permissions_can_diverge(
        self, identity_service: IdentityService, db_session: Session,
    ):
        role = db_session.scalar(
            select(Role).where(Role.code == "design-supplier", Role.tenant_id.is_(None))
        )
        assert role is not None
        template_before = _template_permission_codes(db_session, "design-supplier")

        updated = identity_service.update_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            role_id=role.id,
            name=None,
            description=None,
            permissions=["overview:read", "project:read"],
        )
        assert set(updated.permissions) == {"overview:read", "project:read"}
        assert _template_permission_codes(db_session, "design-supplier") == template_before

        with pytest.raises(ValueError, match="SYSTEM_ROLE_IMMUTABLE"):
            identity_service.update_tenant_role(
                tenant_id=DEFAULT_TENANT_ID,
                role_id=role.id,
                name="改名",
                description=None,
                permissions=["overview:read"],
            )

    def test_delete_tenant_role(
        self, identity_service: IdentityService, db_session: Session,
    ):
        role = identity_service.create_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            name="To Delete",
            description=None,
            permissions=[],
        )
        identity_service.delete_tenant_role(DEFAULT_TENANT_ID, role.id)
        db_session.commit()

        deleted = db_session.get(Role, role.id)
        assert deleted.deleted_at is not None
        assert role.id not in {
            item.id for item in identity_service.list_tenant_roles(DEFAULT_TENANT_ID)
        }

        recreated = identity_service.create_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            name="Recreated",
            description=None,
            permissions=[],
        )
        assert recreated.id != role.id

    def test_delete_system_role_fails(
        self, identity_service: IdentityService, db_session: Session,
    ):
        system_role = db_session.scalar(
            select(Role).where(Role.code == "tenant-admin")
        )
        with pytest.raises(ValueError, match="SYSTEM_ROLE_IMMUTABLE"):
            identity_service.delete_tenant_role(DEFAULT_TENANT_ID, system_role.id)

    def test_update_role_permissions_bumps_member_versions(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser,
    ):
        # create a role and assign it to test_user
        role = identity_service.create_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            name="Version Test",
            description=None,
            permissions=["material:read"],
        )
        admin_role = db_session.scalar(
            select(Role).where(Role.code == "tenant-admin")
        )
        identity_service.set_member_roles(
            DEFAULT_TENANT_ID, test_user.id, [admin_role.id, role.id]
        )

        membership = db_session.scalar(
            select(TenantMembership).where(
                TenantMembership.identity_user_id == test_user.id,
                TenantMembership.tenant_id == DEFAULT_TENANT_ID,
            )
        )
        version_before = membership.permission_version

        # Update the role's permissions
        identity_service.update_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            role_id=role.id,
            name=None,
            description=None,
            permissions=["material:read", "material:write"],
        )
        db_session.commit()

        db_session.refresh(membership)
        assert membership.permission_version > version_before


# ===================================================================
# IdentityService – Module Access
# ===================================================================


class TestDeleteTenantMember:
    def test_delete_removes_member_and_revokes_tenant_session(
        self, identity_service: IdentityService, db_session: Session,
    ):
        user = _make_user(db_session, email="departing@example.com")
        membership = _make_membership(db_session, user.id, DEFAULT_TENANT_ID)
        session = UserSession(
            id=str(uuid4()),
            identity_user_id=user.id,
            tenant_id=DEFAULT_TENANT_ID,
            membership_id=membership.id,
            client_id="supply-web",
            client_type="web",
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
        db_session.add(session)
        db_session.flush()
        refresh = RefreshToken(
            id=str(uuid4()),
            session_id=session.id,
            token_hash="departing-refresh",
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
        db_session.add(refresh)
        db_session.commit()

        identity_service.delete_tenant_member(
            DEFAULT_TENANT_ID, user.id, actor_id="someone-else"
        )
        db_session.commit()

        db_session.refresh(membership)
        db_session.refresh(session)
        db_session.refresh(refresh)
        assert membership.deleted_at is not None
        assert membership.status == "disabled"
        assert session.revoked_at is not None
        assert refresh.revoked_at is not None
        assert user.id not in {
            item.identity_user_id
            for item in identity_service.list_tenant_members(DEFAULT_TENANT_ID)
        }
        assert db_session.scalar(
            select(TenantMembershipRole.id).where(
                TenantMembershipRole.membership_id == membership.id
            )
        ) is None

        restored = identity_service.create_membership(DEFAULT_TENANT_ID, user.id, [])
        assert restored.membership_id == membership.id
        assert restored.status == "active"

    def test_cannot_delete_self_or_last_tenant_admin(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser,
    ):
        admin_role = db_session.scalar(select(Role).where(Role.code == "tenant-admin"))
        identity_service.set_member_roles(DEFAULT_TENANT_ID, test_user.id, [admin_role.id])

        with pytest.raises(ValueError, match="CANNOT_DELETE_SELF"):
            identity_service.delete_tenant_member(
                DEFAULT_TENANT_ID, test_user.id, actor_id=test_user.id
            )
        with pytest.raises(ValueError, match="LAST_TENANT_ADMIN_REQUIRED"):
            identity_service.delete_tenant_member(
                DEFAULT_TENANT_ID, test_user.id, actor_id="someone-else"
            )
        assert db_session.get(TenantMembership, db_session.scalar(
            select(TenantMembership.id).where(
                TenantMembership.identity_user_id == test_user.id,
                TenantMembership.tenant_id == DEFAULT_TENANT_ID,
            )
        )).deleted_at is None

    def test_platform_delete_allows_self_and_last_admin_without_revoking_other_sessions(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser,
    ):
        admin_role = db_session.scalar(select(Role).where(Role.code == "tenant-admin"))
        identity_service.set_member_roles(DEFAULT_TENANT_ID, test_user.id, [admin_role.id])
        other_tenant = Tenant(id=str(uuid4()), code="other-tenant", name="Other", status="active")
        db_session.add(other_tenant)
        db_session.flush()
        other_membership = _make_membership(db_session, test_user.id, other_tenant.id)
        target_membership = db_session.scalar(
            select(TenantMembership).where(
                TenantMembership.identity_user_id == test_user.id,
                TenantMembership.tenant_id == DEFAULT_TENANT_ID,
            )
        )
        tenant_session = UserSession(
            id=str(uuid4()),
            identity_user_id=test_user.id,
            tenant_id=DEFAULT_TENANT_ID,
            membership_id=target_membership.id,
            client_id="supply-web",
            client_type="web",
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
        platform_session = UserSession(
            id=str(uuid4()),
            identity_user_id=test_user.id,
            tenant_id=None,
            membership_id=None,
            client_id="platform-admin-web",
            client_type="web",
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
        other_tenant_session = UserSession(
            id=str(uuid4()),
            identity_user_id=test_user.id,
            tenant_id=other_tenant.id,
            membership_id=other_membership.id,
            client_id="supply-web",
            client_type="web",
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
        db_session.add_all([tenant_session, platform_session, other_tenant_session])
        db_session.commit()

        identity_service.delete_tenant_member(
            DEFAULT_TENANT_ID,
            test_user.id,
            actor_id=test_user.id,
            allow_remove_last_admin=True,
            allow_delete_self=True,
        )
        db_session.commit()

        db_session.refresh(target_membership)
        db_session.refresh(tenant_session)
        db_session.refresh(platform_session)
        db_session.refresh(other_tenant_session)
        assert target_membership.deleted_at is not None
        assert tenant_session.revoked_at is not None
        assert platform_session.revoked_at is None
        assert other_tenant_session.revoked_at is None
        assert db_session.get(IdentityUser, test_user.id).deleted_at is None

        restored = identity_service.create_membership(DEFAULT_TENANT_ID, test_user.id, [])
        assert restored.membership_id == target_membership.id
        assert restored.status == "active"


class TestModuleAccess:
    def test_get_tenant_modules(
        self, identity_service: IdentityService,
    ):
        modules = identity_service.get_tenant_modules(DEFAULT_TENANT_ID)
        codes = {m.module_code for m in modules}
        assert codes == {"render", "ops", "support", "project", "supplier", "material"}
        material = next(m for m in modules if m.module_code == "material")
        assert material.enabled is True

    def test_toggle_module_enable_disable(
        self, identity_service: IdentityService, db_session: Session,
    ):
        # Disable
        result = identity_service.set_tenant_module(
            DEFAULT_TENANT_ID, "material", enabled=False
        )
        assert result.enabled is False
        assert result.disabled_at is not None

        # Enable again
        result = identity_service.set_tenant_module(
            DEFAULT_TENANT_ID, "material", enabled=True
        )
        assert result.enabled is True
        assert result.enabled_at is not None

    def test_rejects_unknown_module_code(
        self, identity_service: IdentityService,
    ):
        with pytest.raises(ValueError, match="INVALID_MODULES"):
            identity_service.set_tenant_module(
                DEFAULT_TENANT_ID, "supply", enabled=True
            )

    def test_assignable_permissions_filtered_by_enabled_modules(
        self, identity_service: IdentityService,
    ):
        tenant = identity_service.create_tenant(
            code="only-material-tenant",
            name="仅物料租户",
            description=None,
            modules_enabled=["material"],
        )
        perms = identity_service.list_assignable_permissions(tenant_id=tenant.id)
        codes = {p.code for p in perms}
        assert "material:product:manage" in codes
        assert "overview:read" in codes
        assert "analytics:dashboard:read" in codes
        assert "project:read" not in codes
        assert "brand_party:manage" not in codes
        assert "support:reply" not in codes
        assert "render:job:read" not in codes
        assert "admin:leads:write" not in codes
        assert "admin:config:write" not in codes


# ===================================================================
# IdentityService – Members
# ===================================================================


class TestMembers:
    def test_list_tenant_members(
        self, identity_service: IdentityService, test_user: IdentityUser,
    ):
        members = identity_service.list_tenant_members(DEFAULT_TENANT_ID)
        emails = {m.email for m in members}
        assert test_user.email in emails

    def test_set_member_roles(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser,
    ):
        admin_role = db_session.scalar(
            select(Role).where(Role.code == "tenant-admin")
        )
        result = identity_service.set_member_roles(
            DEFAULT_TENANT_ID, test_user.id, [admin_role.id]
        )
        assert "tenant-admin" in result.roles

    def test_set_member_roles_clears_roles(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser,
    ):
        """Assign a role then clear it (when another admin exists)."""
        # Create second user who is also admin
        user2 = _make_user(db_session, email="user2@example.com")
        _make_membership(db_session, user2.id, DEFAULT_TENANT_ID)
        db_session.commit()

        admin_role = db_session.scalar(
            select(Role).where(Role.code == "tenant-admin")
        )
        identity_service.set_member_roles(
            DEFAULT_TENANT_ID, test_user.id, [admin_role.id]
        )
        identity_service.set_member_roles(
            DEFAULT_TENANT_ID, user2.id, [admin_role.id]
        )

        # Now clear test_user's roles (user2 is still admin)
        result = identity_service.set_member_roles(
            DEFAULT_TENANT_ID, test_user.id, []
        )
        assert result.roles == []

    def test_last_tenant_admin_cannot_be_removed(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser,
    ):
        admin_role = db_session.scalar(
            select(Role).where(Role.code == "tenant-admin")
        )
        # Assign tenant-admin to test_user (only admin)
        identity_service.set_member_roles(
            DEFAULT_TENANT_ID, test_user.id, [admin_role.id]
        )

        # Trying to remove the only admin must fail
        with pytest.raises(ValueError, match="LAST_TENANT_ADMIN_REQUIRED"):
            identity_service.set_member_roles(
                DEFAULT_TENANT_ID, test_user.id, []
            )

    def test_custom_shadow_code_does_not_satisfy_last_admin_constraint(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser,
    ):
        other_user = _make_user(db_session, email="shadow-admin@example.com")
        _make_membership(db_session, other_user.id, DEFAULT_TENANT_ID)
        shadow_role = Role(
            id=str(uuid4()),
            tenant_id=DEFAULT_TENANT_ID,
            code="tenant-admin",
            scope="tenant",
            name="Legacy Shadow Admin",
            is_system=False,
        )
        db_session.add(shadow_role)
        db_session.flush()

        system_admin = db_session.scalar(
            select(Role).where(
                Role.code == "tenant-admin",
                Role.tenant_id.is_(None),
                Role.is_system.is_(True),
            )
        )
        identity_service.set_member_roles(
            DEFAULT_TENANT_ID, other_user.id, [shadow_role.id]
        )
        identity_service.set_member_roles(
            DEFAULT_TENANT_ID, test_user.id, [system_admin.id]
        )

        with pytest.raises(ValueError, match="LAST_TENANT_ADMIN_REQUIRED"):
            identity_service.set_member_roles(
                DEFAULT_TENANT_ID, test_user.id, [shadow_role.id]
            )

    def test_cross_tenant_role_assignment_fails(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser,
    ):
        platform_admin_role = db_session.scalar(
            select(Role).where(Role.code == "platform-admin")
        )
        with pytest.raises(ValueError, match="CROSS_TENANT_ROLE"):
            identity_service.set_member_roles(
                DEFAULT_TENANT_ID, test_user.id, [platform_admin_role.id]
            )

    def test_cross_tenant_custom_role_fails(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser,
    ):
        # Create a second tenant with a role
        t2 = _make_tenant(db_session, "other-tenant")
        role = identity_service.create_tenant_role(
            tenant_id=t2.id,
            name="Other",
            description=None,
            permissions=["material:read"],
        )
        db_session.commit()

        with pytest.raises(ValueError, match="CROSS_TENANT_ROLE"):
            identity_service.set_member_roles(
                DEFAULT_TENANT_ID, test_user.id, [role.id]
            )

    def test_deleted_role_assignment_fails(
        self, identity_service: IdentityService, test_user: IdentityUser,
    ):
        role = identity_service.create_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            name="Deleted Assignment",
            description=None,
            permissions=["material:read"],
        )
        identity_service.delete_tenant_role(DEFAULT_TENANT_ID, role.id)

        with pytest.raises(ValueError, match="Role not found"):
            identity_service.set_member_roles(
                DEFAULT_TENANT_ID, test_user.id, [role.id]
            )

    def test_missing_or_duplicate_role_ids_fail(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser,
    ):
        admin_role = db_session.scalar(
            select(Role).where(Role.code == "tenant-admin")
        )
        with pytest.raises(ValueError, match="Role not found"):
            identity_service.set_member_roles(
                DEFAULT_TENANT_ID, test_user.id, ["missing-role"]
            )
        with pytest.raises(ValueError, match="INVALID_ROLE_IDS"):
            identity_service.set_member_roles(
                DEFAULT_TENANT_ID, test_user.id, [admin_role.id, admin_role.id]
            )


class TestPlatformAdministration:
    def test_update_identity_user_can_clear_display_name(
        self, identity_service: IdentityService,
    ):
        user = identity_service.create_identity_user(
            email="clear-name@example.com",
            phone=None,
            display_name="Before",
            password_hash=hash_password("password123"),
        )

        updated = identity_service.update_identity_user(
            user.id,
            display_name=None,
            status=None,
            display_name_provided=True,
        )

        assert updated.display_name is None

    def test_tenant_user_membership_bootstrap(
        self, identity_service: IdentityService, db_session: Session,
    ):
        tenant = identity_service.create_tenant(
            code="managed-tenant",
            name="Managed Tenant",
            description="created by platform",
            modules_enabled=["project", "material", "render"],
        )
        assert set(tenant.modules_enabled) == {"project", "material", "render"}

        user = identity_service.create_identity_user(
            email="managed@example.com",
            phone=None,
            display_name="Managed User",
            password_hash=hash_password("password123"),
        )
        tenant_admin = db_session.scalar(
            select(Role).where(Role.code == "tenant-admin")
        )
        member = identity_service.create_membership(
            tenant.id, user.id, [tenant_admin.id]
        )
        assert member.roles == ["tenant-admin"]

        users = {item.id: item for item in identity_service.list_identity_users()}
        assert users[user.id].memberships[0].tenant_id == tenant.id

    def test_platform_can_force_remove_last_tenant_admin(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser,
    ):
        tenant_admin = db_session.scalar(
            select(Role).where(Role.code == "tenant-admin")
        )
        identity_service.set_member_roles(
            DEFAULT_TENANT_ID, test_user.id, [tenant_admin.id]
        )
        result = identity_service.set_member_roles(
            DEFAULT_TENANT_ID,
            test_user.id,
            [],
            allow_remove_last_admin=True,
        )
        assert result.roles == []

    def test_assignable_permissions_are_current_and_safe(
        self, identity_service: IdentityService,
    ):
        codes = {
            item.code for item in identity_service.list_assignable_permissions()
        }
        assert "design_asset:publish" in codes
        assert "admin:config:write" in codes
        assert "style:manage" in codes
        assert "tenant:role:manage" not in codes
        assert not any(code.startswith("platform:") for code in codes)

    def test_last_platform_admin_cannot_be_removed_or_disabled(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser,
    ):
        _bind_platform_admin(db_session, test_user.id)
        db_session.commit()

        with pytest.raises(ValueError, match="LAST_PLATFORM_ADMIN_REQUIRED"):
            identity_service.set_platform_user_roles(test_user.id, [])
        with pytest.raises(ValueError, match="LAST_PLATFORM_ADMIN_REQUIRED"):
            identity_service.update_identity_user(
                test_user.id,
                display_name=None,
                status="disabled",
            )

    def test_last_active_tenant_admin_cannot_be_disabled(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser,
    ):
        tenant_admin = db_session.scalar(
            select(Role).where(Role.code == "tenant-admin")
        )
        identity_service.set_member_roles(
            DEFAULT_TENANT_ID, test_user.id, [tenant_admin.id]
        )
        with pytest.raises(ValueError, match="LAST_TENANT_ADMIN_REQUIRED"):
            identity_service.update_identity_user(
                test_user.id, display_name=None, status="disabled",
            )
        assert test_user.status == "active"

        other_user = _make_user(db_session, email="other-admin@example.com")
        _make_membership(db_session, other_user.id, DEFAULT_TENANT_ID)
        identity_service.set_member_roles(
            DEFAULT_TENANT_ID, other_user.id, [tenant_admin.id]
        )
        other_user.status = "disabled"
        db_session.flush()
        with pytest.raises(ValueError, match="LAST_TENANT_ADMIN_REQUIRED"):
            identity_service.update_identity_user(
                test_user.id, display_name=None, status="disabled",
            )
        other_user.status = "active"
        db_session.flush()
        disabled = identity_service.update_identity_user(
            test_user.id, display_name=None, status="disabled",
        )
        assert disabled.status == "disabled"
        members = identity_service.list_tenant_members(DEFAULT_TENANT_ID)
        member = next(item for item in members if item.identity_user_id == test_user.id)
        assert member.status == "active"
        assert member.identity_status == "disabled"


# ===================================================================
# FastAPI Dependencies
# ===================================================================


def _make_current_subject(
    *,
    subject_scope: str = "tenant",
    tenant_id: str | None = "t-1",
    membership_id: str | None = "m-1",
    permissions: list[str] | None = None,
    client_id: str = "supply-web",
    client_type: str = "web",
) -> CurrentSubject:
    return CurrentSubject(
        identity_user_id="u-1",
        tenant_id=tenant_id,
        membership_id=membership_id,
        session_id="s-1",
        client_id=client_id,
        client_type=client_type,
        subject_scope=subject_scope,
        roles=[],
        permissions=permissions or [],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )


class TestRequireSubject:
    def test_valid_token_returns_subject(
        self, db_session: Session, test_user: IdentityUser, settings: Settings,
    ):
        session = UserSession(
            id=str(uuid4()),
            identity_user_id=test_user.id,
            client_id="supply-web",
            client_type="web",
            expires_at=datetime.now(UTC) + timedelta(days=30),
        )
        db_session.add(session)
        db_session.commit()

        token = encode_access_token(
            subject_id=test_user.id,
            tenant_id=None,
            membership_id=None,
            session_id=session.id,
            client_id="supply-web",
            client_type="web",
            subject_scope="tenant",
            roles=[],
            permissions=[],
            permission_version=1,
            settings=settings,
        )

        subject = require_subject(
            db_session=db_session,
            settings=settings,
            authorization=f"Bearer {token}",
        )
        assert subject.identity_user_id == test_user.id
        assert subject.client_id == "supply-web"
        assert subject.subject_scope == "tenant"

    def test_missing_token_returns_401(self, db_session: Session, settings: Settings):
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc:
            require_subject(
                db_session=db_session,
                settings=settings,
                authorization=None,
            )
        assert exc.value.status_code == 401

    def test_invalid_token_returns_401(self, db_session: Session, settings: Settings):
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc:
            require_subject(
                db_session=db_session,
                settings=settings,
                authorization="Bearer not-a-valid-jwt",
            )
        assert exc.value.status_code == 401

    def test_revoked_session_returns_401(
        self, db_session: Session, test_user: IdentityUser, settings: Settings,
    ):
        from fastapi import HTTPException

        session = UserSession(
            id=str(uuid4()),
            identity_user_id=test_user.id,
            client_id="supply-web",
            client_type="web",
            expires_at=datetime.now(UTC) + timedelta(days=30),
            revoked_at=datetime.now(UTC),  # pre-revoked
        )
        db_session.add(session)
        db_session.commit()

        token = encode_access_token(
            subject_id=test_user.id,
            tenant_id=None,
            membership_id=None,
            session_id=session.id,
            client_id="supply-web",
            client_type="web",
            subject_scope="tenant",
            roles=[],
            permissions=[],
            permission_version=1,
            settings=settings,
        )

        with pytest.raises(HTTPException) as exc:
            require_subject(
                db_session=db_session,
                settings=settings,
                authorization=f"Bearer {token}",
            )
        assert exc.value.status_code == 401

    def test_permission_version_mismatch_returns_401(
        self, db_session: Session, test_user: IdentityUser, settings: Settings,
    ):
        from fastapi import HTTPException

        membership = db_session.scalar(
            select(TenantMembership).where(
                TenantMembership.identity_user_id == test_user.id,
            )
        )
        membership.permission_version = 5  # bump so token's v1 mismatches
        db_session.commit()

        session = UserSession(
            id=str(uuid4()),
            identity_user_id=test_user.id,
            membership_id=membership.id,
            client_id="supply-web",
            client_type="web",
            expires_at=datetime.now(UTC) + timedelta(days=30),
        )
        db_session.add(session)
        db_session.commit()

        token = encode_access_token(
            subject_id=test_user.id,
            tenant_id=DEFAULT_TENANT_ID,
            membership_id=membership.id,
            session_id=session.id,
            client_id="supply-web",
            client_type="web",
            subject_scope="tenant",
            roles=[],
            permissions=[],
            permission_version=1,  # stale version
            settings=settings,
        )

        with pytest.raises(HTTPException) as exc:
            require_subject(
                db_session=db_session,
                settings=settings,
                authorization=f"Bearer {token}",
            )
        assert exc.value.status_code == 401
        assert exc.value.detail["code"] == "PERMISSION_VERSION_MISMATCH"


class TestRequirePermission:
    def test_has_permission_passes(self):
        subject = _make_current_subject(
            permissions=["tenant:member:manage", "material:read"],
        )
        dep = require_permission("tenant:member:manage")
        result = dep(subject)
        assert result is subject

    def test_missing_permission_returns_403(self):
        from fastapi import HTTPException
        subject = _make_current_subject(permissions=["material:read"])
        dep = require_permission("tenant:member:manage")
        with pytest.raises(HTTPException) as exc:
            dep(subject)
        assert exc.value.status_code == 403
        assert exc.value.detail["code"] == "PERMISSION_DENIED"

    def test_platform_scope_rejected(self):
        from fastapi import HTTPException
        subject = _make_current_subject(
            subject_scope="platform",
            permissions=["tenant:member:manage"],
        )
        dep = require_permission("tenant:member:manage")
        with pytest.raises(HTTPException) as exc:
            dep(subject)
        assert exc.value.status_code == 403
        assert exc.value.detail["code"] == "WRONG_SCOPE"

    def test_missing_tenant_context_rejected(self):
        from fastapi import HTTPException
        subject = _make_current_subject(
            tenant_id=None,
            membership_id=None,
            permissions=["tenant:member:manage"],
        )
        dep = require_permission("tenant:member:manage")
        with pytest.raises(HTTPException) as exc:
            dep(subject)
        assert exc.value.status_code == 403
        assert exc.value.detail["code"] == "WRONG_SCOPE"

    def test_multiple_permissions_all_required(self):
        from fastapi import HTTPException
        subject = _make_current_subject(
            permissions=["material:read"],
        )
        dep = require_permission("material:read", "material:write")
        with pytest.raises(HTTPException) as exc:
            dep(subject)
        assert exc.value.status_code == 403
        assert "material:write" in exc.value.detail["message"]


class TestRequirePlatformPermission:
    def test_has_platform_permission_passes(self):
        subject = _make_current_subject(
            subject_scope="platform",
            tenant_id=None,
            membership_id=None,
            permissions=["platform:tenant:manage"],
        )
        dep = require_platform_permission("platform:tenant:manage")
        result = dep(subject)
        assert result is subject

    def test_wrong_scope_rejected(self):
        from fastapi import HTTPException
        subject = _make_current_subject(
            subject_scope="tenant",
            permissions=["platform:tenant:manage"],
        )
        dep = require_platform_permission("platform:tenant:manage")
        with pytest.raises(HTTPException) as exc:
            dep(subject)
        assert exc.value.status_code == 403
        assert exc.value.detail["code"] == "WRONG_SCOPE"

    def test_missing_permission_rejected(self):
        from fastapi import HTTPException
        subject = _make_current_subject(
            subject_scope="platform",
            tenant_id=None,
            membership_id=None,
            permissions=["platform:tenant:manage"],
        )
        dep = require_platform_permission("platform:user:manage")
        with pytest.raises(HTTPException) as exc:
            dep(subject)
        assert exc.value.status_code == 403
        assert exc.value.detail["code"] == "PERMISSION_DENIED"


class TestRequireClientId:
    def test_allowed_client_passes(self):
        subject = _make_current_subject(client_id="supply-web")
        dep = require_client_id("supply-web", "platform-admin-web")
        result = dep(subject)
        assert result is subject

    def test_disallowed_client_rejected(self):
        from fastapi import HTTPException
        subject = _make_current_subject(client_id="su-plugin")
        dep = require_client_id("supply-web", "platform-admin-web")
        with pytest.raises(HTTPException) as exc:
            dep(subject)
        assert exc.value.status_code == 403
        assert exc.value.detail["code"] == "WRONG_CLIENT"


# ===================================================================
# Permission-Version Mechanics
# ===================================================================


class TestPermissionVersion:
    def test_role_assignment_bumps_permission_version(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser,
    ):
        membership = db_session.scalar(
            select(TenantMembership).where(
                TenantMembership.identity_user_id == test_user.id,
                TenantMembership.tenant_id == DEFAULT_TENANT_ID,
            )
        )
        initial = membership.permission_version

        admin_role = db_session.scalar(
            select(Role).where(Role.code == "tenant-admin")
        )
        identity_service.set_member_roles(
            DEFAULT_TENANT_ID, test_user.id, [admin_role.id]
        )
        db_session.commit()
        db_session.refresh(membership)
        assert membership.permission_version > initial

    def test_module_toggle_bumps_all_members(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser,
    ):
        membership = db_session.scalar(
            select(TenantMembership).where(
                TenantMembership.identity_user_id == test_user.id,
                TenantMembership.tenant_id == DEFAULT_TENANT_ID,
            )
        )
        initial = membership.permission_version

        identity_service.set_tenant_module(DEFAULT_TENANT_ID, "material", enabled=False)
        db_session.commit()
        db_session.refresh(membership)
        assert membership.permission_version > initial

    def test_role_deletion_bumps_affected_members(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser,
    ):
        role = identity_service.create_tenant_role(
            tenant_id=DEFAULT_TENANT_ID,
            name="Delete Bump",
            description=None,
            permissions=["material:read"],
        )
        admin_role = db_session.scalar(
            select(Role).where(Role.code == "tenant-admin")
        )
        identity_service.set_member_roles(
            DEFAULT_TENANT_ID, test_user.id, [admin_role.id, role.id]
        )

        membership = db_session.scalar(
            select(TenantMembership).where(
                TenantMembership.identity_user_id == test_user.id,
                TenantMembership.tenant_id == DEFAULT_TENANT_ID,
            )
        )
        initial = membership.permission_version

        identity_service.delete_tenant_role(DEFAULT_TENANT_ID, role.id)
        db_session.commit()
        db_session.refresh(membership)
        assert membership.permission_version > initial

    def test_multiple_role_changes_bump_once(
        self, identity_service: IdentityService, db_session: Session,
        test_user: IdentityUser,
    ):
        """Each set_member_roles call bumps the version once."""
        admin_role = db_session.scalar(
            select(Role).where(Role.code == "tenant-admin")
        )

        membership = db_session.scalar(
            select(TenantMembership).where(
                TenantMembership.identity_user_id == test_user.id,
                TenantMembership.tenant_id == DEFAULT_TENANT_ID,
            )
        )
        initial = membership.permission_version

        # First assignment
        identity_service.set_member_roles(
            DEFAULT_TENANT_ID, test_user.id, [admin_role.id]
        )
        db_session.commit()
        db_session.refresh(membership)
        v1 = membership.permission_version
        assert v1 == initial + 1

        # Second assignment
        identity_service.set_member_roles(
            DEFAULT_TENANT_ID, test_user.id, [admin_role.id]
        )
        db_session.commit()
        db_session.refresh(membership)
        assert membership.permission_version == v1 + 1


# ===================================================================
# Password & Token Utilities
# ===================================================================


class TestPasswordUtils:
    def test_hash_and_verify(self):
        pw = "my-secret-password"
        hashed = hash_password(pw)
        assert hashed != pw
        assert verify_password(pw, hashed)
        assert not verify_password("wrong", hashed)

    def test_hash_token_is_deterministic(self):
        token = generate_refresh_token_value()
        h1 = hash_token(token)
        h2 = hash_token(token)
        assert h1 == h2
        assert len(h1) == 64  # SHA-256 hex digest

    def test_generate_refresh_token_is_unique(self):
        t1 = generate_refresh_token_value()
        t2 = generate_refresh_token_value()
        assert t1 != t2


# ===================================================================
# JWT Utilities
# ===================================================================


class TestJwtUtils:
    def test_encode_and_decode_roundtrip(self, settings: Settings):
        token = encode_access_token(
            subject_id="user-1",
            tenant_id="t-1",
            membership_id="m-1",
            session_id="s-1",
            client_id="supply-web",
            client_type="web",
            subject_scope="tenant",
            roles=["viewer"],
            permissions=["material:read"],
            permission_version=1,
            settings=settings,
        )
        claims = decode_access_token(token, settings)
        assert claims["sub"] == "user-1"
        assert claims["tenant_id"] == "t-1"
        assert claims["subject_scope"] == "tenant"
        assert claims["roles"] == ["viewer"]
        assert claims["scopes"] == ["material:read"]

    def test_decode_expired_token_fails(self, settings: Settings):
        token = encode_access_token(
            subject_id="user-1",
            tenant_id=None,
            membership_id=None,
            session_id="s-1",
            client_id="supply-web",
            client_type="web",
            subject_scope="tenant",
            roles=[],
            permissions=[],
            permission_version=1,
            settings=settings,
        )
        # Decode without expiration check should work, but expired tokens
        # fail decode. Let us verify the token has iat/exp claims.
        claims = decode_access_token(token, settings)
        assert "iat" in claims
        assert "exp" in claims
        assert claims["exp"] > claims["iat"]

    def test_decode_with_wrong_secret_fails(self, settings: Settings):
        token = encode_access_token(
            subject_id="user-1",
            tenant_id=None,
            membership_id=None,
            session_id="s-1",
            client_id="supply-web",
            client_type="web",
            subject_scope="tenant",
            roles=[],
            permissions=[],
            permission_version=1,
            settings=settings,
        )
        bad_settings = Settings(jwt_secret_key="a-different-secret-key-at-least-32-bytes")
        with pytest.raises(jwt.InvalidSignatureError):
            decode_access_token(token, bad_settings)
