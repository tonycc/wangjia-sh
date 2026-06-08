"""
Route tests for POST /api/v1/supply/quotes/{quote_id}/bom/{item_id}/mapping.

Verifies: 200 with valid SKU, 404 for not found, 403 without permission,
401 without auth, and error response format.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import AppClient, Tenant
from app.domains.material.models import (
    MaterialBrand,
    MaterialCategory,
    MaterialPriceList,
    MaterialPriceListItem,
    MaterialProduct,
    MaterialSku,
)
from app.domains.quote.models import (
    BomItem,
    QuoteImport,
    QuoteProject,
    QuoteScene,
)
from app.main import app

TENANT_ID = "test-tenant-quote"
TENANT_B_ID = "test-tenant-b-quote"
MATERIAL_SKU_ID = "mat-sku-for-mapping"  # Fixed ID for easy reference
MATERIAL_SKU_ID_TENANT_B = "mat-sku-tenant-b"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _make_subject(
    *,
    tenant_id: str = TENANT_ID,
    permissions: list[str] | None = None,
) -> CurrentSubject:
    defaults = [
        "quote:read",
        "quote:write",
    ]
    return CurrentSubject(
        identity_user_id="test-user-id",
        tenant_id=tenant_id,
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


def _seed_tenant_data(session: Session, tenant_id: str = TENANT_ID) -> dict:
    """Seed a project with import + scene + bom item for a tenant.

    Returns dict with project_id and item_id.
    """
    proj_id = str(uuid4())
    import_id = str(uuid4())

    project = QuoteProject(
        id=proj_id,
        tenant_id=tenant_id,
        code="Q-MAP-RT",
        name="Mapping Route Test",
        client_name="Mapping Client",
        address="123 Mapping Ln",
        status="active",
        created_by="test-user-id",
        updated_by="test-user-id",
    )
    session.add(project)

    imp = QuoteImport(
        id=import_id,
        tenant_id=tenant_id,
        quote_project_id=proj_id,
        idempotency_key=f"idem-map-rt-{tenant_id}",
        status="active",
        protocol_version="1.0",
        plugin_version="2.0",
        su_version="2025.1",
        created_by="test-user-id",
        updated_by="test-user-id",
    )
    session.add(imp)

    scene = QuoteScene(
        id=str(uuid4()),
        tenant_id=tenant_id,
        import_id=import_id,
        code="test_scene",
        name="Test Scene",
        area_m2=Decimal("10.00"),
        sort_order=1,
        created_by="test-user-id",
        updated_by="test-user-id",
    )
    session.add(scene)
    session.flush()

    bom = BomItem(
        id=str(uuid4()),
        tenant_id=tenant_id,
        scene_id=scene.id,
        import_id=import_id,
        surface_type="wall",
        material_tag="test_material",
        quantity=Decimal("100.0"),
        unit="m2",
        mapped_sku_id=None,
        sku_code_snapshot=None,
        sku_name_snapshot=None,
        brand_name_snapshot=None,
        unit_price_snapshot=None,
        price_list_id_snapshot=None,
        created_by="test-user-id",
        updated_by="test-user-id",
    )
    session.add(bom)
    session.flush()

    return {"project_id": proj_id, "item_id": bom.id, "import_id": import_id}


def _seed_material_data(session: Session, tenant_id: str, sku_id: str, sku_code: str) -> None:
    """Create a full material hierarchy with published price for the tenant."""
    cat = MaterialCategory(
        id=str(uuid4()),
        tenant_id=tenant_id,
        code="CAT-RT-MAP",
        name="Route Test Category",
        sort_order=1,
    )
    session.add(cat)

    brand = MaterialBrand(
        id=str(uuid4()),
        tenant_id=tenant_id,
        code="BR-RT-MAP",
        name="Route Test Brand",
        status="active",
    )
    session.add(brand)

    product = MaterialProduct(
        id=str(uuid4()),
        tenant_id=tenant_id,
        code="PROD-RT-MAP",
        name="Route Test Product",
        category_id=cat.id,
        brand_id=brand.id,
        status="active",
    )
    session.add(product)

    sku = MaterialSku(
        id=sku_id,
        tenant_id=tenant_id,
        code=sku_code,
        name=f"SKU {sku_code}",
        product_id=product.id,
        unit="piece",
        status="active",
    )
    session.add(sku)

    today = date.today()
    pl = MaterialPriceList(
        id=str(uuid4()),
        tenant_id=tenant_id,
        code="PL-RT-MAP",
        name="Route Test Price List",
        effective_from=today,
        effective_to=None,
        status="published",
    )
    session.add(pl)

    pli = MaterialPriceListItem(
        id=str(uuid4()),
        tenant_id=tenant_id,
        price_list_id=pl.id,
        sku_id=sku.id,
        unit_price=Decimal("35.00"),
        currency="CNY",
    )
    session.add(pli)


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------
@pytest.fixture
def client() -> TestClient:
    """Return a TestClient with auth and DB dependencies overridden,
    seeded with a test project and material SKU for each tenant."""

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    _AuditedBase.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)

    # Seed test data
    with SessionLocal() as seed_session:
        for t_id in [TENANT_ID, TENANT_B_ID]:
            existing = seed_session.get(Tenant, t_id)
            if existing is None:
                seed_session.add(
                    Tenant(
                        id=t_id,
                        code=t_id,
                        name=f"Test Tenant {t_id}",
                        status="active",
                    )
                )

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

        # Seed project + bom for tenant A
        _seed_tenant_data(seed_session, TENANT_ID)
        # Seed project + bom for tenant B
        _seed_tenant_data(seed_session, TENANT_B_ID)

        # Seed material data with fixed SKU ID per tenant
        _seed_material_data(seed_session, TENANT_ID, MATERIAL_SKU_ID, "SKU-RT-A")
        _seed_material_data(seed_session, TENANT_B_ID, MATERIAL_SKU_ID_TENANT_B, "SKU-RT-B")

        seed_session.commit()

    app.dependency_overrides[get_db_session] = _override_db_session(SessionLocal)
    app.dependency_overrides[require_subject] = _override_require_subject

    yield TestClient(app)
    app.dependency_overrides.clear()


def _override_require_subject():
    """Return a current subject with all quote permissions."""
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


# ===================================================================
# Happy Path
# ===================================================================
class TestMapBomToSkuRoute:
    def test_map_sku_returns_200(self, client: TestClient):
        """POST mapping with valid SKU returns 200 with snapshot fields."""
        # Get project and bom item from the list
        list_resp = client.get("/api/v1/supply/quotes")
        project_id = list_resp.json()["items"][0]["id"]
        detail = client.get(f"/api/v1/supply/quotes/{project_id}").json()
        item_id = detail["scenes"][0]["bom_items"][0]["id"]

        response = client.post(
            f"/api/v1/supply/quotes/{project_id}/bom/{item_id}/mapping",
            json={"sku_id": MATERIAL_SKU_ID},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["mapped_sku_id"] == MATERIAL_SKU_ID
        assert data["sku_code_snapshot"] == "SKU-RT-A"
        assert data["sku_name_snapshot"] == "SKU SKU-RT-A"
        assert data["brand_name_snapshot"] == "Route Test Brand"
        assert data["unit_price_snapshot"] is not None
        assert data["subtotal"] is not None

    def test_map_sku_with_notes(self, client: TestClient):
        """Mapping should preserve existing notes."""
        list_resp = client.get("/api/v1/supply/quotes")
        project_id = list_resp.json()["items"][0]["id"]

        # First set notes on the bom item
        detail = client.get(f"/api/v1/supply/quotes/{project_id}").json()
        item_id = detail["scenes"][0]["bom_items"][0]["id"]

        client.patch(
            f"/api/v1/supply/quotes/{project_id}/bom/{item_id}",
            json={"notes": "Keep these notes"},
        )

        # Now map
        response = client.post(
            f"/api/v1/supply/quotes/{project_id}/bom/{item_id}/mapping",
            json={"sku_id": MATERIAL_SKU_ID},
        )
        assert response.status_code == 200
        assert response.json()["notes"] == "Keep these notes"


# ===================================================================
# Error Cases
# ===================================================================
class TestMapBomToSkuRouteErrors:
    def test_sku_not_found_404(self, client: TestClient):
        """Non-existent SKU returns 404."""
        list_resp = client.get("/api/v1/supply/quotes")
        project_id = list_resp.json()["items"][0]["id"]
        detail = client.get(f"/api/v1/supply/quotes/{project_id}").json()
        item_id = detail["scenes"][0]["bom_items"][0]["id"]

        response = client.post(
            f"/api/v1/supply/quotes/{project_id}/bom/{item_id}/mapping",
            json={"sku_id": "nonexistent-sku-id"},
        )
        assert response.status_code == 404
        detail = response.json()["detail"]
        assert detail["code"] == "NOT_FOUND"

    def test_bom_item_not_found_404(self, client: TestClient):
        """Non-existent BoM item returns 404."""
        list_resp = client.get("/api/v1/supply/quotes")
        project_id = list_resp.json()["items"][0]["id"]

        response = client.post(
            f"/api/v1/supply/quotes/{project_id}/bom/nonexistent-bom/mapping",
            json={"sku_id": MATERIAL_SKU_ID},
        )
        assert response.status_code == 404

    def test_quote_not_found_404(self, client: TestClient):
        """Non-existent quote returns 404."""
        response = client.post(
            "/api/v1/supply/quotes/nonexistent-quote/bom/some-bom/mapping",
            json={"sku_id": MATERIAL_SKU_ID},
        )
        assert response.status_code == 404


# ===================================================================
# Auth / Permission Tests
# ===================================================================
class TestMapBomToSkuRouteAuth:
    def test_requires_quote_write_permission(self):
        """Without quote:write permission, returns 403."""
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        _AuditedBase.metadata.create_all(engine)
        SessionLocal = sessionmaker(bind=engine)

        with SessionLocal() as seed_session:
            for t_id in [TENANT_ID]:
                seed_session.add(
                    Tenant(id=t_id, code=t_id, name=f"Test Tenant {t_id}", status="active")
                )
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
            seedded = _seed_tenant_data(seed_session, TENANT_ID)
            _seed_material_data(seed_session, TENANT_ID, MATERIAL_SKU_ID, "SKU-RT-A")
            seed_session.commit()
            proj_id = seedded["project_id"]
            item_id = seedded["item_id"]

        app.dependency_overrides[get_db_session] = _override_db_session(SessionLocal)
        # Override require_subject with read-only permissions
        def _readonly_subject():
            return _make_subject(permissions=["quote:read"])
        app.dependency_overrides[require_subject] = _readonly_subject

        try:
            client_no_write = TestClient(app)
            response = client_no_write.post(
                f"/api/v1/supply/quotes/{proj_id}/bom/{item_id}/mapping",
                json={"sku_id": MATERIAL_SKU_ID},
            )
            # require_permission("quote:write") should fail with 403
            assert response.status_code == 403
        finally:
            app.dependency_overrides.clear()

    def test_requires_auth(self):
        """Without auth, returns 401 or 403."""
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        _AuditedBase.metadata.create_all(engine)
        SessionLocal = sessionmaker(bind=engine)

        app.dependency_overrides[get_db_session] = _override_db_session(SessionLocal)
        # Do NOT override require_subject

        try:
            client_no_auth = TestClient(app)
            response = client_no_auth.post(
                "/api/v1/supply/quotes/some-id/bom/some-bom/mapping",
                json={"sku_id": "some-sku"},
            )
            assert response.status_code in (401, 403)
        finally:
            app.dependency_overrides.clear()
