"""
Smoke tests for material API routes.

Due to the complexity of IAM auth (JWT + permission checks) these tests
override the auth dependency chain and focus on verifying that:

- Routes are registered at the expected paths
- They respond with expected status codes given valid auth
- Search and CRUD endpoints function correctly with data
"""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.main import app

TENANT_ID = "test-tenant"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _make_subject(*, permissions: list[str] | None = None) -> CurrentSubject:
    defaults = [
        "material:read",
        "material:write",
    ]
    return CurrentSubject(
        identity_user_id="test-user-id",
        tenant_id=TENANT_ID,
        membership_id="test-membership-id",
        session_id="test-session-id",
        client_id="supply-web",
        client_type="web",
        subject_scope="tenant",
        roles=[],
        permissions=permissions if permissions is not None else defaults,
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )


def _override_require_subject():
    """Return a current subject with all material permissions."""
    return _make_subject()


def _override_db_session(session_factory):
    """Yield an in-memory session for each request."""

    def override():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    return override


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------
@pytest.fixture
def client() -> TestClient:
    """Return a TestClient with auth and DB dependencies overridden."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    _AuditedBase.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)

    # Seed a test tenant into the in-memory DB
    with SessionLocal() as seed_session:
        from app.domains.identity.models import Tenant, TenantModuleAccess

        tenant = Tenant(
            id=TENANT_ID,
            code="test-tenant",
            name="Test Tenant",
            status="active",
        )
        seed_session.add(tenant)
        seed_session.add(
            TenantModuleAccess(
                id="test-supply-module",
                tenant_id=TENANT_ID,
                module_code="material",
                enabled=True,
            )
        )
        # Also seed the app client needed for audit
        from uuid import uuid4

        from app.domains.identity.models import AppClient

        client_exists = seed_session.get(AppClient, "supply-web")
        if not client_exists:
            seed_session.add(
                AppClient(
                    id=str(uuid4()),
                    client_id="supply-web",
                    client_type="web",
                    display_name="Supply Web",
                    description="Supply chain web app",
                    enabled=True,
                )
            )
        seed_session.commit()

    app.dependency_overrides[get_db_session] = _override_db_session(SessionLocal)
    app.dependency_overrides[require_subject] = _override_require_subject

    yield TestClient(app)
    app.dependency_overrides.clear()


def _create_leaf_category(client: TestClient, code: str, name: str) -> str:
    parent_response = client.post(
        "/api/v1/supply/materials/categories",
        json={"name": f"{name} Root"},
    )
    parent_id = parent_response.json()["id"]
    response = client.post(
        "/api/v1/supply/materials/categories",
        json={"name": name, "parent_id": parent_id},
    )
    return response.json()["id"]


# ===================================================================
# Search Route
# ===================================================================
class TestSearchMaterialsRoute:
    def test_search_returns_200(self, client: TestClient):
        response = client.get("/api/v1/supply/materials")
        assert response.status_code == 200
        data = response.json()
        assert "total" in data
        assert "page" in data
        assert "page_size" in data
        assert "items" in data
        assert data["page"] == 1
        assert data["page_size"] == 20

    def test_search_with_keyword(self, client: TestClient):
        response = client.get("/api/v1/supply/materials", params={"keyword": "test"})
        assert response.status_code == 200

    def test_search_with_pagination(self, client: TestClient):
        response = client.get("/api/v1/supply/materials", params={"page": 1, "page_size": 10})
        assert response.status_code == 200
        data = response.json()
        assert data["page"] == 1
        assert data["page_size"] == 10

    def test_search_with_filters(self, client: TestClient):
        response = client.get(
            "/api/v1/supply/materials",
            params={
                "category_id": "some-cat-id",
                "brand_id": "some-brand-id",
                "status": "active",
            },
        )
        assert response.status_code == 200


# ===================================================================
# Category Routes
# ===================================================================
class TestCategoryRoutes:
    def test_list_categories_returns_200(self, client: TestClient):
        response = client.get("/api/v1/supply/materials/categories")
        assert response.status_code == 200
        assert isinstance(response.json(), list)

    def test_create_category_returns_201(self, client: TestClient):
        response = client.post(
            "/api/v1/supply/materials/categories",
            json={"name": "API Category 1"},
        )
        assert response.status_code == 201
        data = response.json()
        assert data["code"].startswith("cat_")
        assert len(data["code"]) == 20
        assert data["name"] == "API Category 1"
        assert "id" in data

    def test_create_categories_generate_unique_codes(self, client: TestClient):
        first = client.post(
            "/api/v1/supply/materials/categories",
            json={"name": "Same"},
        )
        second = client.post(
            "/api/v1/supply/materials/categories",
            json={"name": "Same"},
        )
        assert first.status_code == 201
        assert second.status_code == 201
        assert first.json()["code"] != second.json()["code"]

    def test_get_category_returns_404_for_unknown(self, client: TestClient):
        response = client.get("/api/v1/supply/materials/categories/nonexistent-id")
        assert response.status_code == 404

    def test_get_category_tree_returns_200(self, client: TestClient):
        response = client.get("/api/v1/supply/materials/categories/tree")
        assert response.status_code == 200
        data = response.json()
        assert "categories" in data

    def test_update_category_returns_200(self, client: TestClient):
        create_resp = client.post(
            "/api/v1/supply/materials/categories",
            json={"name": "Original"},
        )
        cat_id = create_resp.json()["id"]
        response = client.patch(
            f"/api/v1/supply/materials/categories/{cat_id}",
            json={"name": "Updated Name"},
        )
        assert response.status_code == 200
        assert response.json()["name"] == "Updated Name"

    def test_delete_category_returns_204(self, client: TestClient):
        create_resp = client.post(
            "/api/v1/supply/materials/categories",
            json={"name": "To Delete"},
        )
        cat_id = create_resp.json()["id"]
        response = client.delete(f"/api/v1/supply/materials/categories/{cat_id}")
        assert response.status_code == 204


# ===================================================================
# Tag Routes
# ===================================================================
class TestTagRoutes:
    def test_tag_group_tag_and_product_binding(self, client: TestClient):
        group_response = client.post(
            "/api/v1/supply/materials/tag-groups",
            json={"code": "ORIGIN", "name": "产地"},
        )
        assert group_response.status_code == 201
        group_id = group_response.json()["id"]

        tag_response = client.post(
            "/api/v1/supply/materials/tags",
            json={
                "group_id": group_id,
                "name": "进口",
            },
        )
        assert tag_response.status_code == 201
        assert tag_response.json()["code"].startswith("tag_")
        assert len(tag_response.json()["code"]) == 20
        tag_id = tag_response.json()["id"]

        groups_response = client.get("/api/v1/supply/materials/tag-groups")
        assert groups_response.status_code == 200
        assert groups_response.json()[0]["tags"][0]["id"] == tag_id

        category_id = _create_leaf_category(client, "TAG-PRODUCT-CAT", "标签产品类目")
        brand_id = client.post(
            "/api/v1/supply/materials/brands",
            json={"name": "标签产品品牌"},
        ).json()["id"]
        product_response = client.post(
            "/api/v1/supply/materials/products",
            json={
                "name": "标签产品",
                "category_id": category_id,
                "brand_id": brand_id,
                "tag_ids": [tag_id],
                "initial_sku": {"unit": "piece"},
            },
        )
        assert product_response.status_code == 201
        assert product_response.json()["tags"][0]["id"] == tag_id

        delete_response = client.delete(f"/api/v1/supply/materials/tags/{tag_id}")
        assert delete_response.status_code == 409


# ===================================================================
# Brand Routes
# ===================================================================
class TestBrandRoutes:
    def test_list_brands_returns_200(self, client: TestClient):
        response = client.get("/api/v1/supply/materials/brands")
        assert response.status_code == 200
        assert isinstance(response.json(), list)

    def test_create_brand_returns_201(self, client: TestClient):
        response = client.post(
            "/api/v1/supply/materials/brands",
            json={"name": "API Brand 1", "country": "CN"},
        )
        assert response.status_code == 201
        data = response.json()
        assert data["code"].startswith("brand_")
        assert len(data["code"]) == 16
        assert data["status"] == "active"

    def test_create_brands_generate_unique_codes(self, client: TestClient):
        first = client.post(
            "/api/v1/supply/materials/brands",
            json={"name": "Same"},
        )
        second = client.post(
            "/api/v1/supply/materials/brands",
            json={"name": "Same"},
        )
        assert first.status_code == 201
        assert second.status_code == 201
        assert first.json()["code"] != second.json()["code"]

    def test_get_brand_returns_404_for_unknown(self, client: TestClient):
        response = client.get("/api/v1/supply/materials/brands/nonexistent-id")
        assert response.status_code == 404

    def test_update_brand_returns_200(self, client: TestClient):
        create_resp = client.post(
            "/api/v1/supply/materials/brands",
            json={"name": "Original"},
        )
        brand_id = create_resp.json()["id"]
        response = client.patch(
            f"/api/v1/supply/materials/brands/{brand_id}",
            json={"name": "Updated Brand", "country": "US"},
        )
        assert response.status_code == 200
        assert response.json()["name"] == "Updated Brand"

    def test_delete_brand_returns_204(self, client: TestClient):
        create_resp = client.post(
            "/api/v1/supply/materials/brands",
            json={"name": "To Delete"},
        )
        brand_id = create_resp.json()["id"]
        response = client.delete(f"/api/v1/supply/materials/brands/{brand_id}")
        assert response.status_code == 204


# ===================================================================
# Product Routes
# ===================================================================
class TestProductRoutes:
    def test_list_products_returns_200(self, client: TestClient):
        response = client.get("/api/v1/supply/materials/products")
        assert response.status_code == 200
        assert isinstance(response.json(), list)

    def test_create_product_returns_201(self, client: TestClient):
        # Create prerequisite category and brand
        cat_id = _create_leaf_category(client, "PROD-CAT", "Product Cat")
        brand_resp = client.post(
            "/api/v1/supply/materials/brands",
            json={"name": "Product Brand"},
        )
        brand_id = brand_resp.json()["id"]

        response = client.post(
            "/api/v1/supply/materials/products",
            json={
                "name": "API Product 1",
                "category_id": cat_id,
                "brand_id": brand_id,
                "initial_sku": {
                    "name": "API Product 1 Default",
                    "spec": "default",
                    "unit": "set",
                },
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["code"].startswith("prod_")
        assert len(data["code"]) == 15
        assert data["code"][5:] == data["code"][5:].upper()
        # 新建产品先存草稿，按批次提交审核通过后才上架
        assert data["status"] == "discontinued"
        assert data["approval_status"] == "draft"
        skus = client.get(
            "/api/v1/supply/materials/skus",
            params={"product_id": data["id"]},
        ).json()
        assert len(skus) == 1
        assert skus[0]["code"].startswith("sku_")
        assert len(skus[0]["code"]) == 14
        assert skus[0]["code"][4:] == skus[0]["code"][4:].upper()
        assert skus[0]["name"] == "API Product 1 Default"
        assert skus[0]["unit"] == "set"

    def test_create_products_generate_unique_codes(self, client: TestClient):
        cat_id = _create_leaf_category(client, "P-CAT-DUP", "Cat")
        brand_resp = client.post(
            "/api/v1/supply/materials/brands",
            json={"name": "Brand"},
        )
        brand_id = brand_resp.json()["id"]

        payload = {
            "name": "Product",
            "category_id": cat_id,
            "brand_id": brand_id,
            "initial_sku": {"unit": "piece"},
        }
        first = client.post("/api/v1/supply/materials/products", json=payload)
        second = client.post("/api/v1/supply/materials/products", json=payload)
        assert first.status_code == 201
        assert second.status_code == 201
        assert first.json()["code"] != second.json()["code"]

    def test_create_product_without_brand_returns_201(self, client: TestClient):
        cat_id = _create_leaf_category(client, "P-CAT-NO-BRAND", "Cat")
        response = client.post(
            "/api/v1/supply/materials/products",
            json={
                "name": "Unbranded Product",
                "category_id": cat_id,
                "initial_sku": {"unit": "piece"},
            },
        )
        assert response.status_code == 201
        assert response.json()["brand_id"] is None

    def test_create_product_requires_initial_sku(self, client: TestClient):
        cat_id = _create_leaf_category(client, "P-CAT-NO-SKU", "Cat")
        response = client.post(
            "/api/v1/supply/materials/products",
            json={
                "name": "Missing Initial SKU",
                "category_id": cat_id,
            },
        )
        assert response.status_code == 422

    def test_create_product_invalid_category_returns_404(self, client: TestClient):
        brand_resp = client.post(
            "/api/v1/supply/materials/brands",
            json={"name": "Brand No Cat"},
        )
        response = client.post(
            "/api/v1/supply/materials/products",
            json={
                "name": "Bad",
                "category_id": "nonexistent",
                "brand_id": brand_resp.json()["id"],
                "initial_sku": {"unit": "piece"},
            },
        )
        assert response.status_code == 404

    def test_get_product_returns_404_for_unknown(self, client: TestClient):
        response = client.get("/api/v1/supply/materials/products/nonexistent-id")
        assert response.status_code == 404

    def test_update_product_can_clear_brand(self, client: TestClient):
        category_id = _create_leaf_category(client, "P-CAT-CLEAR-BRAND", "Cat")
        brand_id = client.post(
            "/api/v1/supply/materials/brands",
            json={"name": "Optional Brand"},
        ).json()["id"]
        product_id = client.post(
            "/api/v1/supply/materials/products",
            json={
                "name": "Clear Brand Product",
                "category_id": category_id,
                "brand_id": brand_id,
                "initial_sku": {"unit": "piece"},
            },
        ).json()["id"]

        response = client.patch(
            f"/api/v1/supply/materials/products/{product_id}",
            json={"brand_id": None},
        )
        assert response.status_code == 200
        assert response.json()["brand_id"] is None

    def test_product_delivery_centralized_remark_fields(self, client: TestClient):
        """is_delivery_standard/is_centralized/remark 结构化字段的读写与三态清空。"""
        category_id = _create_leaf_category(client, "P-CAT-FLAGS", "Cat")
        product_id = client.post(
            "/api/v1/supply/materials/products",
            json={
                "name": "Flagged Product",
                "category_id": category_id,
                "is_delivery_standard": True,
                "is_centralized": False,
                "remark": "深色台面",
                "initial_sku": {"unit": "piece"},
            },
        ).json()["id"]

        detail = client.get(f"/api/v1/supply/materials/products/{product_id}").json()
        assert detail["is_delivery_standard"] is True
        assert detail["is_centralized"] is False
        assert detail["remark"] == "深色台面"

        # PATCH 更新字段值
        updated = client.patch(
            f"/api/v1/supply/materials/products/{product_id}",
            json={"is_centralized": True, "remark": "改备注"},
        ).json()
        assert updated["is_delivery_standard"] is True
        assert updated["is_centralized"] is True
        assert updated["remark"] == "改备注"

        # 显式传 null 清空
        cleared = client.patch(
            f"/api/v1/supply/materials/products/{product_id}",
            json={"is_delivery_standard": None, "remark": None},
        ).json()
        assert cleared["is_delivery_standard"] is None
        assert cleared["is_centralized"] is True
        assert cleared["remark"] is None

    def test_delete_product_cascades_live_skus(self, client: TestClient):
        category_id = _create_leaf_category(client, "P-CAT-DELETE", "Delete Cat")
        product_id = client.post(
            "/api/v1/supply/materials/products",
            json={
                "name": "Delete Product",
                "category_id": category_id,
                "initial_sku": {"name": "Delete SKU", "unit": "piece"},
            },
        ).json()["id"]

        response = client.delete(f"/api/v1/supply/materials/products/{product_id}")

        assert response.status_code == 204
        assert client.get(f"/api/v1/supply/materials/products/{product_id}").status_code == 404
        assert client.get(
            "/api/v1/supply/materials/skus", params={"product_id": product_id}
        ).json() == []


# ===================================================================
# SKU Routes
# ===================================================================
class TestSkuRoutes:
    def _create_product_for_sku(self, client: TestClient) -> str:
        category_id = _create_leaf_category(client, "SKU-CAT", "SKU Cat")
        brand_resp = client.post(
            "/api/v1/supply/materials/brands",
            json={"name": "SKU Brand"},
        )
        prod_resp = client.post(
            "/api/v1/supply/materials/products",
            json={
                "name": "SKU Product",
                "category_id": category_id,
                "brand_id": brand_resp.json()["id"],
                "initial_sku": {"unit": "piece"},
            },
        )
        return prod_resp.json()["id"]

    def test_list_skus_returns_200(self, client: TestClient):
        response = client.get("/api/v1/supply/materials/skus")
        assert response.status_code == 200
        assert isinstance(response.json(), list)

    def test_create_sku_returns_201(self, client: TestClient):
        prod_id = self._create_product_for_sku(client)
        response = client.post(
            "/api/v1/supply/materials/skus",
            json={
                "name": "API SKU 1",
                "product_id": prod_id,
                "unit": "m",
                "spec": "100x200",
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["code"].startswith("sku_")
        assert len(data["code"]) == 14
        assert data["code"][4:] == data["code"][4:].upper()
        assert data["unit"] == "m"

    def test_create_skus_generate_unique_codes(self, client: TestClient):
        prod_id = self._create_product_for_sku(client)
        payload = {
            "name": "SKU",
            "product_id": prod_id,
            "unit": "piece",
        }
        first = client.post("/api/v1/supply/materials/skus", json=payload)
        second = client.post("/api/v1/supply/materials/skus", json=payload)
        assert first.status_code == 201
        assert second.status_code == 201
        assert first.json()["code"] != second.json()["code"]

    def test_create_sku_invalid_product_returns_404(self, client: TestClient):
        response = client.post(
            "/api/v1/supply/materials/skus",
            json={
                "name": "Bad SKU",
                "product_id": "nonexistent",
                "unit": "piece",
            },
        )
        assert response.status_code == 404

    def test_get_sku_returns_404_for_unknown(self, client: TestClient):
        response = client.get("/api/v1/supply/materials/skus/nonexistent-id")
        assert response.status_code == 404

    def test_update_sku_returns_200(self, client: TestClient):
        prod_id = self._create_product_for_sku(client)
        create_resp = client.post(
            "/api/v1/supply/materials/skus",
            json={
                "name": "Original SKU",
                "product_id": prod_id,
                "unit": "piece",
            },
        )
        sku_id = create_resp.json()["id"]
        response = client.patch(
            f"/api/v1/supply/materials/skus/{sku_id}",
            json={"name": "Updated SKU", "spec": "New Spec"},
        )
        assert response.status_code == 200
        assert response.json()["name"] == "Updated SKU"

    def test_delete_sku_returns_204(self, client: TestClient):
        prod_id = self._create_product_for_sku(client)
        create_resp = client.post(
            "/api/v1/supply/materials/skus",
            json={
                "name": "Delete Me",
                "product_id": prod_id,
                "unit": "piece",
            },
        )
        sku_id = create_resp.json()["id"]
        response = client.delete(f"/api/v1/supply/materials/skus/{sku_id}")
        assert response.status_code == 204


class TestProductModelField:
    def test_create_search_update_and_clear_product_model(self, client: TestClient):
        parent = client.post(
            "/api/v1/supply/materials/categories",
            json={"name": "硬装"},
        ).json()
        child = client.post(
            "/api/v1/supply/materials/categories",
            json={"name": "瓷砖", "parent_id": parent["id"]},
        ).json()

        create_resp = client.post(
            "/api/v1/supply/materials/products",
            json={
                "name": "砖1",
                "model": "  CDT18205AS-M  ",
                "category_id": child["id"],
                "initial_sku": {"name": "砖1", "spec": "900x1800", "unit": "m2"},
            },
        )
        assert create_resp.status_code == 201
        created = create_resp.json()
        assert created["model"] == "CDT18205AS-M"

        search_resp = client.get(
            "/api/v1/supply/materials/products",
            params={"keyword": "CDT18205"},
        )
        assert search_resp.status_code == 200
        assert [item["id"] for item in search_resp.json()] == [created["id"]]

        update_resp = client.patch(
            f"/api/v1/supply/materials/products/{created['id']}",
            json={"model": "CSN27K712FJAS-1"},
        )
        assert update_resp.status_code == 200
        assert update_resp.json()["model"] == "CSN27K712FJAS-1"

        clear_resp = client.patch(
            f"/api/v1/supply/materials/products/{created['id']}",
            json={"model": None},
        )
        assert clear_resp.status_code == 200
        assert clear_resp.json()["model"] is None


# ===================================================================
# Material Detail Route
# ===================================================================
class TestMaterialDetailRoute:
    def test_get_material_detail_returns_404_for_unknown(self, client: TestClient):
        response = client.get("/api/v1/supply/materials/nonexistent-sku-id")
        assert response.status_code == 404

    def test_get_material_detail_captures_sku_id_param(self, client: TestClient):
        """Verify the wildcard route {sku_id} is registered and catches 404 correctly."""
        response = client.get("/api/v1/supply/materials/some-random-uuid")
        assert response.status_code == 404


# ===================================================================
# Price List Routes
# ===================================================================
# Auth / Unauthenticated Tests
# ===================================================================
class TestUnauthenticatedAccess:
    def test_search_requires_auth(self):
        """Without dependency overrides, routes should require auth (401 or 403)."""
        # Use a fresh client without overrides
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        _AuditedBase.metadata.create_all(engine)
        SessionLocal = sessionmaker(bind=engine)

        app.dependency_overrides[get_db_session] = _override_db_session(SessionLocal)
        # Do NOT override require_subject -- this tests auth is required
        try:
            client = TestClient(app)
            response = client.get("/api/v1/supply/materials")
            # Without auth, we expect 401 (no token) or 403
            assert response.status_code in (401, 403)
        finally:
            app.dependency_overrides.clear()
