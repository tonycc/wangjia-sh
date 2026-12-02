import re

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.domains.identity.base import _AuditedBase
from app.domains.identity.models import Tenant
from app.domains.material.models import (
    MaterialBrand,
    MaterialCategory,
    MaterialProduct,
    MaterialProductTag,
    MaterialSku,
    MaterialTag,
)
from app.domains.material.seed import seed_default_material_catalog
from app.domains.material.seed_baoli_denghu_a4 import (
    PRODUCT_CATEGORY_CODES,
    PROJECT_CODE,
    SECTION_CATEGORIES,
    load_seed_rows,
    seed_baoli_denghu_a4_materials,
    seed_material_id,
    seed_product_code,
    seed_sku_code,
)


def _session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    _AuditedBase.metadata.create_all(engine)
    session = Session(engine)
    tenant_id = "baoli-seed-test"
    session.add(Tenant(id=tenant_id, code=tenant_id, name="测试租户", status="active"))
    session.commit()
    seed_default_material_catalog(session, tenant_id=tenant_id)
    return session


def test_seed_imports_rows_and_is_idempotent() -> None:
    session = _session()
    try:
        first = seed_baoli_denghu_a4_materials(session, tenant_id="baoli-seed-test")
        second = seed_baoli_denghu_a4_materials(session, tenant_id="baoli-seed-test")

        assert len(load_seed_rows()) == 82
        assert first == {
            "categories": 0,
            "brands": 15,
            "products": 82,
            "skus": 82,
            "migrated_brands": 0,
            "migrated_category_products": 0,
            "migrated_products": 0,
            "migrated_skus": 0,
            "migrated_categories": 0,
            "removed_legacy_categories": 0,
            "removed_legacy_tags": 0,
            "cleared_descriptions": 0,
            "removed_project_category": 0,
            "skipped": 0,
            "rows": 82,
        }
        assert second == {
            "categories": 0,
            "brands": 0,
            "products": 0,
            "skus": 0,
            "migrated_brands": 0,
            "migrated_category_products": 0,
            "migrated_products": 0,
            "migrated_skus": 0,
            "migrated_categories": 0,
            "removed_legacy_categories": 0,
            "removed_legacy_tags": 0,
            "cleared_descriptions": 0,
            "removed_project_category": 0,
            "skipped": 0,
            "rows": 82,
        }

        categories = session.scalars(
            select(MaterialCategory).where(MaterialCategory.tenant_id == "baoli-seed-test")
        ).all()
        products = session.scalars(
            select(MaterialProduct).where(MaterialProduct.tenant_id == "baoli-seed-test")
        ).all()
        skus = session.scalars(
            select(MaterialSku).where(MaterialSku.tenant_id == "baoli-seed-test")
        ).all()
        brands = session.scalars(
            select(MaterialBrand).where(MaterialBrand.tenant_id == "baoli-seed-test")
        ).all()
        assert len(categories) == 40
        assert sum(category.code.startswith(f"{PROJECT_CODE}_") for category in categories) == 0
        category_by_code = {category.code: category for category in categories}
        assert category_by_code["interior_wall_floor_tile"].name == "瓷砖"
        assert category_by_code["hardware"].name == "五金"
        assert category_by_code["air_conditioner"].name == "空调"
        assert category_by_code["shower_screen"].name == "淋浴花洒"
        assert "imported_hardware_faucet" not in category_by_code
        assert "imported_sanitary_ware" not in category_by_code
        assert "imported_kitchen_appliance" not in category_by_code
        assert len(brands) == 15
        assert all(re.fullmatch(r"brand_[A-Z0-9]{10}", brand.code) for brand in brands)
        assert len(products) == len(skus) == 82
        assert all(re.fullmatch(r"prod_[A-Z0-9]{10}", product.code) for product in products)
        assert all(re.fullmatch(r"sku_[A-Z0-9]{10}", sku.code) for sku in skus)
        assert all(sku.unit == "项" for sku in skus)
        stone_product = next(
            product
            for product in products
            if product.code == seed_product_code("ST.02")
        )
        stone_category = next(category for category in categories if category.code == "stone")
        assert stone_product.category_id == stone_category.id
        assert stone_product.description is None
        assert any(product.code == seed_product_code("AL.03.AUX-01") for product in products)
        assert any(sku.code == seed_sku_code("AL.03.AUX-01") for sku in skus)
        product_by_source = {
            source_code: next(
                product for product in products if product.code == seed_product_code(source_code)
            )
            for source_code in PRODUCT_CATEGORY_CODES
        }
        assert product_by_source["AL.05"].category_id == category_by_code["air_conditioner"].id
        assert product_by_source["PT.04"].category_id == category_by_code["base_material"].id
        assert product_by_source["WD.05"].category_id == category_by_code["interior_door"].id
        assert next(
            product for product in products if product.code == seed_product_code("HD.01")
        ).category_id == category_by_code["hardware"].id
        tag_names_by_product = {
            product.code: {
                tag.name
                for tag in session.scalars(
                    select(MaterialTag)
                    .join(MaterialProductTag, MaterialProductTag.tag_id == MaterialTag.id)
                    .where(
                        MaterialProductTag.product_id == product.id,
                        MaterialTag.deleted_at.is_(None),
                    )
                )
            }
            for product in products
        }
        assert "地面砖" in tag_names_by_product[seed_product_code("CT.01")]
        assert "墙砖" in tag_names_by_product[seed_product_code("CT.05")]
    finally:
        session.close()


def test_seed_migrates_legacy_codes() -> None:
    session = _session()
    try:
        tenant_id = "baoli-seed-test"
        section_code, section_name = SECTION_CATEGORIES[0]
        root = MaterialCategory(
            id=seed_material_id(tenant_id, "category", PROJECT_CODE),
            tenant_id=tenant_id,
            code=PROJECT_CODE,
            name="保利灯湖宸曜 A4 项目交标材料",
        )
        section = MaterialCategory(
            id=seed_material_id(tenant_id, "category", f"{PROJECT_CODE}_{section_code.lower()}"),
            tenant_id=tenant_id,
            code=f"{PROJECT_CODE}_{section_code.lower()}",
            name=section_name,
            parent_id=root.id,
        )
        legacy_product_code = f"{PROJECT_CODE}_st_01"
        product = MaterialProduct(
            approval_status="approved",
            id=seed_material_id(tenant_id, "product", legacy_product_code),
            tenant_id=tenant_id,
            category_id=section.id,
            code=legacy_product_code,
            name="石材",
            status="active",
        )
        session.add_all(
            [
                root,
                section,
                product,
                MaterialSku(
                    id=seed_material_id(tenant_id, "sku", legacy_product_code),
                    tenant_id=tenant_id,
                    product_id=product.id,
                    code=f"{legacy_product_code}_sku",
                    name="石材",
                    unit="项",
                    status="active",
                ),
            ]
        )
        session.commit()

        result = seed_baoli_denghu_a4_materials(session, tenant_id=tenant_id)

        assert result["migrated_products"] == 1
        assert result["migrated_skus"] == 1
        assert result["migrated_category_products"] == 1
        assert result["migrated_categories"] == 0
        assert result["removed_legacy_categories"] == 1
        assert result["removed_project_category"] == 1
        assert session.get(MaterialCategory, root.id) is None
        stone = session.scalar(
            select(MaterialCategory).where(
                MaterialCategory.tenant_id == tenant_id,
                MaterialCategory.code == "stone",
            )
        )
        assert stone is not None
        assert session.get(MaterialCategory, section.id) is None
        assert session.scalar(
            select(MaterialProduct.category_id).where(MaterialProduct.id == product.id)
        ) == stone.id
        assert session.scalar(
            select(MaterialProduct.code).where(MaterialProduct.id == product.id)
        ) == seed_product_code("ST.01")
        assert session.scalar(
            select(MaterialSku.code).where(MaterialSku.product_id == product.id)
        ) == seed_sku_code("ST.01")
    finally:
        session.close()
