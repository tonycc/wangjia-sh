"""幂等导入保利灯湖宸曜 A4 项目交标物料清单。

数据来自 ``保利灯湖天珺A4项目 139、122户型交标物料清单(20260514)(1).xls``，
经脱敏后保存为同目录 ``seed_data/baoli_denghu_a4_139_122.json``。

原表没有计量单位和价格，因此本种子只写入材料目录、品牌、产品和 SKU；SKU
单位统一使用 ``项``，价格不创建。样板列中的 ``#VALUE!`` 为原表图片公式错误，
不写入数据库。该种子不会自动接入应用启动流程，使用显式 CLI 导入。
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import DEFAULT_TENANT_ID
from app.domains.material.models import (
    MaterialBrand,
    MaterialCategory,
    MaterialProduct,
    MaterialProductTag,
    MaterialSku,
    MaterialTag,
    MaterialTagGroup,
)

SEED_NAMESPACE = UUID("0d6c2e0d-179f-4c11-b1f3-7ee6d974e5f3")
PROJECT_CODE = "baoli_denghu_a4_139_122"
PROJECT_NAME = "保利灯湖宸曜 A4 项目 6# 139、122 户型"
SOURCE_WORKBOOK = "保利灯湖天珺A4项目 139、122户型交标物料清单(20260514)(1).xls"
MATERIAL_UNIT = "项"
SEED_DATA_PATH = Path(__file__).with_name("seed_data") / "baoli_denghu_a4_139_122.json"

SECTION_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("ST", "石材（ST）"),
    ("CT", "瓷砖（CT）"),
    ("PT", "涂料（PT）"),
    ("WD", "木饰面（WD）"),
    ("MT", "金属（MT）"),
    ("UP", "皮革（UP）"),
    ("PL", "美缝（PL）"),
    ("GL", "玻璃（GL）"),
    ("DO", "门（DO）"),
    ("HD", "其它五金（HD）"),
    ("SW", "卫浴五金（SW）"),
    ("AL", "电器（AL）"),
    ("LT", "灯具（LT）"),
    ("SS", "开关插座（SS）"),
)

SECTION_CATEGORY_CODES: dict[str, str] = {
    "ST": "stone",
    "CT": "interior_wall_floor_tile",
    "PT": "interior_wall_paint",
    "WD": "wood_veneer",
    "MT": "metal_decor",
    "UP": "surface_finish",
    "PL": "tile_grout",
    "GL": "bathroom_cabinet",
    "DO": "interior_door",
    "HD": "hardware",
    "SW": "bathroom_accessories",
    "AL": "kitchen_bath_appliance",
    "LT": "lighting",
    "SS": "switch_socket",
}

# Canonical second-level categories used by imported products. Existing
# default categories are renamed only where the confirmed taxonomy requires it.
CATEGORY_SPECS: dict[str, tuple[str, str, int]] = {
    "bathroom_faucet": ("sanitary_hardware", "卫浴五金龙头", 10),
    "sanitary_ware": ("sanitary_hardware", "洁具", 20),
    "shower_screen": ("sanitary_hardware", "淋浴花洒", 30),
    "bathroom_heater": ("sanitary_hardware", "浴霸", 60),
    "sink": ("sanitary_hardware", "水槽", 80),
    "floor_drain": ("sanitary_hardware", "地漏", 90),
    "bathroom_accessories": ("sanitary_hardware", "卫浴配件", 100),
    "range_hood": ("kitchen_bath_appliance", "油烟机", 10),
    "stove": ("kitchen_bath_appliance", "灶具", 20),
    "dishwasher": ("kitchen_bath_appliance", "洗碗机", 40),
    "air_conditioner": ("kitchen_bath_appliance", "空调", 120),
    "wood_flooring": ("interior_hard_finish", "木地板", 10),
    "interior_door": ("interior_hard_finish", "门", 20),
    "interior_wall_paint": ("interior_hard_finish", "内墙涂料", 30),
    "base_material": ("interior_hard_finish", "基层材料", 40),
    "wallpaper": ("interior_hard_finish", "壁纸", 50),
    "wood_veneer": ("interior_hard_finish", "木饰面", 60),
    "wallcovering": ("interior_hard_finish", "墙布", 70),
    "interior_wall_floor_tile": ("interior_hard_finish", "瓷砖", 80),
    "stone": ("interior_hard_finish", "石材", 90),
    "metal_decor": ("interior_hard_finish", "金属装饰件", 100),
    "surface_finish": ("interior_hard_finish", "饰面材料", 110),
    "tile_grout": ("interior_hard_finish", "美缝", 120),
    "bathroom_cabinet": ("sanitary_hardware", "卫浴柜", 110),
    "hardware": ("interior_hard_finish", "五金", 130),
    "lighting": ("interior_hard_finish", "灯具", 140),
    "switch_socket": ("interior_hard_finish", "开关插座", 150),
    "weak_current": ("interior_hard_finish", "弱电/对讲", 160),
    "electrical_accessories": ("interior_hard_finish", "电气配件", 170),
}

PRODUCT_CATEGORY_CODES: dict[str, str] = {
    "SW.01": "sanitary_ware",
    "SW.02": "sanitary_ware",
    "SW.04": "sink",
    "SW.04a": "bathroom_faucet",
    "SW.05": "bathroom_faucet",
    "SW.06": "shower_screen",
    "SW.07": "shower_screen",
    "SW.08": "floor_drain",
    "SW.09": "floor_drain",
    "SW.10": "floor_drain",
    "SW.11": "bathroom_accessories",
    "SW.12": "bathroom_accessories",
    "SW.13": "bathroom_accessories",
    "SW.14": "bathroom_accessories",
    "SW.15": "bathroom_accessories",
    "SW.16": "bathroom_faucet",
    "SW.17": "bathroom_accessories",
    "SW.18": "bathroom_accessories",
    "SW.19": "bathroom_accessories",
    "SW.20": "bathroom_accessories",
    "AL.01": "range_hood",
    "AL.02": "stove",
    "AL.03": "bathroom_heater",
    "AL.03.AUX-01": "bathroom_heater",
    "AL.04": "dishwasher",
    "AL.05": "air_conditioner",
    "PT.01": "interior_wall_paint",
    "PT.02": "interior_wall_paint",
    "PT.03": "interior_wall_paint",
    "PT.04": "base_material",
    "WD.01": "wood_flooring",
    "WD.02": "wood_veneer",
    "WD.02a": "wood_veneer",
    "WD.03": "wood_veneer",
    "WD.04": "wood_veneer",
    "WD.05": "interior_door",
    "SS.01": "weak_current",
    "SS.08": "electrical_accessories",
    "SS.09": "electrical_accessories",
}

BASE_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("sanitary_hardware", "卫浴五金"),
    ("kitchen_bath_appliance", "厨卫电器"),
    ("interior_hard_finish", "室内装修材料/硬装"),
)

_NON_BRAND_SOURCES = {"/", "不指定", "施工单位供", "精装单位采购", "自购"}
_BRAND_PREFIXES = ("参考品牌：", "品牌：")


def seed_material_id(tenant_id: str, entity: str, code: str) -> str:
    """Return a stable, tenant-scoped identifier for this seed."""

    return str(uuid5(SEED_NAMESPACE, f"{tenant_id}:{entity}:{code}"))


def load_seed_rows() -> list[dict[str, Any]]:
    """Load the normalized workbook rows shipped with the application."""

    with SEED_DATA_PATH.open(encoding="utf-8") as stream:
        rows = json.load(stream)
    if not isinstance(rows, list):
        raise ValueError("Baoli material seed data must be a JSON array")
    return rows


def seed_baoli_denghu_a4_materials(
    db_session: Session,
    *,
    tenant_id: str = DEFAULT_TENANT_ID,
) -> dict[str, int]:
    """Import the project material catalog without overwriting existing rows.

    Existing product, SKU and brand rows with the same seed code are treated as
    user-owned and left untouched. The deterministic category hierarchy is
    migrated when needed, and the old project-name category is physically
    removed after its references are cleared.
    Stable IDs make reruns idempotent and permit the seed to be used for more
    than one tenant.
    """

    parent_by_code: dict[str, MaterialCategory] = {}
    created_categories = 0
    for index, (parent_code, parent_name) in enumerate(BASE_CATEGORIES, start=1):
        parent, parent_created = _ensure_category(
            db_session,
            tenant_id=tenant_id,
            code=parent_code,
            name=parent_name,
            parent_id=None,
            sort_order=index * 10,
            description="材料产品管理基础分类",
        )
        parent_by_code[parent_code] = parent
        created_categories += int(parent_created)

    category_by_code: dict[str, MaterialCategory] = {}
    migrated_categories = 0
    migrated_category_products = 0
    removed_legacy_categories = 0
    for index, (category_code, (parent_code, category_name, sort_order)) in enumerate(
        CATEGORY_SPECS.items(), start=1
    ):
        parent = parent_by_code[parent_code]
        category, category_created = _ensure_category(
            db_session,
            tenant_id=tenant_id,
            code=category_code,
            name=category_name,
            parent_id=parent.id,
            sort_order=sort_order or index * 10,
            description="材料产品管理标准分类",
        )
        if category.deleted_at is not None:
            raise ValueError(f"Target category is deleted: {category_code}")
        if category.parent_id != parent.id:
            category.parent_id = parent.id
            db_session.flush()
            migrated_categories += 1
        if category.name != category_name:
            category.name = category_name
            db_session.flush()
            migrated_categories += 1
        category_by_code[category_code] = category
        created_categories += int(category_created)

    category_by_source_code = {
        source_code: category_by_code[
            PRODUCT_CATEGORY_CODES.get(source_code, SECTION_CATEGORY_CODES[section_code])
        ]
        for row in load_seed_rows()
        for section_code, source_code in [
            (str(row["section_code"]), str(row["source_code"]))
        ]
    }
    for section_code, _section_name in SECTION_CATEGORIES:
        moved_products, removed_categories = _migrate_legacy_project_section(
            db_session,
            tenant_id=tenant_id,
            section_code=section_code,
            category_by_source_code=category_by_source_code,
        )
        migrated_category_products += moved_products
        removed_legacy_categories += removed_categories

    removed_legacy_categories += _remove_legacy_origin_categories(
        db_session,
        tenant_id=tenant_id,
    )

    removed_project_category = _remove_legacy_project_category(
        db_session, tenant_id=tenant_id
    )
    updated_tag_metadata = _normalize_tile_tag_metadata(
        db_session,
        tenant_id=tenant_id,
    )
    removed_legacy_tags = _remove_legacy_material_section_tags(
        db_session,
        tenant_id=tenant_id,
    )
    cleared_descriptions = _clear_product_descriptions(
        db_session,
        tenant_id=tenant_id,
    )
    migrated_brands = _normalize_existing_brand_codes(
        db_session,
        tenant_id=tenant_id,
    )

    created_brands = 0
    created_products = 0
    created_skus = 0
    migrated_products = 0
    migrated_skus = 0
    skipped = 0
    brand_cache: dict[str, MaterialBrand] = {}

    for row in load_seed_rows():
        source_code = str(row["source_code"])
        category = category_by_source_code[source_code]
        brand, brand_created, brand_migrated = _ensure_brand(
            db_session,
            tenant_id=tenant_id,
            source_value=row.get("brand_source"),
            cache=brand_cache,
        )
        created_brands += int(brand_created)
        migrated_brands += int(brand_migrated)

        product_code = seed_product_code(source_code)
        legacy_product_code = _legacy_product_code(source_code)
        product = db_session.scalar(
            select(MaterialProduct).where(
                MaterialProduct.tenant_id == tenant_id,
                MaterialProduct.code == product_code,
            )
        )
        if product is None:
            legacy_product = db_session.scalar(
                select(MaterialProduct).where(
                    MaterialProduct.tenant_id == tenant_id,
                    MaterialProduct.code == legacy_product_code,
                )
            )
            expected_legacy_id = seed_material_id(tenant_id, "product", legacy_product_code)
            if legacy_product is not None and legacy_product.id == expected_legacy_id:
                product = legacy_product
                if product.deleted_at is None:
                    product.code = product_code
                    db_session.flush()
                    migrated_products += 1
        if product is None:
            product = MaterialProduct(
                approval_status="approved",
                id=seed_material_id(tenant_id, "product", product_code),
                tenant_id=tenant_id,
                category_id=category.id,
                brand_id=brand.id if brand else None,
                code=product_code,
                name=_clean_text(row["name"]) or source_code,
                description=None,
                status="active",
            )
            db_session.add(product)
            db_session.flush()
            created_products += 1
        elif product.deleted_at is not None:
            skipped += 1
            continue

        sku_code = seed_sku_code(source_code)
        sku = db_session.scalar(
            select(MaterialSku).where(
                MaterialSku.tenant_id == tenant_id,
                MaterialSku.code == sku_code,
            )
        )
        if sku is None:
            legacy_sku = db_session.scalar(
                select(MaterialSku).where(
                    MaterialSku.tenant_id == tenant_id,
                    MaterialSku.code == f"{legacy_product_code}_sku",
                )
            )
            expected_legacy_sku_id = seed_material_id(
                tenant_id, "sku", legacy_product_code
            )
            if (
                legacy_sku is not None
                and legacy_sku.id == expected_legacy_sku_id
                and legacy_sku.product_id == product.id
            ):
                sku = legacy_sku
                if sku.deleted_at is None:
                    sku.code = sku_code
                    db_session.flush()
                    migrated_skus += 1
        if sku is None:
            db_session.add(
                MaterialSku(
                    id=seed_material_id(tenant_id, "sku", product_code),
                    tenant_id=tenant_id,
                    product_id=product.id,
                    code=sku_code,
                    name=_clean_text(row["name"]) or source_code,
                    spec=_sku_spec(row.get("spec")),
                    unit=MATERIAL_UNIT,
                    status="active",
                )
            )
            created_skus += 1
        _ensure_tile_tags(db_session, tenant_id=tenant_id, product=product, row=row)

    if (
        created_categories
        or created_brands
        or created_products
        or created_skus
        or migrated_categories
        or migrated_category_products
        or migrated_brands
        or migrated_products
        or migrated_skus
        or removed_legacy_categories
        or removed_project_category
        or updated_tag_metadata
        or removed_legacy_tags
        or cleared_descriptions
    ):
        db_session.commit()
    return {
        "categories": created_categories,
        "brands": created_brands,
        "products": created_products,
        "skus": created_skus,
        "migrated_brands": migrated_brands,
        "migrated_categories": migrated_categories,
        "migrated_category_products": migrated_category_products,
        "migrated_products": migrated_products,
        "migrated_skus": migrated_skus,
        "removed_legacy_categories": removed_legacy_categories,
        "removed_legacy_tags": removed_legacy_tags,
        "cleared_descriptions": cleared_descriptions,
        "removed_project_category": removed_project_category,
        "skipped": skipped,
        "rows": len(load_seed_rows()),
    }


def _ensure_category(
    db_session: Session,
    *,
    tenant_id: str,
    code: str,
    name: str,
    parent_id: str | None,
    sort_order: int,
    description: str,
) -> tuple[MaterialCategory, bool]:
    existing = db_session.scalar(
        select(MaterialCategory).where(
            MaterialCategory.tenant_id == tenant_id,
            MaterialCategory.code == code,
        )
    )
    if existing is not None:
        return existing, False
    category = MaterialCategory(
        id=seed_material_id(tenant_id, "category", code),
        tenant_id=tenant_id,
        code=code,
        name=name,
        parent_id=parent_id,
        sort_order=sort_order,
        description=description,
    )
    db_session.add(category)
    db_session.flush()
    return category, True


def _remove_legacy_project_category(
    db_session: Session,
    *,
    tenant_id: str,
) -> int:
    """Physically remove the old project-name category after migration."""

    category = db_session.scalar(
        select(MaterialCategory).where(
            MaterialCategory.tenant_id == tenant_id,
            MaterialCategory.code == PROJECT_CODE,
        )
    )
    if category is None:
        return 0
    child_id = db_session.scalar(
        select(MaterialCategory.id).where(
            MaterialCategory.tenant_id == tenant_id,
            MaterialCategory.parent_id == category.id,
        )
    )
    if child_id is not None:
        raise ValueError("Cannot physically remove project category while child categories remain")
    product_id = db_session.scalar(
        select(MaterialProduct.id).where(
            MaterialProduct.tenant_id == tenant_id,
            MaterialProduct.category_id == category.id,
        )
    )
    if product_id is not None:
        raise ValueError("Cannot physically remove project category while products reference it")
    db_session.delete(category)
    db_session.flush()
    return 1


def _migrate_legacy_project_section(
    db_session: Session,
    *,
    tenant_id: str,
    section_code: str,
    category_by_source_code: dict[str, MaterialCategory],
) -> tuple[int, int]:
    """Migrate a project section's products into their canonical categories."""

    legacy_code = f"{PROJECT_CODE}_{section_code.lower()}"
    legacy_category = db_session.scalar(
        select(MaterialCategory).where(
            MaterialCategory.tenant_id == tenant_id,
            MaterialCategory.code == legacy_code,
        )
    )
    if legacy_category is None:
        return 0, 0
    expected_id = seed_material_id(tenant_id, "category", legacy_code)
    if legacy_category.id != expected_id:
        raise ValueError(f"Cannot remove non-seed category {legacy_code}")

    source_by_product_code = {
        product_code: source_code
        for row in load_seed_rows()
        if str(row["section_code"]) == section_code
        for source_code in [str(row["source_code"])]
        for product_code in (
            seed_product_code(source_code),
            _legacy_product_code(source_code),
        )
    }

    products = db_session.scalars(
        select(MaterialProduct).where(
            MaterialProduct.tenant_id == tenant_id,
            MaterialProduct.category_id == legacy_category.id,
        )
    ).all()
    for product in products:
        source_code = source_by_product_code.get(product.code)
        if source_code is None:
            raise ValueError(
                f"Cannot migrate unknown product {product.code} from {legacy_code}"
            )
        target_category = category_by_source_code[source_code]
        if target_category.deleted_at is not None:
            raise ValueError(f"Cannot migrate into deleted category {target_category.code}")
        product.category_id = target_category.id
    db_session.flush()
    child_id = db_session.scalar(
        select(MaterialCategory.id).where(
            MaterialCategory.tenant_id == tenant_id,
            MaterialCategory.parent_id == legacy_category.id,
        )
    )
    if child_id is not None:
        raise ValueError(f"Cannot remove project section with child categories: {legacy_code}")
    db_session.delete(legacy_category)
    db_session.flush()
    return len(products), 1


def _remove_legacy_origin_categories(
    db_session: Session,
    *,
    tenant_id: str,
) -> int:
    """Remove empty origin-specific categories now represented by tags."""

    removed = 0
    for code in (
        "imported_hardware_faucet",
        "imported_sanitary_ware",
        "imported_kitchen_appliance",
    ):
        category = db_session.scalar(
            select(MaterialCategory).where(
                MaterialCategory.tenant_id == tenant_id,
                MaterialCategory.code == code,
            )
        )
        if category is None:
            continue
        child_id = db_session.scalar(
            select(MaterialCategory.id).where(
                MaterialCategory.tenant_id == tenant_id,
                MaterialCategory.parent_id == category.id,
            )
        )
        if child_id is not None:
            raise ValueError(f"Cannot remove category with children: {code}")
        product_id = db_session.scalar(
            select(MaterialProduct.id).where(
                MaterialProduct.tenant_id == tenant_id,
                MaterialProduct.category_id == category.id,
            )
        )
        if product_id is not None:
            raise ValueError(f"Cannot remove category with products: {code}")
        db_session.delete(category)
        db_session.flush()
        removed += 1
    return removed


def _ensure_tile_tags(
    db_session: Session,
    *,
    tenant_id: str,
    product: MaterialProduct,
    row: dict[str, Any],
) -> None:
    """Apply the existing wall/floor tags to tile products only."""

    source_code = str(row["source_code"])
    tile_tag_codes = {
        "CT.01": ("floor",),
        "CT.02": ("floor",),
        "CT.03": ("wall",),
        "CT.03a": ("wall",),
        "CT.04": ("floor",),
        "CT.05": ("wall",),
        "CT.06": ("wall",),
        "CT.07": ("wall",),
    }.get(source_code, ())
    for tag_code in tile_tag_codes:
        tag = db_session.scalar(
            select(MaterialTag).where(
                MaterialTag.tenant_id == tenant_id,
                MaterialTag.code == tag_code,
                MaterialTag.deleted_at.is_(None),
            )
        )
        if tag is None:
            continue
        exists = db_session.scalar(
            select(MaterialProductTag.id).where(
                MaterialProductTag.tenant_id == tenant_id,
                MaterialProductTag.product_id == product.id,
                MaterialProductTag.tag_id == tag.id,
            )
        )
        if exists is None:
            db_session.add(
                MaterialProductTag(
                    id=seed_material_id(
                        tenant_id, "product_tag", f"{product.code}:{tag_code}"
                    ),
                    tenant_id=tenant_id,
                    product_id=product.id,
                    tag_id=tag.id,
                )
            )


def _normalize_tile_tag_metadata(
    db_session: Session,
    *,
    tenant_id: str,
) -> int:
    """Rename the existing tile tag group and its wall/floor tags."""

    updated = 0
    group = db_session.scalar(
        select(MaterialTagGroup).where(
            MaterialTagGroup.tenant_id == tenant_id,
            MaterialTagGroup.code == "material_section",
            MaterialTagGroup.deleted_at.is_(None),
        )
    )
    if group is not None:
        if group.name != "适用部位":
            group.name = "适用部位"
            updated += 1
        description = "标记产品的墙面或地面适用部位"
        if group.description != description:
            group.description = description
            updated += 1
    for code, name in (("wall", "墙砖"), ("floor", "地面砖")):
        tag = db_session.scalar(
            select(MaterialTag).where(
                MaterialTag.tenant_id == tenant_id,
                MaterialTag.code == code,
                MaterialTag.deleted_at.is_(None),
            )
        )
        if tag is not None and tag.name != name:
            tag.name = name
            updated += 1
    if updated:
        db_session.flush()
    return updated


def _remove_legacy_material_section_tags(
    db_session: Session,
    *,
    tenant_id: str,
) -> int:
    """Remove generic material-section tags superseded by real categories."""

    removed = 0
    for code in ("hardware", "appliance", "door", "bedding", "smart_home"):
        tag = db_session.scalar(
            select(MaterialTag).where(
                MaterialTag.tenant_id == tenant_id,
                MaterialTag.code == code,
            )
        )
        if tag is None:
            continue
        db_session.query(MaterialProductTag).filter(
            MaterialProductTag.tenant_id == tenant_id,
            MaterialProductTag.tag_id == tag.id,
        ).delete(synchronize_session=False)
        db_session.delete(tag)
        db_session.flush()
        removed += 1
    return removed


def _clear_product_descriptions(
    db_session: Session,
    *,
    tenant_id: str,
) -> int:
    """Clear product descriptions while retaining the nullable schema field."""

    products = db_session.scalars(
        select(MaterialProduct).where(
            MaterialProduct.tenant_id == tenant_id,
            MaterialProduct.description.is_not(None),
        )
    ).all()
    for product in products:
        product.description = None
    if products:
        db_session.flush()
    return len(products)


def _ensure_brand(
    db_session: Session,
    *,
    tenant_id: str,
    source_value: Any,
    cache: dict[str, MaterialBrand],
) -> tuple[MaterialBrand | None, bool, bool]:
    name = _brand_name(source_value)
    if name is None:
        return None, False, False
    if name in cache:
        return cache[name], False, False
    code = _brand_code(name)
    existing = db_session.scalar(
        select(MaterialBrand).where(
            MaterialBrand.tenant_id == tenant_id,
            MaterialBrand.name == name,
            MaterialBrand.deleted_at.is_(None),
        )
    )
    if existing is not None:
        migrated = False
        expected_id = seed_material_id(tenant_id, "brand", _brand_key(name))
        if existing.id == expected_id and existing.code != code:
            existing.code = code
            db_session.flush()
            migrated = True
        cache[name] = existing
        return existing, False, migrated
    brand = db_session.scalar(
        select(MaterialBrand).where(
            MaterialBrand.tenant_id == tenant_id,
            MaterialBrand.code == code,
        )
    )
    created = False
    if brand is None:
        brand = MaterialBrand(
            id=seed_material_id(tenant_id, "brand", _brand_key(name)),
            tenant_id=tenant_id,
            code=code,
            name=name,
            description=f"从{SOURCE_WORKBOOK}的品牌/供应商字段归一化",
            status="active",
        )
        db_session.add(brand)
        db_session.flush()
        created = True
    cache[name] = brand
    return brand, created, False


def _normalize_existing_brand_codes(
    db_session: Session,
    *,
    tenant_id: str,
) -> int:
    """Shorten legacy random brand codes without changing brand IDs."""

    migrated = 0
    brands = db_session.scalars(
        select(MaterialBrand).where(
            MaterialBrand.tenant_id == tenant_id,
            MaterialBrand.deleted_at.is_(None),
        )
    ).all()
    for brand in brands:
        match = re.fullmatch(r"brand_([0-9a-fA-F]{16})", brand.code)
        if match is None:
            continue
        code = f"brand_{match.group(1)[:10].upper()}"
        conflict = db_session.scalar(
            select(MaterialBrand.id).where(
                MaterialBrand.tenant_id == tenant_id,
                MaterialBrand.code == code,
                MaterialBrand.id != brand.id,
            )
        )
        if conflict is not None:
            raise ValueError(f"Brand code collision during normalization: {code}")
        brand.code = code
        migrated += 1
    if migrated:
        db_session.flush()
    return migrated


def _brand_name(source_value: Any) -> str | None:
    value = _clean_text(source_value)
    if value is None or value in _NON_BRAND_SOURCES or "/" in value:
        return None
    for prefix in _BRAND_PREFIXES:
        if value.startswith(prefix):
            value = value[len(prefix) :].strip()
            break
    if "：" in value:
        value = value.split("：", 1)[0].strip()
    return value or None


def _clean_text(value: Any) -> str | None:
    if value is None:
        return None
    cleaned = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    return cleaned or None

def _sku_spec(value: Any) -> str | None:
    """Fit the source specification into ``materials_skus.spec`` (varchar(128))."""

    cleaned = _clean_text(value)
    if cleaned is None or len(cleaned) <= 128:
        return cleaned
    return f"{cleaned[:127]}…"


def seed_product_code(source_code: str) -> str:
    return _internal_code("prod", source_code)


def seed_sku_code(source_code: str) -> str:
    return _internal_code("sku", source_code)


def _internal_code(prefix: str, source_code: str) -> str:
    digest = hashlib.sha1(
        f"{PROJECT_CODE}:{prefix}:{source_code}".encode()
    ).hexdigest()[:10].upper()
    return f"{prefix}_{digest}"


def _legacy_product_code(source_code: str) -> str:
    return f"{PROJECT_CODE}_{_slug(source_code)}"


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower()
    return slug or "item"


def _brand_key(name: str) -> str:
    return hashlib.sha1(name.encode("utf-8")).hexdigest()[:12]


def _brand_code(name: str) -> str:
    return f"brand_{hashlib.sha1(name.encode('utf-8')).hexdigest()[:10].upper()}"
