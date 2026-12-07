"""Route coverage for tenant isolation and platform IAM administration."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.auth_service import verify_password
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import (
    IdentityAuditEvent,
    IdentityUser,
    PlatformUserRole,
    RefreshToken,
    Role,
    Tenant,
    TenantMembership,
    TenantModuleAccess,
    UserSession,
)
from app.domains.identity.modules import TENANT_MODULE_CODES
from app.domains.identity.seed import seed_identity
from app.main import app


def _subject(*, scope: str, tenant_id: str | None = None) -> CurrentSubject:
    is_platform = scope == "platform"
    return CurrentSubject(
        identity_user_id="route-test-user",
        tenant_id=tenant_id,
        membership_id=None if is_platform else "route-test-membership",
        session_id="route-test-session",
        client_id="platform-admin-web" if is_platform else "supply-web",
        client_type="web",
        subject_scope=scope,
        roles=["platform-admin"] if is_platform else ["tenant-admin"],
        permissions=(
            [
                "platform:tenant:manage",
                "platform:module:manage",
                "platform:user:manage",
                "platform:membership:manage",
            ]
            if is_platform
            else [
                "tenant:role:manage",
                "tenant:member:manage",
                "tenant:invite",
            ]
        ),
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )


@pytest.fixture
def management_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    session_factory = sessionmaker(bind=engine)
    _AuditedBase.metadata.create_all(engine)
    with session_factory() as db:
        seed_identity(db, environment="test")
        tenant_a = Tenant(id="tenant-route-a", code="tenant-route-a", name="Tenant A")
        tenant_b = Tenant(id="tenant-route-b", code="tenant-route-b", name="Tenant B")
        db.add_all([tenant_a, tenant_b])
        db.flush()
        for mod in TENANT_MODULE_CODES:
            db.add(
                TenantModuleAccess(
                    id=f"tenant-route-a-{mod}",
                    tenant_id=tenant_a.id,
                    module_code=mod,
                    enabled=True,
                )
            )
        db.commit()

    current_subject = {"value": _subject(scope="tenant", tenant_id="tenant-route-a")}

    def override_session():
        with session_factory() as db:
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[require_subject] = lambda: current_subject["value"]
    client = TestClient(app)
    try:
        yield client, current_subject, session_factory
    finally:
        app.dependency_overrides.clear()


def test_tenant_role_and_member_routes_reject_cross_tenant_path(
    management_client,
):
    client, _, _ = management_client

    roles = client.get("/api/v1/identity/tenants/tenant-route-b/roles")
    members = client.get("/api/v1/identity/tenants/tenant-route-b/memberships")

    assert roles.status_code == 404
    assert members.status_code == 404


def test_platform_can_bootstrap_tenant_user_and_membership(management_client):
    client, current_subject, session_factory = management_client
    current_subject["value"] = _subject(scope="platform")

    tenant_response = client.post(
        "/api/v1/identity/tenants",
        json={
            "code": "platform-created",
            "name": "Platform Created",
            "modules_enabled": ["project", "material", "render"],
        },
    )
    assert tenant_response.status_code == 201
    tenant = tenant_response.json()
    assert set(tenant["modules_enabled"]) == {"project", "material", "render"}

    user_response = client.post(
        "/api/v1/identity/users",
        json={
            "email": "platform-created@example.com",
            "phone": "13800000002",
            "display_name": "Platform Created User",
            "password": "password123",
        },
    )
    assert user_response.status_code == 201
    user = user_response.json()

    role_response = client.get(f"/api/v1/identity/tenants/{tenant['id']}/roles")
    assert role_response.status_code == 200
    roles = role_response.json()["roles"]
    assert "platform-admin" not in {role["code"] for role in roles}
    tenant_admin_id = next(role["id"] for role in roles if role["code"] == "tenant-admin")

    membership_response = client.post(
        f"/api/v1/identity/tenants/{tenant['id']}/memberships",
        json={"identity_user_id": user["id"], "role_ids": [tenant_admin_id]},
    )
    assert membership_response.status_code == 201
    assert membership_response.json()["roles"] == ["tenant-admin"]

    clear_response = client.put(
        f"/api/v1/identity/tenants/{tenant['id']}/memberships/{user['id']}/roles",
        json={"role_ids": []},
    )
    assert clear_response.status_code == 200
    assert clear_response.json()["roles"] == []

    with session_factory() as db:
        actions = set(db.scalars(select(IdentityAuditEvent.action)).all())
    assert {
        "identity.tenant.create",
        "identity.user.create",
        "identity.membership.create",
        "identity.membership_roles.update",
    }.issubset(actions)


def test_tenant_permission_catalog_is_assignable_only(management_client):
    client, _, _ = management_client

    response = client.get("/api/v1/identity/tenants/tenant-route-a/permissions")

    assert response.status_code == 200
    permissions = response.json()["permissions"]
    codes = {item["code"] for item in permissions}
    assert "design_asset:publish" in codes
    assert "project:read" in codes
    assert "tenant:role:manage" not in codes
    project_permission = next(item for item in permissions if item["code"] == "project:read")
    assert project_permission["category"] == "project"
    assert project_permission["category_name"] == "项目管理"
    assert project_permission["category_order"] == 30


def test_platform_permission_catalog_reports_assignability_and_role_usage(
    management_client,
):
    client, current_subject, _ = management_client

    created_role = client.post(
        "/api/v1/identity/tenants/tenant-route-a/roles",
        json={"name": "算量查看者", "permissions": ["quantity:read"]},
    )
    assert created_role.status_code == 201

    current_subject["value"] = _subject(scope="platform")
    response = client.get("/api/v1/identity/permissions")

    assert response.status_code == 200
    catalog = {item["code"]: item for item in response.json()["permissions"]}
    assert catalog["quantity:ingest"]["assignable"] is True
    assert catalog["quantity:ingest"]["category"] == "project"
    assert catalog["quantity:ingest"]["category_name"] == "项目管理"
    assert "project-ops" in catalog["quantity:ingest"]["system_roles"]
    assert catalog["quantity:read"]["custom_role_count"] == 1
    assert catalog["tenant:role:manage"]["assignable"] is False
    assert catalog["platform:user:manage"]["assignable"] is False

    current_subject["value"] = _subject(scope="tenant", tenant_id="tenant-route-a")
    forbidden = client.get("/api/v1/identity/permissions")
    assert forbidden.status_code == 403


def test_tenant_role_creation_generates_code_and_validates_permissions(
    management_client,
):
    client, _, session_factory = management_client

    created = client.post(
        "/api/v1/identity/tenants/tenant-route-a/roles",
        json={
            "name": "项目查看者",
            "permissions": ["project:read"],
        },
    )
    duplicate_name = client.post(
        "/api/v1/identity/tenants/tenant-route-a/roles",
        json={"name": "项目查看者", "permissions": []},
    )
    client_supplied_code = client.post(
        "/api/v1/identity/tenants/tenant-route-a/roles",
        json={"code": "custom-code", "name": "无效请求", "permissions": []},
    )
    duplicate_permissions = client.post(
        "/api/v1/identity/tenants/tenant-route-a/roles",
        json={
            "name": "重复权限",
            "permissions": ["quantity:read", "quantity:read"],
        },
    )

    assert created.status_code == 201
    assert created.json()["roles"][0]["code"] == "role-xmckz"
    assert duplicate_name.status_code == 201
    assert duplicate_name.json()["roles"][0]["code"] == "role-xmckz-2"
    assert client_supplied_code.status_code == 422
    assert duplicate_permissions.status_code == 400
    assert duplicate_permissions.json()["detail"]["code"] == "INVALID_PERMISSIONS"
    with session_factory() as db:
        event = db.scalar(
            select(IdentityAuditEvent).where(IdentityAuditEvent.action == "identity.role.create")
        )
    assert event is not None


def test_tenant_role_description_can_be_cleared(management_client):
    client, _, _ = management_client
    created = client.post(
        "/api/v1/identity/tenants/tenant-route-a/roles",
        json={"name": "可清空描述", "description": "旧描述", "permissions": []},
    )
    role_id = created.json()["roles"][0]["id"]

    updated = client.patch(
        f"/api/v1/identity/tenants/tenant-route-a/roles/{role_id}",
        json={"description": None},
    )

    assert updated.status_code == 200
    assert updated.json()["roles"][0]["description"] is None


def test_identity_user_email_is_validated_server_side(management_client):
    client, current_subject, _ = management_client
    current_subject["value"] = _subject(scope="platform")

    response = client.post(
        "/api/v1/identity/users",
        json={"email": "not-an-email", "password": "password123"},
    )

    assert response.status_code == 422


def test_tenant_admin_can_create_user_in_current_tenant(management_client):
    client, _, session_factory = management_client
    roles_response = client.get("/api/v1/identity/tenants/tenant-route-a/roles")
    tenant_admin_id = next(
        role["id"] for role in roles_response.json()["roles"] if role["code"] == "tenant-admin"
    )

    response = client.post(
        "/api/v1/identity/tenants/tenant-route-a/users",
        json={
            "email": "tenant-user@example.com",
            "phone": "13800000003",
            "display_name": "Tenant User",
            "password": "password123",
            "role_ids": [tenant_admin_id],
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "tenant-user@example.com"
    assert body["phone"] == "13800000003"
    assert body["roles"] == ["tenant-admin"]

    members = client.get("/api/v1/identity/tenants/tenant-route-a/memberships")
    assert any(
        member["identity_user_id"] == body["identity_user_id"]
        for member in members.json()["members"]
    )
    with session_factory() as db:
        event = db.scalar(
            select(IdentityAuditEvent).where(
                IdentityAuditEvent.action == "identity.tenant_user.create"
            )
        )
    assert event is not None
    assert event.target_id == body["membership_id"]


def test_platform_can_create_phone_only_user(management_client):
    client, current_subject, _ = management_client
    current_subject["value"] = _subject(scope="platform")
    payload = {"phone": "13800000006", "password": "password123"}

    created = client.post("/api/v1/identity/users", json=payload)
    duplicate = client.post("/api/v1/identity/users", json=payload)
    missing_identifier = client.post(
        "/api/v1/identity/users", json={"password": "password123"},
    )
    legacy_username = client.post(
        "/api/v1/identity/users",
        json={"email": "new@example.com", "username": "legacy", "password": "password123"},
    )

    assert created.status_code == 201
    assert created.json()["email"] is None
    assert created.json()["phone"] == "13800000006"
    assert duplicate.status_code == 409
    assert missing_identifier.status_code == 422
    assert legacy_username.status_code == 422


def test_tenant_user_creation_rejects_cross_tenant_and_duplicates(
    management_client,
):
    client, _, _ = management_client
    payload = {
        "email": "duplicate@example.com",
        "password": "password123",
        "role_ids": [],
    }

    cross_tenant = client.post(
        "/api/v1/identity/tenants/tenant-route-b/users",
        json=payload,
    )
    first = client.post(
        "/api/v1/identity/tenants/tenant-route-a/users",
        json=payload,
    )
    duplicate = client.post(
        "/api/v1/identity/tenants/tenant-route-a/users",
        json=payload,
    )

    assert cross_tenant.status_code == 404
    assert first.status_code == 201
    assert first.json()["roles"] == []
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "IDENTITY_USER_EXISTS"


def test_tenant_user_creation_requires_invite_permission(management_client):
    client, current_subject, _ = management_client
    current_subject["value"].permissions.remove("tenant:invite")

    response = client.post(
        "/api/v1/identity/tenants/tenant-route-a/users",
        json={
            "email": "forbidden@example.com",
            "password": "password123",
            "role_ids": [],
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "PERMISSION_DENIED"


def test_tenant_admin_can_invite_existing_active_user_without_changing_identity(
    management_client,
):
    client, current_subject, session_factory = management_client
    current_subject["value"] = _subject(scope="platform")
    created = client.post(
        "/api/v1/identity/users",
        json={"email": "existing@example.com", "password": "password123"},
    )
    assert created.status_code == 201
    user_id = created.json()["id"]
    current_subject["value"] = _subject(scope="tenant", tenant_id="tenant-route-a")
    roles = client.get("/api/v1/identity/tenants/tenant-route-a/roles").json()["roles"]
    tenant_admin_id = next(role["id"] for role in roles if role["code"] == "tenant-admin")

    invited = client.post(
        "/api/v1/identity/tenants/tenant-route-a/memberships/invite",
        json={"email": "existing@example.com", "role_ids": [tenant_admin_id]},
    )
    assert invited.status_code == 201
    assert invited.json()["identity_user_id"] == user_id
    assert invited.json()["identity_status"] == "active"
    assert invited.json()["roles"] == ["tenant-admin"]
    duplicate = client.post(
        "/api/v1/identity/tenants/tenant-route-a/memberships/invite",
        json={"email": "existing@example.com"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "MEMBERSHIP_EXISTS"

    with session_factory() as db:
        assert db.get(IdentityUser, user_id).email == "existing@example.com"
        event = db.scalar(
            select(IdentityAuditEvent).where(
                IdentityAuditEvent.action == "identity.membership.invite"
            )
        )
        assert event is not None


def test_tenant_can_invite_phone_only_account(management_client):
    client, current_subject, _ = management_client
    current_subject["value"] = _subject(scope="platform")
    created = client.post(
        "/api/v1/identity/users",
        json={"phone": "13800000008", "password": "password123"},
    )
    assert created.status_code == 201
    current_subject["value"] = _subject(scope="tenant", tenant_id="tenant-route-a")

    invited = client.post(
        "/api/v1/identity/tenants/tenant-route-a/memberships/invite",
        json={"account": "13800000008"},
    )

    assert invited.status_code == 201
    assert invited.json()["identity_user_id"] == created.json()["id"]
    assert invited.json()["email"] is None
    assert invited.json()["phone"] == "13800000008"


def test_tenant_admin_reset_password_revokes_every_session(management_client):
    client, _, session_factory = management_client
    created = client.post(
        "/api/v1/identity/tenants/tenant-route-a/users",
        json={"email": "reset@example.com", "password": "old-password", "role_ids": []},
    )
    assert created.status_code == 201
    member_id = created.json()["identity_user_id"]
    with session_factory() as db:
        db.add(UserSession(
            id="reset-session", identity_user_id=member_id,
            tenant_id="tenant-route-a", membership_id=created.json()["membership_id"],
            client_id="supply-web", client_type="web",
            expires_at=datetime.now(UTC) + timedelta(days=1),
        ))
        db.add(RefreshToken(
            id="reset-refresh", session_id="reset-session", token_hash="reset-token-hash",
            expires_at=datetime.now(UTC) + timedelta(days=1),
        ))
        db.commit()

    path = f"/api/v1/identity/tenants/tenant-route-a/memberships/{member_id}/reset-password"
    assert client.post(path, json={"new_password": "short"}).status_code == 422
    reset = client.post(path, json={"new_password": "new-password-123"})

    assert reset.status_code == 204
    with session_factory() as db:
        user = db.get(IdentityUser, member_id)
        assert verify_password("new-password-123", user.password_hash)
        assert not verify_password("old-password", user.password_hash)
        assert db.get(UserSession, "reset-session").revoked_reason == "password_reset"
        assert db.get(RefreshToken, "reset-refresh").revoked_at is not None
        event = db.scalar(select(IdentityAuditEvent).where(
            IdentityAuditEvent.action == "identity.member_password.reset"
        ))
        assert event is not None
        assert event.target_id == member_id
        assert event.payload_diff is None


def test_tenant_admin_edits_member_profile_and_roles_together(management_client):
    client, _, session_factory = management_client
    created = client.post(
        "/api/v1/identity/tenants/tenant-route-a/users",
        json={"email": "edit-before@example.com", "password": "password123", "role_ids": []},
    )
    assert created.status_code == 201
    user_id = created.json()["identity_user_id"]
    role = client.get("/api/v1/identity/tenants/tenant-route-a/roles").json()["roles"][0]
    path = f"/api/v1/identity/tenants/tenant-route-a/memberships/{user_id}"
    response = client.put(path, json={
        "email": None, "phone": "13800000008", "display_name": "新姓名",
        "role_ids": [role["id"]],
    })
    assert response.status_code == 200
    assert response.json()["email"] is None
    assert response.json()["phone"] == "13800000008"
    assert response.json()["display_name"] == "新姓名"
    assert response.json()["roles"] == [role["code"]]
    with session_factory() as db:
        user = db.get(IdentityUser, user_id)
        assert user.email is None
        assert user.phone == "13800000008"
        version_after_role_change = db.get(
            TenantMembership, created.json()["membership_id"]
        ).permission_version
        event = db.scalar(select(IdentityAuditEvent).where(
            IdentityAuditEvent.action == "identity.member.update"
        ))
        assert event is not None
        assert event.payload_diff == {"role_ids": [role["id"]]}

    profile_only = client.put(path, json={
        "email": None, "phone": "13800000008", "display_name": "再次编辑",
        "role_ids": [role["id"]],
    })
    assert profile_only.status_code == 200
    with session_factory() as db:
        assert db.get(
            TenantMembership, created.json()["membership_id"]
        ).permission_version == version_after_role_change

    invalid = client.put(path, json={
        "email": None, "phone": None, "display_name": "再次编辑", "role_ids": [],
    })
    assert invalid.status_code == 422
    with session_factory() as db:
        assert db.get(IdentityUser, user_id).phone == "13800000008"

    invalid_role = client.put(path, json={
        "email": "rollback@example.com", "phone": "13800000008",
        "display_name": "再次编辑", "role_ids": ["missing-role"],
    })
    assert invalid_role.status_code == 404
    with session_factory() as db:
        assert db.get(IdentityUser, user_id).email is None


def test_tenant_admin_cannot_edit_shared_identity_profile(management_client):
    client, current_subject, session_factory = management_client
    created = client.post(
        "/api/v1/identity/tenants/tenant-route-a/users",
        json={"email": "shared-edit@example.com", "password": "password123", "role_ids": []},
    )
    user_id = created.json()["identity_user_id"]
    path = f"/api/v1/identity/tenants/tenant-route-a/memberships/{user_id}"
    with session_factory() as db:
        db.add(TenantMembership(
            id="edit-shared-member", identity_user_id=user_id,
            tenant_id="tenant-route-b", status="active",
        ))
        db.commit()
    payload = {"email": "changed@example.com", "phone": None,
               "display_name": None, "role_ids": []}
    denied = client.put(path, json=payload)
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "GLOBAL_IDENTITY_PROFILE_EDIT_DENIED"
    with session_factory() as db:
        assert db.get(IdentityUser, user_id).email == "shared-edit@example.com"

    payload["email"] = "shared-edit@example.com"
    assert client.put(path, json=payload).status_code == 200
    with session_factory() as db:
        db.execute(delete(TenantMembership).where(TenantMembership.id == "edit-shared-member"))
        platform_role = db.scalar(select(Role).where(Role.code == "platform-admin"))
        db.add(PlatformUserRole(
            id="edit-platform-role", identity_user_id=user_id, role_id=platform_role.id,
        ))
        db.commit()
    payload["display_name"] = "越权修改"
    assert client.put(path, json=payload).json()["detail"]["code"] == (
        "GLOBAL_IDENTITY_PROFILE_EDIT_DENIED"
    )
    payload["display_name"] = None
    current_subject["value"] = _subject(scope="tenant", tenant_id="tenant-route-b")
    assert client.put(path, json=payload).status_code == 404
    current_subject["value"] = _subject(scope="tenant", tenant_id="tenant-route-a")
    current_subject["value"].permissions.remove("tenant:member:manage")
    assert client.put(path, json=payload).status_code == 403


def test_tenant_admin_cannot_reset_shared_or_platform_identity(management_client):
    client, current_subject, session_factory = management_client
    created = client.post(
        "/api/v1/identity/tenants/tenant-route-a/users",
        json={"email": "shared@example.com", "password": "old-password", "role_ids": []},
    )
    member_id = created.json()["identity_user_id"]
    path = f"/api/v1/identity/tenants/tenant-route-a/memberships/{member_id}/reset-password"
    payload = {"new_password": "new-password-123"}
    with session_factory() as db:
        db.add(TenantMembership(
            id="shared-membership", identity_user_id=member_id,
            tenant_id="tenant-route-b", status="active",
        ))
        db.commit()
    assert client.post(path, json=payload).json()["detail"]["code"] == (
        "GLOBAL_IDENTITY_PASSWORD_RESET_DENIED"
    )
    with session_factory() as db:
        db.execute(delete(TenantMembership).where(TenantMembership.id == "shared-membership"))
        platform_role = db.scalar(select(Role).where(Role.code == "platform-admin"))
        db.add(PlatformUserRole(
            id="shared-platform-role", identity_user_id=member_id, role_id=platform_role.id,
        ))
        db.commit()
    assert client.post(path, json=payload).status_code == 403
    current_subject["value"].permissions.remove("tenant:member:manage")
    assert client.post(path, json=payload).status_code == 403
    current_subject["value"] = _subject(scope="tenant", tenant_id="tenant-route-b")
    assert client.post(path, json=payload).status_code == 404
    with session_factory() as db:
        assert verify_password("old-password", db.get(IdentityUser, member_id).password_hash)


def test_platform_admin_can_reset_shared_identity_password(management_client):
    client, current_subject, session_factory = management_client
    current_subject["value"] = _subject(scope="platform")
    created = client.post(
        "/api/v1/identity/users",
        json={"email": "platform-reset@example.com", "password": "old-password"},
    )
    assert created.status_code == 201
    user_id = created.json()["id"]
    with session_factory() as db:
        platform_role = db.scalar(select(Role).where(Role.code == "platform-admin"))
        db.add(PlatformUserRole(
            id="reset-platform-role", identity_user_id=user_id, role_id=platform_role.id,
        ))
        db.add(TenantMembership(
            id="reset-platform-member", identity_user_id=user_id,
            tenant_id="tenant-route-a", status="active",
        ))
        db.add(UserSession(
            id="platform-reset-session", identity_user_id=user_id,
            tenant_id="tenant-route-a", membership_id="reset-platform-member",
            client_id="supply-web", client_type="web",
            expires_at=datetime.now(UTC) + timedelta(days=1),
        ))
        db.commit()

    path = f"/api/v1/identity/users/{user_id}/reset-password"
    response = client.post(path, json={"new_password": "new-password-123"})
    assert response.status_code == 204
    with session_factory() as db:
        assert verify_password("new-password-123", db.get(IdentityUser, user_id).password_hash)
        assert db.get(UserSession, "platform-reset-session").revoked_reason == "password_reset"
        event = db.scalar(select(IdentityAuditEvent).where(
            IdentityAuditEvent.action == "identity.user_password.reset"
        ))
        assert event is not None
        assert event.target_id == user_id
        assert event.payload_diff is None

    current_subject["value"] = _subject(scope="tenant", tenant_id="tenant-route-a")
    assert client.post(path, json={"new_password": "another-password"}).status_code == 403
    current_subject["value"] = _subject(scope="platform")
    assert client.post(
        "/api/v1/identity/users/missing/reset-password",
        json={"new_password": "another-password"},
    ).status_code == 404


def test_platform_admin_edits_login_identifiers_with_uniqueness_checks(management_client):
    client, current_subject, session_factory = management_client
    current_subject["value"] = _subject(scope="platform")
    created = client.post(
        "/api/v1/identity/users",
        json={"email": "platform-edit@example.com", "password": "password123"},
    )
    user_id = created.json()["id"]
    path = f"/api/v1/identity/users/{user_id}"
    updated = client.patch(path, json={
        "email": None, "phone": "13800000008", "display_name": "平台编辑",
    })
    assert updated.status_code == 200
    assert updated.json()["email"] is None
    assert updated.json()["phone"] == "13800000008"
    assert updated.json()["display_name"] == "平台编辑"
    assert client.patch(path, json={"phone": None}).json()["detail"]["code"] == (
        "LOGIN_IDENTIFIER_REQUIRED"
    )

    other = client.post(
        "/api/v1/identity/users",
        json={"phone": "13800000009", "password": "password123"},
    )
    assert other.status_code == 201
    conflict = client.patch(path, json={"phone": "13800000009"})
    assert conflict.status_code == 409
    with session_factory() as db:
        assert db.get(IdentityUser, user_id).phone == "13800000008"

    current_subject["value"] = _subject(scope="tenant", tenant_id="tenant-route-a")
    assert client.patch(path, json={"display_name": "越权"}).status_code == 403


def test_existing_user_invite_respects_tenant_and_account_status(management_client):
    client, current_subject, session_factory = management_client
    current_subject["value"] = _subject(scope="platform")
    created = client.post(
        "/api/v1/identity/users",
        json={"email": "disabled@example.com", "password": "password123"},
    )
    user_id = created.json()["id"]
    disabled = client.patch(
        f"/api/v1/identity/users/{user_id}", json={"status": "disabled"},
    )
    assert disabled.status_code == 200
    current_subject["value"] = _subject(scope="tenant", tenant_id="tenant-route-a")
    path = "/api/v1/identity/tenants/tenant-route-a/memberships/invite"
    assert client.post(
        "/api/v1/identity/tenants/tenant-route-b/memberships/invite",
        json={"email": "disabled@example.com"},
    ).status_code == 404
    inactive = client.post(path, json={"email": "disabled@example.com"})
    assert inactive.status_code == 409
    assert inactive.json()["detail"]["code"] == "IDENTITY_USER_INACTIVE"
    current_subject["value"].permissions.remove("tenant:invite")
    assert client.post(path, json={"email": "disabled@example.com"}).status_code == 403
    with session_factory() as db:
        assert db.get(IdentityUser, user_id).status == "disabled"


def test_failed_login_is_audited(management_client):
    client, _, session_factory = management_client

    response = client.post(
        "/api/v1/auth/login",
        json={
            "username": "missing@example.com",
            "password": "wrong-password",
            "client_id": "supply-web",
        },
    )

    assert response.status_code == 401
    with session_factory() as db:
        event = db.scalar(
            select(IdentityAuditEvent).where(IdentityAuditEvent.action == "auth.login")
        )
    assert event is not None
    assert event.result == "failure"
    assert event.error_code == "AUTH_INVALID"


def test_platform_admin_can_delete_tenant_member_and_permissions_are_enforced(
    management_client,
):
    client, current_subject, session_factory = management_client
    current_subject["value"] = _subject(scope="platform")

    tenant = client.post(
        "/api/v1/identity/tenants",
        json={"code": "platform-del-tenant", "name": "Platform Delete Tenant"},
    ).json()
    user = client.post(
        "/api/v1/identity/users",
        json={
            "email": "platform-del-user@example.com",
            "display_name": "待移出成员",
            "password": "password123",
        },
    ).json()
    roles = client.get(f"/api/v1/identity/tenants/{tenant['id']}/roles").json()["roles"]
    tenant_admin_id = next(role["id"] for role in roles if role["code"] == "tenant-admin")
    assert client.post(
        f"/api/v1/identity/tenants/{tenant['id']}/memberships",
        json={"identity_user_id": user["id"], "role_ids": [tenant_admin_id]},
    ).status_code == 201

    # 平台管理员缺少 platform:membership:manage 权限时返回 403
    current_subject["value"] = _subject(scope="platform")
    current_subject["value"].permissions.remove("platform:membership:manage")
    denied = client.delete(
        f"/api/v1/identity/tenants/{tenant['id']}/memberships/{user['id']}"
    )
    assert denied.status_code == 403

    # 拥有 platform:membership:manage 权限时可移出最后一名企业管理员
    current_subject["value"] = _subject(scope="platform")
    deleted = client.delete(
        f"/api/v1/identity/tenants/{tenant['id']}/memberships/{user['id']}"
    )
    assert deleted.status_code == 204

    members = client.get(
        f"/api/v1/identity/tenants/{tenant['id']}/memberships"
    ).json()["members"]
    assert user["id"] not in {item["identity_user_id"] for item in members}

    # 重复删除或不存在的租户返回 404
    assert client.delete(
        f"/api/v1/identity/tenants/{tenant['id']}/memberships/{user['id']}"
    ).status_code == 404
    assert client.delete(
        f"/api/v1/identity/tenants/non-existent-tenant/memberships/{user['id']}"
    ).status_code == 404

    # 平台管理员将自己加入目标租户后也可从平台后台移出自己
    platform_actor_id = current_subject["value"].identity_user_id
    with session_factory() as db:
        if db.get(IdentityUser, platform_actor_id) is None:
            db.add(
                IdentityUser(
                    id=platform_actor_id,
                    email="platform-actor@example.com",
                    display_name="Platform Actor",
                    password_hash="hashed",
                    status="active",
                )
            )
            db.commit()
    assert client.post(
        f"/api/v1/identity/tenants/{tenant['id']}/memberships",
        json={"identity_user_id": platform_actor_id, "role_ids": []},
    ).status_code == 201
    assert client.delete(
        f"/api/v1/identity/tenants/{tenant['id']}/memberships/{platform_actor_id}"
    ).status_code == 204

    with session_factory() as db:
        delete_events = list(
            db.scalars(
                select(IdentityAuditEvent).where(
                    IdentityAuditEvent.action == "identity.member.delete",
                    IdentityAuditEvent.target_id == user["id"],
                )
            ).all()
        )
    assert len(delete_events) == 1
    assert delete_events[0].payload_diff == {"tenant_id": tenant["id"]}


def test_tenant_admin_delete_member_keeps_isolation_and_guards(management_client):
    client, current_subject, _ = management_client
    created = client.post(
        "/api/v1/identity/tenants/tenant-route-a/users",
        json={"email": "tenant-del@example.com", "password": "password123", "role_ids": []},
    )
    assert created.status_code == 201
    member_id = created.json()["identity_user_id"]

    # 跨租户删除返回 404
    current_subject["value"] = _subject(scope="tenant", tenant_id="tenant-route-b")
    assert client.delete(
        f"/api/v1/identity/tenants/tenant-route-a/memberships/{member_id}"
    ).status_code == 404

    # 缺少权限返回 403
    current_subject["value"] = _subject(scope="tenant", tenant_id="tenant-route-a")
    current_subject["value"].permissions.remove("tenant:member:manage")
    assert client.delete(
        f"/api/v1/identity/tenants/tenant-route-a/memberships/{member_id}"
    ).status_code == 403

    # 租户端不能删除当前登录账号（409）
    from dataclasses import replace

    current_subject["value"] = replace(
        _subject(scope="tenant", tenant_id="tenant-route-a"),
        identity_user_id=member_id,
    )
    self_del = client.delete(
        f"/api/v1/identity/tenants/tenant-route-a/memberships/{member_id}"
    )
    assert self_del.status_code == 409
    assert self_del.json()["detail"]["code"] == "CANNOT_DELETE_SELF"
