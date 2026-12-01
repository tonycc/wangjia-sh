from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.brand_party.models import BrandParty
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import IdentityUser, Role
from app.domains.material.validity import current_business_date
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
        for module_code in ("supplier", "material"):
            session.add(
                TenantModuleAccess(
                    id=f"brand-party-module-{module_code}",
                    tenant_id=TENANT_ID,
                    module_code=module_code,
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
        session.add(
            Role(
                id="design-supplier-role",
                tenant_id=None,
                code="design-supplier",
                scope="tenant",
                name="设计供应商",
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
            session.commit()
        except Exception:
            session.rollback()
            raise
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


def _member_roles(client: TestClient, email: str) -> list[str]:
    client.state_box["subject"] = _subject(user_id=ADMIN_ID, permissions=["tenant:user:manage"])
    listed = client.get(f"/api/v1/identity/tenants/{TENANT_ID}/memberships")
    assert listed.status_code == 200, listed.text
    member = next(item for item in listed.json()["members"] if item["email"] == email)
    return member["roles"]


def test_design_supplier_uses_its_own_role(client: TestClient):
    created = client.post(
        "/api/v1/supply/brand-parties",
        json={
            "name": "设计工作室",
            "contact_name": "林夏",
            "contact_phone": "13800001021",
            "account_name": "林夏",
            "account": "studio@example.com",
            "password": "secret1",
            "supplier_category": "design",
        },
    )
    assert created.status_code == 201, created.text
    assert _member_roles(client, "studio@example.com") == ["design-supplier"]

    client.state_box["subject"] = _subject(user_id=ADMIN_ID, permissions=ADMIN_PERMISSIONS)
    switched = client.patch(
        f"/api/v1/supply/brand-parties/{created.json()['id']}",
        json={"supplier_category": "product"},
    )
    assert switched.status_code == 200, switched.text
    assert _member_roles(client, "studio@example.com") == ["brand-party"]

    client.state_box["subject"] = _subject(user_id=ADMIN_ID, permissions=ADMIN_PERMISSIONS)
    switched_back = client.patch(
        f"/api/v1/supply/brand-parties/{created.json()['id']}",
        json={"supplier_category": "design"},
    )
    assert switched_back.status_code == 200, switched_back.text
    assert _member_roles(client, "studio@example.com") == ["design-supplier"]


def test_supplier_account_lists_party_as_company(client: TestClient):
    _create_party(client, "company@example.com", name="东鹏集团")
    client.state_box["subject"] = _subject(user_id=ADMIN_ID, permissions=["tenant:user:manage"])
    listed = client.get(f"/api/v1/identity/tenants/{TENANT_ID}/memberships")
    assert listed.status_code == 200, listed.text
    supplier = next(
        item for item in listed.json()["members"] if item["email"] == "company@example.com"
    )
    assert supplier["organization_id"] is None
    assert supplier["organization_name"] == "东鹏集团"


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


def _login(client: TestClient, account: str, password: str = "secret1"):
    return client.post(
        "/api/v1/auth/login",
        json={"account": account, "password": password, "client_id": "supply-web"},
    )


def _user_id(client: TestClient, email: str) -> str:
    with client.session_factory() as session:
        user_id = session.scalar(select(IdentityUser.id).where(IdentityUser.email == email))
    assert user_id is not None
    return user_id


def test_generated_initial_password_is_high_entropy(client: TestClient):
    response = client.post(
        "/api/v1/supply/brand-parties",
        json={
            "name": "九牧厨卫",
            "contact_name": "陈敏",
            "contact_phone": "13800001001",
            "account_name": "赵倩",
            "account": "generated@example.com",
        },
    )
    assert response.status_code == 201, response.text
    password = response.json()["initial_password"]
    assert len(password) >= 20
    assert not password.startswith("Bp")
    assert any(char.isalpha() for char in password)
    assert _login(client, "generated@example.com", password).status_code == 200


def test_disabled_party_blocks_login_and_refresh_while_user_stays_active(client: TestClient):
    created = _create_party(client, "owner@example.com")
    login = _login(client, "owner@example.com")
    assert login.status_code == 200, login.text
    refresh_token = login.json()["refresh_token"]

    with client.session_factory() as session:
        party = session.get(BrandParty, created["id"])
        assert party is not None
        party.status = "disabled"
        session.commit()

    blocked_login = _login(client, "owner@example.com")
    assert blocked_login.status_code == 401
    blocked_refresh = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": refresh_token},
    )
    assert blocked_refresh.status_code == 401

    with client.session_factory() as session:
        user = session.scalar(
            select(IdentityUser).where(IdentityUser.email == "owner@example.com")
        )
        assert user is not None
        assert user.status == "active"


def test_brand_party_cannot_write_other_catalog_or_manage_parties(client: TestClient):
    _create_party(client, "owner-a@example.com", name="甲方")
    _create_party(client, "owner-b@example.com", name="乙方")
    owner_a = _user_id(client, "owner-a@example.com")
    owner_b = _user_id(client, "owner-b@example.com")

    client.state_box["subject"] = _subject(user_id=ADMIN_ID, permissions=ADMIN_PERMISSIONS)
    parent = client.post("/api/v1/supply/materials/categories", json={"name": "卫浴"})
    assert parent.status_code == 201, parent.text
    category = client.post(
        "/api/v1/supply/materials/categories",
        json={"name": "马桶", "parent_id": parent.json()["id"]},
    )
    assert category.status_code == 201, category.text

    client.state_box["subject"] = _subject(user_id=owner_a, permissions=PARTY_PERMISSIONS)
    brand = client.post("/api/v1/supply/materials/brands", json={"name": "九牧"})
    assert brand.status_code == 201, brand.text
    future_valid_until = (current_business_date() + timedelta(days=90)).isoformat()
    product = client.post(
        "/api/v1/supply/materials/products",
        json={
            "name": "坐便器",
            "category_id": category.json()["id"],
            "brand_id": brand.json()["id"],
            "price": "599.00",
            "valid_until": future_valid_until,
            "initial_sku": {"unit": "件"},
        },
    )
    assert product.status_code == 201, product.text

    client.state_box["subject"] = _subject(user_id=owner_b, permissions=PARTY_PERMISSIONS)
    stolen_brand = client.patch(
        f"/api/v1/supply/materials/brands/{brand.json()['id']}",
        json={"name": "被改掉的品牌"},
    )
    assert stolen_brand.status_code == 404
    stolen_product = client.patch(
        f"/api/v1/supply/materials/products/{product.json()['id']}",
        json={"name": "被改掉的产品"},
    )
    assert stolen_product.status_code == 404
    foreign_product = client.post(
        "/api/v1/supply/materials/products",
        json={
            "name": "借用品牌",
            "category_id": category.json()["id"],
            "brand_id": brand.json()["id"],
            "price": "599.00",
            "valid_until": future_valid_until,
            "initial_sku": {"unit": "件"},
        },
    )
    assert foreign_product.status_code == 404
    admin_list = client.get("/api/v1/supply/brand-parties")
    assert admin_list.status_code == 403

    client.state_box["subject"] = _subject(user_id=owner_a, permissions=PARTY_PERMISSIONS)
    own_brand = client.get(f"/api/v1/supply/materials/brands/{brand.json()['id']}")
    assert own_brand.status_code == 200
    assert own_brand.json()["name"] == "九牧"


def test_admin_can_list_one_party_brands_and_products(client: TestClient):
    party_a = _create_party(client, "owner-a@example.com", name="甲方")
    party_b = _create_party(client, "owner-b@example.com", name="乙方")
    owner_a = _user_id(client, "owner-a@example.com")
    owner_b = _user_id(client, "owner-b@example.com")

    parent = client.post("/api/v1/supply/materials/categories", json={"name": "卫浴"})
    assert parent.status_code == 201, parent.text
    category = client.post(
        "/api/v1/supply/materials/categories",
        json={"name": "马桶", "parent_id": parent.json()["id"]},
    )
    assert category.status_code == 201, category.text

    client.state_box["subject"] = _subject(user_id=owner_a, permissions=PARTY_PERMISSIONS)
    brand_a = client.post("/api/v1/supply/materials/brands", json={"name": "九牧"})
    assert brand_a.status_code == 201, brand_a.text
    future_valid_until = (current_business_date() + timedelta(days=90)).isoformat()
    product_a = client.post(
        "/api/v1/supply/materials/products",
        json={
            "name": "坐便器",
            "category_id": category.json()["id"],
            "brand_id": brand_a.json()["id"],
            "price": "599.00",
            "valid_until": future_valid_until,
            "initial_sku": {"unit": "件"},
        },
    )
    assert product_a.status_code == 201, product_a.text

    client.state_box["subject"] = _subject(user_id=owner_b, permissions=PARTY_PERMISSIONS)
    brand_b = client.post("/api/v1/supply/materials/brands", json={"name": "恒洁"})
    assert brand_b.status_code == 201, brand_b.text

    client.state_box["subject"] = _subject(user_id=ADMIN_ID, permissions=ADMIN_PERMISSIONS)
    brands = client.get("/api/v1/supply/materials/brands", params={"brand_party_id": party_a["id"]})
    assert brands.status_code == 200
    assert [item["name"] for item in brands.json()] == ["九牧"]
    products = client.get(
        "/api/v1/supply/materials/products",
        params={"brand_party_id": party_a["id"]},
    )
    assert products.status_code == 200
    assert [item["name"] for item in products.json()] == ["坐便器"]

    client.state_box["subject"] = _subject(user_id=owner_b, permissions=PARTY_PERMISSIONS)
    crossed = client.get(
        "/api/v1/supply/materials/brands",
        params={"brand_party_id": party_a["id"]},
    )
    assert crossed.status_code == 200
    assert [item["name"] for item in crossed.json()] == ["恒洁"]
    assert party_b["id"] != party_a["id"]


def test_supplier_profile_and_model_usage_share(client: TestClient):
    created = client.post(
        "/api/v1/supply/brand-parties",
        json={
            "name": "年度供应商",
            "contact_name": "陈敏",
            "contact_phone": "13800001008",
            "account_name": "赵倩",
            "account": "annual@example.com",
            "password": "secret1",
            "stock_status": "not_in_stock",
            "is_annual_standard": True,
        },
    )
    assert created.status_code == 201, created.text
    party = created.json()
    assert party["stock_status"] == "not_in_stock"
    assert party["is_annual_standard"] is True
    assert party["supplier_category"] == "product"

    design = client.post(
        "/api/v1/supply/brand-parties",
        json={
            "name": "设计供应商",
            "contact_name": "林夏",
            "contact_phone": "13800001009",
            "account_name": "林夏",
            "account": "design@example.com",
            "password": "secret1",
            "supplier_category": "design",
        },
    )
    assert design.status_code == 201, design.text
    assert design.json()["supplier_category"] == "design"
    listed = client.get("/api/v1/supply/brand-parties", params={"supplier_category": "design"})
    assert [item["id"] for item in listed.json()] == [design.json()["id"]]

    updated = client.patch(
        f"/api/v1/supply/brand-parties/{party['id']}",
        json={"stock_status": "in_stock", "is_annual_standard": False},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["stock_status"] == "in_stock"
    assert updated.json()["is_annual_standard"] is False

    owner = _user_id(client, "annual@example.com")
    parent = client.post("/api/v1/supply/materials/categories", json={"name": "卫浴"})
    assert parent.status_code == 201, parent.text
    category = client.post(
        "/api/v1/supply/materials/categories",
        json={"name": "洁具", "parent_id": parent.json()["id"]},
    )
    assert category.status_code == 201, category.text
    client.state_box["subject"] = _subject(user_id=owner, permissions=PARTY_PERMISSIONS)
    brand = client.post("/api/v1/supply/materials/brands", json={"name": "九牧"})
    assert brand.status_code == 201, brand.text
    future_valid_until = (current_business_date() + timedelta(days=90)).isoformat()
    product_ids = []
    for name in ("坐便器", "面盆"):
        response = client.post(
            "/api/v1/supply/materials/products",
            json={
                "name": name,
                "category_id": category.json()["id"],
                "brand_id": brand.json()["id"],
                "price": "599.00",
                "valid_until": future_valid_until,
                "initial_sku": {"unit": "件"},
            },
        )
        assert response.status_code == 201, response.text
        product_ids.append(response.json()["id"])

    from app.domains.projects.models import Project, ProjectProduct

    with client.session_factory() as session:
        first = Project(id=str(uuid4()), tenant_id=TENANT_ID, code="XM-1", name="项目一")
        second = Project(id=str(uuid4()), tenant_id=TENANT_ID, code="XM-2", name="项目二")
        third = Project(id=str(uuid4()), tenant_id=TENANT_ID, code="XM-3", name="项目三")
        session.add_all([first, second, third])
        session.add_all(
            [
                ProjectProduct(
                    id=str(uuid4()),
                    tenant_id=TENANT_ID,
                    project_id=first.id,
                    product_id=product_ids[0],
                ),
                ProjectProduct(
                    id=str(uuid4()),
                    tenant_id=TENANT_ID,
                    project_id=second.id,
                    product_id=product_ids[0],
                ),
                ProjectProduct(
                    id=str(uuid4()),
                    tenant_id=TENANT_ID,
                    project_id=third.id,
                    product_id=product_ids[1],
                ),
            ]
        )
        session.commit()

    client.state_box["subject"] = _subject(user_id=ADMIN_ID, permissions=ADMIN_PERMISSIONS)
    analysis = client.get(f"/api/v1/supply/brand-parties/{party['id']}/analysis")
    assert analysis.status_code == 200, analysis.text
    body = analysis.json()
    assert body["basis"] == "project"
    assert body["product_count"] == 2
    assert body["project_count"] == 3
    assert body["used_model_count"] == 2
    shares = {item["name"]: item["share_percent"] for item in body["models"]}
    assert shares["坐便器"] == 66.7
    assert shares["面盆"] == 33.3
    assert body["brands"][0]["share_percent"] == 100.0


OWN_ACCOUNT_PERMISSIONS = ["brand_party:account:own:manage"]


def test_supplier_adds_staff_only_for_its_own_party(client: TestClient):
    denied = client.get("/api/v1/supply/my-brand-party")
    assert denied.status_code == 403

    _create_party(client, "13800001031", name="九牧厨卫")
    _create_party(client, "other@example.com", name="另一家供应商")
    with client.session_factory() as session:
        user_id = session.scalar(select(IdentityUser.id).where(IdentityUser.phone == "13800001031"))
    client.state_box["subject"] = _subject(user_id=user_id, permissions=OWN_ACCOUNT_PERMISSIONS)

    listed = client.get("/api/v1/supply/my-brand-party")
    assert listed.status_code == 200, listed.text
    assert listed.json()["name"] == "九牧厨卫"
    assert [item["account"] for item in listed.json()["accounts"]] == ["13800001031"]
    assert listed.json()["accounts"][0]["is_self"] is True
    assert listed.json()["accounts"][0]["is_admin"] is True

    added = client.post(
        "/api/v1/supply/my-brand-party/accounts",
        json={"display_name": "周宁", "account": "staff@example.com", "password": "secret1"},
    )
    assert added.status_code == 201, added.text
    assert added.json()["account"] == "staff@example.com"
    assert added.json()["is_admin"] is False
    assert _member_roles(client, "staff@example.com") == ["brand-party"]

    client.state_box["subject"] = _subject(user_id=user_id, permissions=OWN_ACCOUNT_PERMISSIONS)
    refreshed = client.get("/api/v1/supply/my-brand-party")
    assert refreshed.status_code == 200, refreshed.text
    accounts = {item["account"]: item for item in refreshed.json()["accounts"]}
    assert set(accounts) == {"13800001031", "staff@example.com"}
    self_account = accounts["13800001031"]
    staff = accounts["staff@example.com"]
    assert self_account["is_self"] is True
    assert staff["is_self"] is False

    rejected = client.post(f"/api/v1/supply/my-brand-party/accounts/{self_account['id']}/disable")
    assert rejected.status_code == 409
    assert rejected.json()["detail"]["code"] == "CANNOT_MANAGE_SELF"

    with client.session_factory() as session:
        staff_user_id = session.scalar(
            select(IdentityUser.id).where(IdentityUser.email == "staff@example.com")
        )
    client.state_box["subject"] = _subject(
        user_id=staff_user_id,
        permissions=OWN_ACCOUNT_PERMISSIONS,
    )
    staff_denied = client.get("/api/v1/supply/my-brand-party")
    assert staff_denied.status_code == 403
    assert staff_denied.json()["detail"]["code"] == "NOT_SUPPLIER_ADMIN"

    client.state_box["subject"] = _subject(user_id=user_id, permissions=OWN_ACCOUNT_PERMISSIONS)
    disabled = client.post(f"/api/v1/supply/my-brand-party/accounts/{staff['id']}/disable")
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["status"] == "disabled"

    client.state_box["subject"] = _subject(
        user_id="missing-user",
        permissions=OWN_ACCOUNT_PERMISSIONS,
    )
    unbound = client.get("/api/v1/supply/my-brand-party")
    assert unbound.status_code == 403
    assert unbound.json()["detail"]["code"] == "OWN_PARTY_UNBOUND"
