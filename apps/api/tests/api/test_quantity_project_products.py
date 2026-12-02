"""项目产品关联在算量明细、更新和匹配统计中的独立 API 回归。"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import Tenant, TenantModuleAccess
from app.domains.material.models import (
    MaterialCategory,
    MaterialPriceList,
    MaterialPriceListItem,
    MaterialProduct,
    MaterialSku,
)
from app.domains.projects.models import Project, ProjectProduct
from app.domains.quantity.models import (
    QuantityComponent,
    QuantityMaterialSnapshot,
    QuantityModelVersion,
    QuantityOperationVersion,
    QuantityPart,
)
from app.domains.quantity.service import QuantityService
from app.main import app

TENANT_ID = "tenant-quantity-products"
PROJECT_ID = "project-quantity-products"
PROJECT_CODE = "XM-QUANTITY-PRODUCTS"
PRODUCT_ID = "catalog-product"
PROJECT_PRODUCT_ID = "project-product"
SKU_ID = "manual-sku"
PRODUCT_FIELDS = {
    "project_product_id": PROJECT_PRODUCT_ID,
    "project_product_code": "ST-03",
    "catalog_code": "CATALOG-03",
    "product_name": "项目选定龙头",
}
PRICE_FIELDS = ("unit_price", "subtotal", "price_list_name")


@pytest.fixture
def quantity_products():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _AuditedBase.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    with sessions() as db:
        db.add_all(
            [
                Tenant(id=TENANT_ID, code="quantity-products", name="测试租户", status="active"),
                Tenant(id="other-tenant", code="other-tenant", name="其他租户", status="active"),
                TenantModuleAccess(
                    id="project-module", tenant_id=TENANT_ID, module_code="project", enabled=True
                ),
                TenantModuleAccess(
                    id="material-module", tenant_id=TENANT_ID, module_code="material", enabled=True
                ),
                Project(
                    id=PROJECT_ID, tenant_id=TENANT_ID, code=PROJECT_CODE, name="选品回归项目"
                ),
                Project(
                    id="other-project", tenant_id=TENANT_ID, code="XM-OTHER", name="其他项目"
                ),
                MaterialCategory(
                    id="category", tenant_id=TENANT_ID, code="category", name="卫浴"
                ),
                MaterialProduct(
                    approval_status="approved",
                    id=PRODUCT_ID,
                    tenant_id=TENANT_ID,
                    category_id="category",
                    code=PRODUCT_FIELDS["catalog_code"],
                    name=PRODUCT_FIELDS["product_name"],
                    status="active",
                ),
                ProjectProduct(
                    id=PROJECT_PRODUCT_ID,
                    tenant_id=TENANT_ID,
                    project_id=PROJECT_ID,
                    product_id=PRODUCT_ID,
                    project_product_code=PRODUCT_FIELDS["project_product_code"],
                ),
                # 人工 SKU 使用另一产品，避免把组件选品误当成 SKU 选型或价格来源。
                MaterialProduct(
                    approval_status="approved",
                    id="sku-product", tenant_id=TENANT_ID, code="SKU-PRODUCT", name="SKU 产品"
                ),
                MaterialSku(
                    id=SKU_ID,
                    tenant_id=TENANT_ID,
                    product_id="sku-product",
                    code="SKU-01",
                    name="人工选定 SKU",
                    unit="个",
                ),
                MaterialPriceList(
                    id="price-list",
                    tenant_id=TENANT_ID,
                    code="PRICES",
                    name="测试价目表",
                    effective_from=date(2020, 1, 1),
                    status="published",
                ),
                MaterialPriceListItem(
                    id="price-item",
                    tenant_id=TENANT_ID,
                    price_list_id="price-list",
                    sku_id=SKU_ID,
                    unit_price=Decimal("99.00"),
                ),
            ]
        )
        db.commit()

    subject = CurrentSubject(
        identity_user_id="operator",
        tenant_id=TENANT_ID,
        membership_id="membership",
        session_id="session",
        client_id="su-plugin",
        client_type="plugin",
        subject_scope="tenant",
        roles=[],
        permissions=["quantity:read", "quantity:write", "quantity:ingest"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )

    def override_db():
        with sessions() as db:
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise

    previous_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = lambda: subject
    client = TestClient(app)
    try:
        yield SimpleNamespace(client=client, sessions=sessions, subject=subject)
    finally:
        client.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)
        engine.dispose()


def _ingest(env, component_links, version="v1"):
    payload = {
        "protocol_version": 2,
        "idempotency_key": f"project-product-{version}",
        "project": {"code": PROJECT_CODE, "name": "选品回归项目"},
        "model_key": "model-project-products",
        "source_version": version,
        "components": [
            {
                "code": f"component-{code}",
                "name": f"组件 {code}",
                "component_type": "fixture",
                "project_product_id": link,
                "parts": [
                    {
                        "code": code,
                        "name": f"部品 {code}",
                        "quantity": 2,
                        "unit": "个",
                        "material_tag": "五金",
                    }
                ],
            }
            for code, link in component_links
        ],
    }
    response = env.client.post("/api/v1/su/quantities", json=payload)
    assert response.status_code == 200, response.text
    result = response.json()
    with env.sessions() as db:
        operation = QuantityService(db).get_initial_operation_version(
            TENANT_ID, result["model_version_id"]
        )
        part_ids = {
            part.code: part.id
            for part in db.scalars(
                select(QuantityPart).where(
                    QuantityPart.model_version_id == result["model_version_id"]
                )
            )
        }
        operation_id = operation.id
    return SimpleNamespace(**result, operation_id=operation_id, part_ids=part_ids)


def _detail(env, ingested, operation_id=None):
    response = env.client.get(
        f"/api/v1/supply/quantities/{ingested.sheet_id}",
        params={"operation_version_id": operation_id} if operation_id else {},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _patch(env, ingested, code, **changes):
    response = env.client.patch(
        f"/api/v1/supply/quantities/{ingested.sheet_id}/operation-versions/"
        f"{ingested.operation_id}/parts/{ingested.part_ids[code]}",
        json=changes,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _listing(env, ingested):
    response = env.client.get("/api/v1/supply/quantities")
    assert response.status_code == 200, response.text
    return next(item for item in response.json()["items"] if item["id"] == ingested.sheet_id)


def _assert_product_fields(part, present=True):
    for field, expected in PRODUCT_FIELDS.items():
        assert part.get(field) == (expected if present else None), (field, part)


def _assert_match_counts(item, total, matched):
    assert item["part_count"] == total
    assert item["matched_part_count"] == matched
    assert item["unmatched_part_count"] == total - matched
    assert item["match_rate"] == (round(matched / total * 100) if total else 0)


def test_ingested_product_and_sku_matches_are_unioned_without_double_counting(quantity_products):
    env = quantity_products
    ingested = _ingest(
        env,
        [
            ("product-only", PROJECT_PRODUCT_ID),
            ("sku-only", None),
            ("both", PROJECT_PRODUCT_ID),
            ("neither", None),
        ],
    )
    with env.sessions() as db:
        assert db.query(QuantityMaterialSnapshot).count() == 0
        assert db.query(MaterialSku).filter_by(product_id=PRODUCT_ID).count() == 0
    initial = {part["code"]: part for part in _detail(env, ingested)["parts"]}
    for code in ("product-only", "both"):
        _assert_product_fields(initial[code])
        assert initial[code].get("mapped_sku_id") is None
        assert all(initial[code].get(field) is None for field in PRICE_FIELDS)
    for code in ("sku-only", "neither"):
        _assert_product_fields(initial[code], present=False)
    with env.sessions() as db:
        assert db.query(QuantityMaterialSnapshot).count() == 0

    for code in ("sku-only", "both"):
        patched = _patch(env, ingested, code, sku_id=SKU_ID)
        _assert_product_fields(patched, present=code == "both")
        assert patched["mapped_sku_id"] == SKU_ID
    patched_product = _patch(env, ingested, "product-only", quantity=3, notes="仅调整数量")
    _assert_product_fields(patched_product)
    assert patched_product.get("mapped_sku_id") is None
    assert all(patched_product.get(field) is None for field in PRICE_FIELDS)

    parts = {part["code"]: part for part in _detail(env, ingested)["parts"]}
    assert parts["product-only"]["quantity"] == "3.0000"
    assert parts["sku-only"]["mapped_sku_id"] == SKU_ID
    assert parts["both"]["mapped_sku_name"] == "人工选定 SKU"
    _assert_product_fields(parts["both"])
    _assert_match_counts(_listing(env, ingested), total=4, matched=3)


def test_existing_component_link_needs_no_reingest_or_automatic_sku_snapshot(quantity_products):
    env = quantity_products
    ingested = _ingest(env, [("legacy-part", None)])
    with env.sessions() as db:
        component = db.scalar(
            select(QuantityComponent).where(
                QuantityComponent.model_version_id == ingested.model_version_id
            )
        )
        component.project_product_id = PROJECT_PRODUCT_ID
        # 旧记录只在 component 上存过关联，没有可回放的 payload，也没有运营快照。
        db.get(QuantityModelVersion, ingested.model_version_id).payload_json = None
        db.add(
            MaterialSku(
                id="available-product-sku",
                tenant_id=TENANT_ID,
                product_id=PRODUCT_ID,
                code="AVAILABLE-SKU",
                name="可选但未经人工选择的 SKU",
                unit="个",
            )
        )
        db.add(
            MaterialPriceListItem(
                id="available-price",
                tenant_id=TENANT_ID,
                price_list_id="price-list",
                sku_id="available-product-sku",
                unit_price=Decimal("500.00"),
            )
        )
        db.commit()
    env.subject.permissions.append("quantity:price:read")

    part = _detail(env, ingested)["parts"][0]
    _assert_product_fields(part)
    assert part.get("mapped_sku_id") is None
    assert all(part.get(field) is None for field in PRICE_FIELDS)
    _assert_match_counts(_listing(env, ingested), total=1, matched=1)
    with env.sessions() as db:
        assert db.query(QuantityMaterialSnapshot).count() == 0
        assert db.query(QuantityModelVersion).count() == 1


@pytest.mark.parametrize("has_sku", [False, True], ids=["without-sku", "with-sku"])
@pytest.mark.parametrize(
    "invalidity",
    [
        "mapping_deleted",
        "product_deleted",
        "product_inactive",
        "project_deleted",
        "mapping_other_tenant",
        "product_other_tenant",
        "project_other_tenant",
        "other_project",
    ],
)
def test_invalid_product_links_are_hidden_and_do_not_add_matches(
    quantity_products, invalidity, has_sku
):
    env = quantity_products
    ingested = _ingest(env, [("part", PROJECT_PRODUCT_ID)])
    if has_sku:
        _patch(env, ingested, "part", sku_id=SKU_ID)
    with env.sessions() as db:
        mapping = db.get(ProjectProduct, PROJECT_PRODUCT_ID)
        product = db.get(MaterialProduct, PRODUCT_ID)
        project = db.get(Project, PROJECT_ID)
        if invalidity == "mapping_deleted":
            mapping.deleted_at = datetime.now(UTC)
        elif invalidity == "product_deleted":
            product.deleted_at = datetime.now(UTC)
        elif invalidity == "product_inactive":
            product.status = "discontinued"
        elif invalidity == "project_deleted":
            project.deleted_at = datetime.now(UTC)
        elif invalidity == "mapping_other_tenant":
            mapping.tenant_id = "other-tenant"
        elif invalidity == "product_other_tenant":
            product.tenant_id = "other-tenant"
        elif invalidity == "project_other_tenant":
            project.tenant_id = "other-tenant"
        elif invalidity == "other_project":
            mapping.project_id = "other-project"
        db.commit()

    part = _detail(env, ingested)["parts"][0]
    _assert_product_fields(part, present=False)
    assert part.get("mapped_sku_id") == (SKU_ID if has_sku else None)
    _assert_match_counts(_listing(env, ingested), total=1, matched=int(has_sku))
    patched = _patch(env, ingested, "part", notes="关联失效后仍可编辑数量备注")
    _assert_product_fields(patched, present=False)
    assert patched.get("mapped_sku_id") == (SKU_ID if has_sku else None)
    _assert_match_counts(_listing(env, ingested), total=1, matched=int(has_sku))


def test_product_without_category_remains_a_valid_match(quantity_products):
    env = quantity_products
    with env.sessions() as db:
        db.get(MaterialProduct, PRODUCT_ID).category_id = None
        db.commit()
    ingested = _ingest(env, [("part", PROJECT_PRODUCT_ID)])

    _assert_product_fields(_detail(env, ingested)["parts"][0])
    _assert_product_fields(_patch(env, ingested, "part", quantity=3))
    _assert_match_counts(_listing(env, ingested), total=1, matched=1)


@pytest.mark.parametrize("has_category", [True, False], ids=["with-category", "no-category"])
def test_sync_record_detail_shows_product_link_regardless_of_category(
    quantity_products, has_category
):
    env = quantity_products
    if not has_category:
        with env.sessions() as db:
            db.get(MaterialProduct, PRODUCT_ID).category_id = None
            db.commit()
    ingested = _ingest(env, [("part", PROJECT_PRODUCT_ID)])

    response = env.client.get(
        f"/api/v1/supply/quantities/sync-records/{ingested.model_version_id}"
    )
    assert response.status_code == 200, response.text
    component = response.json()["payload"]["model"][0]
    for field, expected in PRODUCT_FIELDS.items():
        assert component.get(field) == expected, (field, component)
    assert component.get("category_name") == ("卫浴" if has_category else None)


def test_selected_operation_uses_its_own_model_product_links(quantity_products):
    env = quantity_products
    first = _ingest(env, [("same-part", PROJECT_PRODUCT_ID)], version="v1")
    second = _ingest(env, [("same-part", None)], version="v2")
    assert first.sheet_id == second.sheet_id
    assert first.part_ids["same-part"] != second.part_ids["same-part"]
    with env.sessions() as db:
        # 旧模型即使运营版本号较大，也不能成为新模型默认选品的来源。
        db.get(QuantityOperationVersion, first.operation_id).version_no = 9
        db.commit()

    old_part = _detail(env, first, operation_id=first.operation_id)["parts"][0]
    _assert_product_fields(old_part)
    assert old_part["id"] == first.part_ids["same-part"]
    current_part = _detail(env, second)["parts"][0]
    _assert_product_fields(current_part, present=False)
    assert current_part["id"] == second.part_ids["same-part"]
    _assert_match_counts(_listing(env, second), total=1, matched=0)
    _assert_product_fields(_patch(env, first, "same-part", notes="编辑旧版本"))
    _assert_product_fields(
        _detail(env, second, operation_id=second.operation_id)["parts"][0], present=False
    )
    _assert_match_counts(_listing(env, second), total=1, matched=0)


@pytest.mark.parametrize("can_read_price", [False, True], ids=["redacted", "price-reader"])
def test_product_fields_do_not_bypass_price_permissions(quantity_products, can_read_price):
    env = quantity_products
    ingested = _ingest(env, [("product-only", PROJECT_PRODUCT_ID), ("both", PROJECT_PRODUCT_ID)])
    _patch(env, ingested, "both", sku_id=SKU_ID)
    if can_read_price:
        env.subject.permissions.append("quantity:price:read")

    detail = _detail(env, ingested)
    parts = {part["code"]: part for part in detail["parts"]}
    for part in parts.values():
        _assert_product_fields(part)
    assert parts["product-only"].get("mapped_sku_id") is None
    assert all(parts["product-only"].get(field) is None for field in PRICE_FIELDS)
    listing = _listing(env, ingested)
    _assert_match_counts(listing, total=2, matched=2)
    if can_read_price:
        assert parts["both"]["unit_price"] == "99.00"
        assert parts["both"]["subtotal"] == "198.00"
        assert parts["both"]["price_list_name"] == "测试价目表"
        assert detail["total_amount"] == "198.00"
        assert listing["total_amount"] == "198.00"
    else:
        assert "total_amount" not in detail
        assert "total_amount" not in listing
        assert all(field not in part for part in parts.values() for field in PRICE_FIELDS)
        patched = _patch(env, ingested, "both", notes="无价格权限更新备注")
        _assert_product_fields(patched)
        assert all(patched.get(field) is None for field in PRICE_FIELDS)
