from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import Tenant, TenantModuleAccess
from app.domains.material.models import (
    MaterialBrand,
    MaterialCategory,
    MaterialProduct,
    MaterialSku,
)
from app.main import app

TENANT_ID = "tenant-su-materials"


def _make_subject(*, client_id: str = "su-plugin") -> CurrentSubject:
    return CurrentSubject(
        identity_user_id="user-su-materials",
        tenant_id=TENANT_ID,
        membership_id="membership-su-materials",
        session_id="session-su-materials",
        client_id=client_id,
        client_type="plugin" if client_id == "su-plugin" else "web",
        subject_scope="tenant",
        roles=[],
        permissions=["material:read"],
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
            id="product-su",
            tenant_id=TENANT_ID,
            category_id=category.id,
            brand_id=brand.id,
            code="PROD-SU-001",
            name="白橡木饰面板",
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
        db.add_all([category, brand, product, sku])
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
        assert data["items"][0]["brand"]["name"] == "示例品牌"
        assert data["items"][0]["category_path"][0]["name"] == "板材"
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
