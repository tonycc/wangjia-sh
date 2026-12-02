from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.brand_party.models import BrandParty, BrandPartyAccount
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import IdentityUser, Tenant, TenantModuleAccess
from app.domains.material.models import (
    MaterialBrand,
    MaterialCategory,
    MaterialProduct,
    MaterialSku,
)
from app.main import app

TENANT_ID = "tenant-su-materials"


def _make_subject(
    *,
    client_id: str = "su-plugin",
    identity_user_id: str = "user-su-materials",
    roles: list[str] | None = None,
    permissions: list[str] | None = None,
) -> CurrentSubject:
    return CurrentSubject(
        identity_user_id=identity_user_id,
        tenant_id=TENANT_ID,
        membership_id="membership-su-materials",
        session_id="session-su-materials",
        client_id=client_id,
        client_type="plugin" if client_id == "su-plugin" else "web",
        subject_scope="tenant",
        roles=roles or [],
        permissions=permissions or ["material:read"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


def _seed_data(session_factory) -> None:
    with session_factory() as db:
        db.add(Tenant(id=TENANT_ID, code=TENANT_ID, name="SU Materials", status="active"))
        db.add(
            TenantModuleAccess(
                id=str(uuid4()),
                tenant_id=TENANT_ID,
                module_code="material",
                enabled=True,
            )
        )
        category = MaterialCategory(
            id="cat-su-board",
            tenant_id=TENANT_ID,
            code="board",
            name="板材",
        )
        brand = MaterialBrand(
            id="brand-su",
            tenant_id=TENANT_ID,
            code="BRAND-SU",
            name="示例品牌",
            status="active",
        )
        product = MaterialProduct(
            approval_status="approved",
            id="product-su",
            tenant_id=TENANT_ID,
            category_id=category.id,
            brand_id=brand.id,
            code="PROD-SU-001",
            name="白橡木饰面板",
            model="BX-18MM-PRO",
            status="active",
        )
        sku = MaterialSku(
            id="sku-su",
            tenant_id=TENANT_ID,
            product_id=product.id,
            code="SKU-SU-001",
            name="白橡木饰面板 18mm",
            spec="1220x2440x18mm",
            unit="piece",
            status="active",
        )
        design_user = IdentityUser(
            id="user-design-supplier",
            email="design-su@example.com",
            username="design-su",
            password_hash="test-hash",
            display_name="设计供应商",
            status="active",
        )
        product_supplier_user = IdentityUser(
            id="user-product-supplier",
            email="product-su@example.com",
            username="product-su",
            password_hash="test-hash",
            display_name="产品供应商",
            status="active",
        )
        design_party = BrandParty(
            id="party-design",
            tenant_id=TENANT_ID,
            name="某设计院",
            supplier_category="design",
            status="active",
        )
        product_party = BrandParty(
            id="party-product",
            tenant_id=TENANT_ID,
            name="某产品厂",
            supplier_category="product",
            status="active",
        )
        own_brand = MaterialBrand(
            id="brand-own",
            tenant_id=TENANT_ID,
            brand_party_id=product_party.id,
            code="BRAND-OWN",
            name="自有品牌",
            status="active",
        )
        own_product = MaterialProduct(
            approval_status="approved",
            id="product-own",
            tenant_id=TENANT_ID,
            category_id=category.id,
            brand_id=own_brand.id,
            code="PROD-OWN-001",
            name="自有木门",
            model="DOOR-900",
            status="active",
        )
        own_sku = MaterialSku(
            id="sku-own",
            tenant_id=TENANT_ID,
            product_id=own_product.id,
            code="SKU-OWN-001",
            name="自有木门标准款",
            spec="900x2100mm",
            unit="套",
            status="active",
        )
        db.add_all(
            [
                category,
                brand,
                product,
                sku,
                design_user,
                product_supplier_user,
                design_party,
                product_party,
                BrandPartyAccount(
                    id="bpa-design",
                    tenant_id=TENANT_ID,
                    brand_party_id=design_party.id,
                    identity_user_id=design_user.id,
                    is_admin=True,
                    status="active",
                ),
                BrandPartyAccount(
                    id="bpa-product",
                    tenant_id=TENANT_ID,
                    brand_party_id=product_party.id,
                    identity_user_id=product_supplier_user.id,
                    is_admin=True,
                    status="active",
                ),
                own_brand,
                own_product,
                own_sku,
            ]
        )
        db.commit()


def _client_with_subject(subject: CurrentSubject) -> TestClient:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    _seed_data(Session)

    def override_db():
        with Session() as db:
            yield db

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = lambda: subject
    return TestClient(app)


def test_su_plugin_can_search_materials_for_product_codes():
    client = _client_with_subject(_make_subject())
    try:
        response = client.get("/api/v1/su/materials", params={"keyword": "SKU-SU"})
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["code"] == "SKU-SU-001"
        assert data["items"][0]["product"]["code"] == "PROD-SU-001"
        assert data["items"][0]["product"]["model"] == "BX-18MM-PRO"
        assert data["items"][0]["brand"]["name"] == "示例品牌"
        assert data["items"][0]["category_path"][0]["name"] == "板材"

        by_model = client.get("/api/v1/su/materials", params={"keyword": "BX-18MM-PRO"})
        assert by_model.status_code == 200
        assert [item["code"] for item in by_model.json()["items"]] == ["SKU-SU-001"]

        by_product_code = client.get("/api/v1/su/materials", params={"keyword": "PROD-SU-001"})
        assert by_product_code.status_code == 200
        assert [item["code"] for item in by_product_code.json()["items"]] == ["SKU-SU-001"]
    finally:
        app.dependency_overrides.clear()


def test_su_material_search_allows_design_supplier_to_read_full_tenant_catalog():
    client = _client_with_subject(
        _make_subject(
            identity_user_id="user-design-supplier",
            roles=["design-supplier"],
            permissions=["material:read", "material:own:write"],
        )
    )
    try:
        response = client.get("/api/v1/su/materials")
        assert response.status_code == 200
        codes = {item["code"] for item in response.json()["items"]}
        assert codes == {"SKU-SU-001", "SKU-OWN-001"}
    finally:
        app.dependency_overrides.clear()


def test_su_material_search_keeps_product_supplier_scoped_to_own_brands():
    client = _client_with_subject(
        _make_subject(
            identity_user_id="user-product-supplier",
            roles=["brand-party"],
            permissions=["material:read", "material:own:write"],
        )
    )
    try:
        response = client.get("/api/v1/su/materials")
        assert response.status_code == 200
        codes = {item["code"] for item in response.json()["items"]}
        assert codes == {"SKU-OWN-001"}
    finally:
        app.dependency_overrides.clear()


def test_su_material_search_rejects_disabled_design_supplier():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _AuditedBase.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    _seed_data(session_factory)
    with session_factory() as db:
        party = db.get(BrandParty, "party-design")
        assert party is not None
        party.status = "disabled"
        db.commit()

    def override_db():
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = lambda: _make_subject(
        identity_user_id="user-design-supplier",
        roles=["design-supplier"],
        permissions=["material:read", "material:own:write"],
    )
    try:
        response = TestClient(app).get("/api/v1/su/materials")
        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "CATALOG_SCOPE_DENIED"
    finally:
        app.dependency_overrides.clear()


def test_su_material_search_rejects_non_su_client():
    client = _client_with_subject(_make_subject(client_id="supply-web"))
    try:
        response = client.get("/api/v1/su/materials")
        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "WRONG_CLIENT"
    finally:
        app.dependency_overrides.clear()
