from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.domains.identity.base import _AuditedBase
from app.domains.identity.models import (
    IdentityAuditEvent,
    IdentityUser,
    Permission,
    RefreshToken,
    Role,
    RolePermission,
    Tenant,
    TenantMembership,
    TenantMembershipRole,
    UserSession,
)

ALL_IDENTITY_TABLES = [
    "identity_users",
    "tenants",
    "tenant_memberships",
    "tenant_module_access",
    "app_clients",
    "roles",
    "permissions",
    "role_permissions",
    "tenant_membership_roles",
    "user_sessions",
    "refresh_tokens",
    "identity_audit_events",
]


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    _AuditedBase.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    with session_factory() as session:
        yield session


class TestMetadata:
    def test_all_12_tables_exist(self, db_session: Session):
        tables = set(_AuditedBase.metadata.tables.keys())
        for table_name in ALL_IDENTITY_TABLES:
            assert table_name in tables, f"Table {table_name} not found in metadata"


class TestIdentityUser:
    def test_create_minimal(self, db_session: Session):
        user = IdentityUser(id="u1", email="a@b.com", password_hash="hash")
        db_session.add(user)
        db_session.commit()
        assert user.status == "active"
        assert user.platform_permission_version == 1
        assert user.mfa_enabled is False

    def test_email_unique(self, db_session: Session):
        db_session.add(IdentityUser(id="u2", email="dup@b.com", password_hash="h1"))
        db_session.commit()
        db_session.add(IdentityUser(id="u3", email="dup@b.com", password_hash="h2"))
        with pytest.raises(IntegrityError):
            db_session.commit()


class TestTenant:
    def test_create_minimal(self, db_session: Session):
        tenant = Tenant(id="t1", code="demo", name="Demo Tenant")
        db_session.add(tenant)
        db_session.commit()
        assert tenant.status == "active"

    def test_code_unique(self, db_session: Session):
        db_session.add(Tenant(id="t2", code="uniq", name="T1"))
        db_session.commit()
        db_session.add(Tenant(id="t3", code="uniq", name="T2"))
        with pytest.raises(IntegrityError):
            db_session.commit()


class TestTenantMembership:
    def test_create(self, db_session: Session):
        db_session.add(IdentityUser(id="u4", email="m@b.com", password_hash="h"))
        db_session.add(Tenant(id="t4", code="t4", name="T4"))
        db_session.commit()
        m = TenantMembership(
            id="m1", identity_user_id="u4", tenant_id="t4", status="active"
        )
        db_session.add(m)
        db_session.commit()
        assert m.permission_version == 1
        assert m.joined_at is not None

    def test_user_tenant_unique(self, db_session: Session):
        db_session.add(IdentityUser(id="u5", email="u5@b.com", password_hash="h"))
        db_session.add(Tenant(id="t5", code="t5", name="T5"))
        db_session.commit()
        db_session.add(
            TenantMembership(
                id="m2", identity_user_id="u5", tenant_id="t5", status="active"
            )
        )
        db_session.commit()
        db_session.add(
            TenantMembership(
                id="m3", identity_user_id="u5", tenant_id="t5", status="active"
            )
        )
        with pytest.raises(IntegrityError):
            db_session.commit()


class TestRoles:
    def test_create_platform_role(self, db_session: Session):
        role = Role(
            id="r1", tenant_id=None, code="platform-admin",
            scope="platform", name="Platform Admin", is_system=True,
        )
        db_session.add(role)
        db_session.commit()
        assert role.tenant_id is None
        assert role.scope == "platform"
        assert role.is_system is True

    def test_create_tenant_role(self, db_session: Session):
        db_session.add(Tenant(id="t6", code="t6", name="T6"))
        db_session.commit()
        role = Role(
            id="r2", tenant_id="t6", code="material-admin",
            scope="tenant", name="Material Admin", is_system=False,
        )
        db_session.add(role)
        db_session.commit()
        assert role.tenant_id == "t6"
        assert role.scope == "tenant"


class TestPermission:
    def test_code_unique(self, db_session: Session):
        db_session.add(Permission(id="p1", code="material:write", scope="tenant"))
        db_session.commit()
        db_session.add(Permission(id="p2", code="material:write", scope="tenant"))
        with pytest.raises(IntegrityError):
            db_session.commit()


class TestRolePermission:
    def test_unique_pair(self, db_session: Session):
        db_session.add(Role(id="r3", code="r3", scope="tenant", name="R3"))
        db_session.add(Permission(id="p3", code="p3", scope="tenant"))
        db_session.commit()
        db_session.add(RolePermission(id="rp1", role_id="r3", permission_id="p3"))
        db_session.commit()
        db_session.add(RolePermission(id="rp2", role_id="r3", permission_id="p3"))
        with pytest.raises(IntegrityError):
            db_session.commit()


class TestTenantMembershipRole:
    def test_unique_pair(self, db_session: Session):
        db_session.add(IdentityUser(id="u6", email="u6@b.com", password_hash="h"))
        db_session.add(Tenant(id="t7", code="t7", name="T7"))
        db_session.add(Role(id="r4", code="r4", scope="tenant", name="R4"))
        db_session.commit()
        db_session.add(
            TenantMembership(
                id="m4", identity_user_id="u6", tenant_id="t7", status="active",
            )
        )
        db_session.commit()
        db_session.add(
            TenantMembershipRole(id="mr1", membership_id="m4", role_id="r4")
        )
        db_session.commit()
        db_session.add(
            TenantMembershipRole(id="mr2", membership_id="m4", role_id="r4")
        )
        with pytest.raises(IntegrityError):
            db_session.commit()


class TestUserSession:
    def test_create(self, db_session: Session):
        db_session.add(IdentityUser(id="u7", email="u7@b.com", password_hash="h"))
        db_session.commit()
        session = UserSession(
            id="s1",
            identity_user_id="u7",
            client_id="supply-web",
            client_type="web",
            expires_at=datetime(2027, 1, 1, tzinfo=UTC),
        )
        db_session.add(session)
        db_session.commit()
        assert session.tenant_id is None
        assert session.revoked_at is None


class TestRefreshToken:
    def test_create(self, db_session: Session):
        db_session.add(IdentityUser(id="u8", email="u8@b.com", password_hash="h"))
        db_session.commit()
        session = UserSession(
            id="s2",
            identity_user_id="u8",
            client_id="supply-web",
            client_type="web",
            expires_at=datetime(2027, 1, 1, tzinfo=UTC),
        )
        db_session.add(session)
        db_session.commit()
        rt = RefreshToken(
            id="rt1",
            session_id="s2",
            token_hash="abc123",
            expires_at=datetime(2027, 2, 1, tzinfo=UTC),
        )
        db_session.add(rt)
        db_session.commit()
        assert rt.used_at is None
        assert rt.revoked_at is None

    def test_token_hash_unique(self, db_session: Session):
        db_session.add(IdentityUser(id="u9", email="u9@b.com", password_hash="h"))
        db_session.commit()
        s = UserSession(
            id="s3", identity_user_id="u9", client_id="supply-web",
            client_type="web",
            expires_at=datetime(2027, 1, 1, tzinfo=UTC),
        )
        db_session.add(s)
        db_session.commit()
        db_session.add(
            RefreshToken(
                id="rt2", session_id="s3", token_hash="same",
                expires_at=datetime(2027, 1, 1, tzinfo=UTC),
            )
        )
        db_session.commit()
        db_session.add(
            RefreshToken(
                id="rt3", session_id="s3", token_hash="same",
                expires_at=datetime(2027, 1, 1, tzinfo=UTC),
            )
        )
        with pytest.raises(IntegrityError):
            db_session.commit()


class TestIdentityAuditEvent:
    def test_create_minimal(self, db_session: Session):
        db_session.add(IdentityUser(id="u10", email="u10@b.com", password_hash="h"))
        db_session.commit()
        event = IdentityAuditEvent(
            id="ae1",
            subject_scope="platform",
            identity_user_id="u10",
            client_id="platform-admin-web",
            client_type="web",
            action="login",
            result="success",
            trace_id="trace-1",
        )
        db_session.add(event)
        db_session.commit()
        assert event.error_code is None
