from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import IdentityUser, Role
from app.main import app

TENANT_ID = "test-tenant"
ADMIN_ID = "admin-user"


def _subject(*, user_id: str, permissions: list[str]) -> CurrentSubject:
    return CurrentSubject(
        identity_user_id=user_id,
        tenant_id=TENANT_ID,
        membership_id="membership",
        session_id="session",
        client_id="supply-web",
        client_type="web",
        subject_scope="tenant",
        roles=[],
        permissions=permissions,
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )


ADMIN_PERMISSIONS = ["brand_party:manage", "material:read", "material:write"]
PARTY_PERMISSIONS = ["material:read", "material:own:write"]


@pytest.fixture
def client() -> TestClient:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    _AuditedBase.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    state = {
        "subject": _subject(user_id=ADMIN_ID, permissions=ADMIN_PERMISSIONS),
    }

    with session_factory() as session:
        from app.domains.identity.models import AppClient, Tenant, TenantModuleAccess

        session.add(Tenant(id=TENANT_ID, code="test-tenant", name="Test", status="active"))
        session.add(
            TenantModuleAccess(
                id="supply-module",
                tenant_id=TENANT_ID,
                module_code="supply",
                enabled=True,
            )
        )
        session.add(
            AppClient(
                id=str(uuid4()),
                client_id="supply-web",
                client_type="web",
                display_name="Supply",
                enabled=True,
            )
        )
        session.add(
            Role(
                id="brand-party-role",
                tenant_id=None,
                code="brand-party",
                scope="tenant",
                name="品牌方",
                is_system=True,
            )
        )
        session.commit()

    def override_subject():
        return state["subject"]

    def override_db():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = override_subject
    test_client = TestClient(app)
    test_client.session_factory = session_factory
    test_client.state_box = state
    yield test_client
    app.dependency_overrides.clear()


def _create_party(client: TestClient, account: str, name: str = "九牧厨卫") -> dict:
    response = client.post(
        "/api/v1/supply/brand-parties",
        json={
            "name": name,
            "region": "福建厦门",
            "contact_name": "陈敏",
            "contact_phone": "13800001001",
            "description": "卫浴",
            "account_name": "赵倩",
            "account": account,
            "password": "secret1",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_create_party_accepts_email_and_rejects_duplicate(client: TestClient):
    created = _create_party(client, "ZhaoQian@Example.com")

    assert created["primary_account"] == "zhaoqian@example.com"
    assert created["accounts"][0]["account"] == "zhaoqian@example.com"
    assert len(created["initial_password"]) >= 6

    duplicate = client.post(
        "/api/v1/supply/brand-parties",
        json={
            "name": "另一家",
            "contact_name": "周宁",
            "contact_phone": "13800001002",
            "account_name": "周宁",
            "account": "zhaoqian@example.com",
        },
    )
    assert duplicate.status_code == 409


def test_brand_party_catalog_is_limited_to_owned_brands(client: TestClient):
    created = _create_party(client, "13800001001", name="九牧厨卫")
    with client.session_factory() as session:
        user_id = session.scalar(
            select(IdentityUser.id).where(IdentityUser.phone == "13800001001")
        )
    client.state_box["subject"] = _subject(user_id=user_id, permissions=PARTY_PERMISSIONS)
    own = client.post("/api/v1/supply/materials/brands", json={"name": "九牧"})
    assert own.status_code == 201, own.text

    client.state_box["subject"] = _subject(user_id=ADMIN_ID, permissions=ADMIN_PERMISSIONS)
    other = client.post("/api/v1/supply/materials/brands", json={"name": "平台品牌"})
    assert other.status_code == 201, other.text

    client.state_box["subject"] = _subject(user_id=user_id, permissions=PARTY_PERMISSIONS)
    listed = client.get("/api/v1/supply/materials/brands")
    assert listed.status_code == 200
    assert [item["name"] for item in listed.json()] == ["九牧"]
    hidden = client.get(f"/api/v1/supply/materials/brands/{other.json()['id']}")
    assert hidden.status_code == 404

    client.state_box["subject"] = _subject(user_id=ADMIN_ID, permissions=ADMIN_PERMISSIONS)
    everyone = client.get("/api/v1/supply/materials/brands")
    assert {item["name"] for item in everyone.json()} == {"九牧", "平台品牌"}
    assert created["id"]


def test_disabling_party_blocks_the_login_account(client: TestClient):
    created = _create_party(client, "owner@example.com")
    response = client.post(f"/api/v1/supply/brand-parties/{created['id']}/disable")
    assert response.status_code == 200
    assert response.json()["status"] == "disabled"

    with client.session_factory() as session:
        user = session.scalar(
            select(IdentityUser).where(IdentityUser.email == "owner@example.com")
        )
        assert user is not None
        assert user.status == "disabled"
