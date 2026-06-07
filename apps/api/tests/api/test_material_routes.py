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
        "material:price:write",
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
        from app.domains.identity.models import Tenant
        tenant = Tenant(
            id=TENANT_ID,
            code="test-tenant",
            name="Test Tenant",
            status="active",
        )
        seed_session.add(tenant)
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
        response = client.get(
            "/api/v1/supply/materials", params={"page": 1, "page_size": 10}
        )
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
                "min_price": 0,
                "max_price": 1000,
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
            json={"code": "API-CAT-1", "name": "API Category 1"},
        )
        assert response.status_code == 201
        data = response.json()
        assert data["code"] == "API-CAT-1"
        assert data["name"] == "API Category 1"
        assert "id" in data

    def test_create_category_duplicate_returns_409(self, client: TestClient):
        client.post(
            "/api/v1/supply/materials/categories",
            json={"code": "API-CAT-DUP", "name": "First"},
        )
        response = client.post(
            "/api/v1/supply/materials/categories",
            json={"code": "API-CAT-DUP", "name": "Second"},
        )
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "CODE_EXISTS"

    def test_get_category_returns_404_for_unknown(self, client: TestClient):
        response = client.get(
            "/api/v1/supply/materials/categories/nonexistent-id"
        )
        assert response.status_code == 404

    def test_get_category_tree_returns_200(self, client: TestClient):
        response = client.get("/api/v1/supply/materials/categories/tree")
        assert response.status_code == 200
        data = response.json()
        assert "categories" in data

    def test_update_category_returns_200(self, client: TestClient):
        create_resp = client.post(
            "/api/v1/supply/materials/categories",
            json={"code": "API-CAT-UPD", "name": "Original"},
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
            json={"code": "API-CAT-DEL", "name": "To Delete"},
        )
        cat_id = create_resp.json()["id"]
        response = client.delete(
            f"/api/v1/supply/materials/categories/{cat_id}"
        )
        assert response.status_code == 204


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
            json={"code": "API-BR-1", "name": "API Brand 1", "country": "CN"},
        )
        assert response.status_code == 201
        data = response.json()
        assert data["code"] == "API-BR-1"
        assert data["status"] == "active"

    def test_create_brand_duplicate_returns_409(self, client: TestClient):
        client.post(
            "/api/v1/supply/materials/brands",
            json={"code": "API-BR-DUP", "name": "First"},
        )
        response = client.post(
            "/api/v1/supply/materials/brands",
            json={"code": "API-BR-DUP", "name": "Second"},
        )
        assert response.status_code == 409

    def test_get_brand_returns_404_for_unknown(self, client: TestClient):
        response = client.get(
            "/api/v1/supply/materials/brands/nonexistent-id"
        )
        assert response.status_code == 404

    def test_update_brand_returns_200(self, client: TestClient):
        create_resp = client.post(
            "/api/v1/supply/materials/brands",
            json={"code": "API-BR-UPD", "name": "Original"},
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
            json={"code": "API-BR-DEL", "name": "To Delete"},
        )
        brand_id = create_resp.json()["id"]
        response = client.delete(
            f"/api/v1/supply/materials/brands/{brand_id}"
        )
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
        cat_resp = client.post(
            "/api/v1/supply/materials/categories",
            json={"code": "PROD-CAT", "name": "Product Cat"},
        )
        cat_id = cat_resp.json()["id"]
        brand_resp = client.post(
            "/api/v1/supply/materials/brands",
            json={"code": "PROD-BR", "name": "Product Brand"},
        )
        brand_id = brand_resp.json()["id"]

        response = client.post(
            "/api/v1/supply/materials/products",
            json={
                "code": "API-PROD-1",
                "name": "API Product 1",
                "category_id": cat_id,
                "brand_id": brand_id,
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["code"] == "API-PROD-1"
        assert data["status"] == "active"

    def test_create_product_duplicate_code_returns_409(self, client: TestClient):
        cat_resp = client.post(
            "/api/v1/supply/materials/categories",
            json={"code": "P-CAT-DUP", "name": "Cat"},
        )
        cat_id = cat_resp.json()["id"]
        brand_resp = client.post(
            "/api/v1/supply/materials/brands",
            json={"code": "P-BR-DUP", "name": "Brand"},
        )
        brand_id = brand_resp.json()["id"]

        payload = {
            "code": "API-PROD-DUP",
            "name": "Product",
            "category_id": cat_id,
            "brand_id": brand_id,
        }
        client.post("/api/v1/supply/materials/products", json=payload)
        response = client.post("/api/v1/supply/materials/products", json=payload)
        assert response.status_code == 409

    def test_create_product_invalid_category_returns_404(self, client: TestClient):
        brand_resp = client.post(
            "/api/v1/supply/materials/brands",
            json={"code": "BR-NOCAT", "name": "Brand No Cat"},
        )
        response = client.post(
            "/api/v1/supply/materials/products",
            json={
                "code": "BAD-PROD",
                "name": "Bad",
                "category_id": "nonexistent",
                "brand_id": brand_resp.json()["id"],
            },
        )
        assert response.status_code == 404

    def test_get_product_returns_404_for_unknown(self, client: TestClient):
        response = client.get(
            "/api/v1/supply/materials/products/nonexistent-id"
        )
        assert response.status_code == 404


# ===================================================================
# SKU Routes
# ===================================================================
class TestSkuRoutes:
    def _create_product_for_sku(self, client: TestClient) -> str:
        cat_resp = client.post(
            "/api/v1/supply/materials/categories",
            json={"code": "SKU-CAT", "name": "SKU Cat"},
        )
        brand_resp = client.post(
            "/api/v1/supply/materials/brands",
            json={"code": "SKU-BR", "name": "SKU Brand"},
        )
        prod_resp = client.post(
            "/api/v1/supply/materials/products",
            json={
                "code": "SKU-PROD",
                "name": "SKU Product",
                "category_id": cat_resp.json()["id"],
                "brand_id": brand_resp.json()["id"],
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
                "code": "API-SKU-1",
                "name": "API SKU 1",
                "product_id": prod_id,
                "unit": "m",
                "spec": "100x200",
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["code"] == "API-SKU-1"
        assert data["unit"] == "m"

    def test_create_sku_duplicate_returns_409(self, client: TestClient):
        prod_id = self._create_product_for_sku(client)
        payload = {
            "code": "API-SKU-DUP",
            "name": "SKU",
            "product_id": prod_id,
            "unit": "piece",
        }
        client.post("/api/v1/supply/materials/skus", json=payload)
        response = client.post("/api/v1/supply/materials/skus", json=payload)
        assert response.status_code == 409

    def test_create_sku_invalid_product_returns_404(self, client: TestClient):
        response = client.post(
            "/api/v1/supply/materials/skus",
            json={
                "code": "BAD-SKU",
                "name": "Bad SKU",
                "product_id": "nonexistent",
                "unit": "piece",
            },
        )
        assert response.status_code == 404

    def test_get_sku_returns_404_for_unknown(self, client: TestClient):
        response = client.get(
            "/api/v1/supply/materials/skus/nonexistent-id"
        )
        assert response.status_code == 404

    def test_update_sku_returns_200(self, client: TestClient):
        prod_id = self._create_product_for_sku(client)
        create_resp = client.post(
            "/api/v1/supply/materials/skus",
            json={
                "code": "API-SKU-UPD",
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
                "code": "API-SKU-DEL",
                "name": "Delete Me",
                "product_id": prod_id,
                "unit": "piece",
            },
        )
        sku_id = create_resp.json()["id"]
        response = client.delete(
            f"/api/v1/supply/materials/skus/{sku_id}"
        )
        assert response.status_code == 204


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
class TestPriceListRoutes:
    def test_list_price_lists_returns_200(self, client: TestClient):
        response = client.get("/api/v1/supply/price-lists")
        assert response.status_code == 200
        assert isinstance(response.json(), list)

    def test_create_price_list_returns_201(self, client: TestClient):
        response = client.post(
            "/api/v1/supply/price-lists",
            json={
                "code": "API-PL-1",
                "name": "API Price List 1",
                "effective_from": "2026-01-01",
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["code"] == "API-PL-1"
        assert data["status"] == "draft"

    def test_create_price_list_duplicate_returns_409(self, client: TestClient):
        payload = {
            "code": "API-PL-DUP",
            "name": "Duplicate",
            "effective_from": "2026-01-01",
        }
        client.post("/api/v1/supply/price-lists", json=payload)
        response = client.post("/api/v1/supply/price-lists", json=payload)
        assert response.status_code == 409

    def test_get_price_list_returns_404_for_unknown(self, client: TestClient):
        response = client.get(
            "/api/v1/supply/price-lists/nonexistent-id"
        )
        assert response.status_code == 404

    def test_publish_price_list_returns_200(self, client: TestClient):
        create_resp = client.post(
            "/api/v1/supply/price-lists",
            json={
                "code": "API-PL-PUB",
                "name": "To Publish",
                "effective_from": "2026-01-01",
            },
        )
        pl_id = create_resp.json()["id"]
        response = client.post(
            f"/api/v1/supply/price-lists/{pl_id}/publish"
        )
        assert response.status_code == 200
        assert response.json()["status"] == "published"

    def test_archive_price_list_returns_200(self, client: TestClient):
        create_resp = client.post(
            "/api/v1/supply/price-lists",
            json={
                "code": "API-PL-ARCH",
                "name": "To Archive",
                "effective_from": "2026-01-01",
            },
        )
        pl_id = create_resp.json()["id"]
        client.post(f"/api/v1/supply/price-lists/{pl_id}/publish")
        response = client.post(
            f"/api/v1/supply/price-lists/{pl_id}/archive"
        )
        assert response.status_code == 200
        assert response.json()["status"] == "archived"

    def test_list_price_lists_with_status_filter(self, client: TestClient):
        response = client.get(
            "/api/v1/supply/price-lists", params={"status": "draft"}
        )
        assert response.status_code == 200
        for pl in response.json():
            assert pl["status"] == "draft"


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
