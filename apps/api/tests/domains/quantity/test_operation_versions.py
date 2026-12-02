from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.domains.identity.base import _AuditedBase
from app.domains.material.models import (
    MaterialBrand,
    MaterialCategory,
    MaterialPriceList,
    MaterialPriceListItem,
    MaterialProduct,
    MaterialSku,
)
from app.domains.quantity.models import QuantityFace, QuantityMaterialSnapshot
from app.domains.quantity.service import QuantityService
from app.domains.quantity.su_schemas import SuQuantityPayload


@dataclass
class Subject:
    identity_user_id: str = "operator-1"
    tenant_id: str = "tenant-op"
    membership_id: str = "membership-1"
    client_id: str = "admin-web"
    client_type: str = "web"


def _payload(idempotency_key: str, source_version: str, quantity: int = 1) -> SuQuantityPayload:
    return SuQuantityPayload.model_validate(
        {
            "protocol_version": 2,
            "idempotency_key": idempotency_key,
            "project": {"code": "XM-OP-1", "name": "运营版本样板间"},
            "model_key": "model-operation",
            "source_version": source_version,
            "components": [
                {
                    "code": "cabinet-1",
                    "name": "橱柜",
                    "component_type": "cabinet",
                    "faces": [
                        {
                            "code": "cabinet-face-1",
                            "material_tag": "paint",
                            "area_m2": 2.5,
                        }
                    ],
                    "parts": [
                        {
                            "code": "cabinet-part-1",
                            "name": "地柜",
                            "quantity": quantity,
                            "unit": "套",
                            "material_tag": "wood",
                        }
                    ],
                }
            ],
        }
    )


def _seed_sku(db) -> str:
    category = MaterialCategory(id="category-1", tenant_id="tenant-op", code="cat", name="柜体")
    brand = MaterialBrand(id="brand-1", tenant_id="tenant-op", code="brand", name="好品牌")
    product = MaterialProduct(
        approval_status="approved",
        id="product-1",
        tenant_id="tenant-op",
        category_id=category.id,
        brand_id=brand.id,
        code="product",
        name="柜体产品",
    )
    sku = MaterialSku(
        id="sku-1",
        tenant_id="tenant-op",
        product_id=product.id,
        code="sku",
        name="胡桃木地柜",
        unit="套",
    )
    price_list = MaterialPriceList(
        id="price-list-1",
        tenant_id="tenant-op",
        code="price-list",
        name="2026 标准价目表",
        effective_from=date(2026, 1, 1),
        status="published",
    )
    price_item = MaterialPriceListItem(
        id="price-item-1",
        tenant_id="tenant-op",
        price_list_id=price_list.id,
        sku_id=sku.id,
        unit_price=Decimal("1280.00"),
    )
    db.add_all([category, brand, product, sku, price_list, price_item])
    db.flush()
    return sku.id


def test_operation_snapshot_is_frozen_and_copy_can_reprice():
    engine = create_engine("sqlite:///:memory:")
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        sku_id = _seed_sku(db)
        service = QuantityService(db)
        ingested = service.ingest("tenant-op", _payload("model-v1", "v1"))
        operation = service.get_initial_operation_version("tenant-op", ingested["model_version_id"])
        part = service.get_model_parts("tenant-op", ingested["model_version_id"])[0]

        service.update_part(
            tenant_id="tenant-op",
            operation_version_id=operation.id,
            part_id=part.id,
            sku_id=sku_id,
            quantity=Decimal("2"),
            notes="台面另计",
            subject=Subject(),
        )
        service.publish_operation_version("tenant-op", operation.id, Subject())
        snapshot = db.query(QuantityMaterialSnapshot).one()
        assert snapshot.sku_name == "胡桃木地柜"
        assert snapshot.brand_name == "好品牌"
        assert snapshot.price_list_name == "2026 标准价目表"
        assert snapshot.unit_price == Decimal("1280.00")
        assert snapshot.subtotal == Decimal("2560.00")
        assert service.get_operation_total("tenant-op", operation.id) == Decimal("2560.00")

        db.get(MaterialPriceListItem, "price-item-1").unit_price = Decimal("1580.00")
        copied = service.create_operation_version(
            tenant_id="tenant-op",
            sheet_id=ingested["sheet_id"],
            model_version_id=ingested["model_version_id"],
            source_operation_version_id=operation.id,
            subject=Subject(),
        )
        copied_snapshot = (
            db.query(QuantityMaterialSnapshot).filter_by(operation_version_id=copied.id).one()
        )
        assert copied_snapshot.unit_price == Decimal("1280.00")
        service.reprice_operation_version("tenant-op", copied.id, Subject())
        assert copied_snapshot.unit_price == Decimal("1580.00")


def test_new_model_inherits_mapping_and_compare_reports_changes():
    engine = create_engine("sqlite:///:memory:")
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        sku_id = _seed_sku(db)
        service = QuantityService(db)
        first = service.ingest("tenant-op", _payload("model-v1", "v1", quantity=1))
        first_operation = service.get_initial_operation_version(
            "tenant-op", first["model_version_id"]
        )
        first_part = service.get_model_parts("tenant-op", first["model_version_id"])[0]
        first_face = (
            db.query(QuantityFace).filter_by(model_version_id=first["model_version_id"]).one()
        )
        service.update_part(
            "tenant-op", first_operation.id, first_part.id, sku_id, None, None, Subject()
        )
        service.update_face("tenant-op", first_operation.id, first_face.id, sku_id, None, Subject())

        second = service.ingest("tenant-op", _payload("model-v2", "v2", quantity=3))
        second_operation = service.get_initial_operation_version(
            "tenant-op", second["model_version_id"]
        )
        inherited = (
            db.query(QuantityMaterialSnapshot)
            .filter_by(operation_version_id=second_operation.id)
            .all()
        )
        assert {item.sku_id for item in inherited} == {sku_id}
        inherited_part = next(item for item in inherited if item.part_id is not None)
        inherited_face = next(item for item in inherited if item.face_id is not None)
        assert inherited_part.quantity == Decimal("3")
        assert inherited_face.quantity == Decimal("2.5")

        comparison = service.compare_operation_versions(
            "tenant-op", first_operation.id, second_operation.id
        )
        assert comparison["changed"][0]["key"].endswith("cabinet-part-1:wood")
        assert "quantity" in comparison["changed"][0]["fields"]


def test_operation_versions_sort_by_model_before_operation_number():
    engine = create_engine("sqlite:///:memory:")
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        service = QuantityService(db)
        first = service.ingest("tenant-op", _payload("sort-v1", "v1"))
        old = service.get_initial_operation_version("tenant-op", first["model_version_id"])
        old.version_no = 9
        second = service.ingest("tenant-op", _payload("sort-v2", "v2"))
        latest = service.get_initial_operation_version("tenant-op", second["model_version_id"])
        db.flush()
        versions = service.get_operation_versions("tenant-op", first["sheet_id"])
        assert [version.id for version in versions] == [latest.id, old.id]
