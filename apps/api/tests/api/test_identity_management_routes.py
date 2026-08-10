"""Route coverage for tenant isolation and platform IAM administration."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import IdentityAuditEvent, Tenant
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
            "modules_enabled": ["supply", "render"],
        },
    )
    assert tenant_response.status_code == 201
    tenant = tenant_response.json()
    assert set(tenant["modules_enabled"]) == {"supply", "render"}

    user_response = client.post(
        "/api/v1/identity/users",
        json={
            "email": "platform-created@example.com",
            "username": "platform-created",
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
    assert catalog["quantity:ingest"]["category_name"] == "智能算量"
    assert "ops-admin" in catalog["quantity:ingest"]["system_roles"]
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
            "username": "tenant-user",
            "display_name": "Tenant User",
            "password": "password123",
            "role_ids": [tenant_admin_id],
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "tenant-user@example.com"
    assert body["username"] == "tenant-user"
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
