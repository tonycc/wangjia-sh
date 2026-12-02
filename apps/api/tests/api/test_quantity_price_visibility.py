from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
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
    MaterialPriceList,
    MaterialPriceListItem,
    MaterialProduct,
    MaterialSku,
)
from app.domains.quantity import router as quantity_router
from app.domains.quantity.service import QuantityService
from app.domains.quantity.su_schemas import SuQuantityPayload
from app.main import app


def _subject(permissions: list[str]) -> CurrentSubject:
    return CurrentSubject(
        identity_user_id="user-1",
        tenant_id="tenant-price",
        membership_id="membership-1",
        session_id="session-1",
        client_id="admin-web",
        client_type="web",
        subject_scope="tenant",
        roles=[],
        permissions=permissions,
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


def _seed_quantity_with_price(db) -> str:
    db.add(Tenant(id="tenant-price", code="tenant-price", name="T", status="active"))
    db.add(
        TenantModuleAccess(
            id=str(uuid4()), tenant_id="tenant-price", module_code="project", enabled=True
        )
    )
    category = MaterialCategory(id="cat", tenant_id="tenant-price", code="cat", name="分类")
    brand = MaterialBrand(id="brand", tenant_id="tenant-price", code="brand", name="品牌")
    product = MaterialProduct(
        approval_status="approved",
        id="product",
        tenant_id="tenant-price",
        category_id="cat",
        brand_id="brand",
        code="product",
        name="产品",
    )
    sku = MaterialSku(
        id="sku", tenant_id="tenant-price", product_id="product", code="sku", name="物料", unit="套"
    )
    price_list = MaterialPriceList(
        id="price-list",
        tenant_id="tenant-price",
        code="price-list",
        name="运营价目表",
        effective_from=date(2026, 1, 1),
        status="published",
    )
    db.add_all(
        [
            category,
            brand,
            product,
            sku,
            price_list,
            MaterialPriceListItem(
                id="price-item",
                tenant_id="tenant-price",
                price_list_id="price-list",
                sku_id="sku",
                unit_price=Decimal("99.00"),
            ),
        ]
    )
    service = QuantityService(db)
    result = service.ingest(
        "tenant-price",
        SuQuantityPayload.model_validate(
            {
                "protocol_version": 2,
                "idempotency_key": "price-model",
                "project": {"code": "XM-PRICE", "name": "价格权限项目"},
                "model_key": "model-price",
                "source_version": "v1",
                "components": [
                    {
                        "code": "component-1",
                        "name": "组件",
                        "component_type": "cabinet",
                        "parts": [
                            {
                                "code": "part-1",
                                "name": "部品",
                                "quantity": 2,
                                "unit": "套",
                                "material_tag": "wood",
                            }
                        ],
                    }
                ],
            }
        ),
    )
    operation = service.get_initial_operation_version("tenant-price", result["model_version_id"])
    part = service.get_model_parts("tenant-price", result["model_version_id"])[0]
    service.update_part("tenant-price", operation.id, part.id, "sku", None, None, _subject([]))
    db.commit()
    return result["sheet_id"]


def test_price_fields_are_only_returned_to_price_read_subjects():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        sheet_id = _seed_quantity_with_price(db)

    def override_db():
        with Session() as db:
            yield db

    app.dependency_overrides[get_db_session] = override_db
    try:
        client = TestClient(app)
        app.dependency_overrides[require_subject] = lambda: _subject(["quantity:read"])
        designer = client.get(f"/api/v1/supply/quantities/{sheet_id}")
        assert designer.status_code == 200
        assert "unit_price" not in designer.text
        assert "subtotal" not in designer.text
        assert "price_list_name" not in designer.text
        assert "total_amount" not in designer.text

        app.dependency_overrides[require_subject] = lambda: _subject(
            ["quantity:read", "quantity:price:read"]
        )
        operator = client.get(f"/api/v1/supply/quantities/{sheet_id}")
        assert operator.status_code == 200
        assert operator.json()["parts"][0]["unit_price"] == "99.00"
        assert operator.json()["parts"][0]["subtotal"] == "198.00"
        assert operator.json()["total_amount"] == "198.00"
    finally:
        app.dependency_overrides.clear()


def test_only_price_read_subject_can_request_priced_export(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        sheet_id = _seed_quantity_with_price(db)
        operation_id = QuantityService(db).get_operation_versions("tenant-price", sheet_id)[0].id

    def override_db():
        with Session() as db:
            yield db

    monkeypatch.setattr(
        quantity_router.export_quantity,
        "delay",
        lambda *_: type("Task", (), {"id": "task-1"})(),
    )
    app.dependency_overrides[get_db_session] = override_db
    try:
        client = TestClient(app)
        app.dependency_overrides[require_subject] = lambda: _subject(
            ["quantity:read", "quantity:export"]
        )
        denied = client.post(
            f"/api/v1/supply/quantities/{sheet_id}/exports",
            json={"operation_version_id": operation_id, "include_prices": True},
        )
        assert denied.status_code == 403

        app.dependency_overrides[require_subject] = lambda: _subject(
            ["quantity:read", "quantity:export", "quantity:price:read"]
        )
        accepted = client.post(
            f"/api/v1/supply/quantities/{sheet_id}/exports",
            json={"operation_version_id": operation_id, "include_prices": True},
        )
        assert accepted.status_code == 202
        assert accepted.json()["include_prices"] is True
    finally:
        app.dependency_overrides.clear()
