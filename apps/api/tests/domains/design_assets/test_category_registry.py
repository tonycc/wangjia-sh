"""SEM-LAYOUT-001：统一类别注册表的结构与兼容投影测试。"""

from __future__ import annotations

from app.domains.design_assets.category_registry import (
    CATEGORY_BY_CODE,
    CATEGORY_REGISTRY,
    LEGACY_CONTROLLED_CATEGORY_CODES,
    LEGACY_FURNITURE_NAME_TO_CATEGORY,
    registry_codes,
    registry_seed_rows,
    validate_category_registry,
    validate_compatibility_projection,
)
from app.domains.design_assets.semantic_categories import (
    GLOBAL_CATEGORY_SEED,
    LAYOUT_CATEGORIES,
)
from app.domains.rendering.furniture_layout import FURNITURE_CATALOG


def test_registry_has_frozen_baseline_shape() -> None:
    assert len(CATEGORY_REGISTRY) == 42
    assert len(CATEGORY_BY_CODE) == len(CATEGORY_REGISTRY)
    assert not validate_category_registry()
    assert tuple(CATEGORY_BY_CODE) == registry_codes()
    assert CATEGORY_BY_CODE["wall_lamp"].placement_profile == "wall_mount"
    assert len(registry_seed_rows()) == len(CATEGORY_REGISTRY)
    assert all(row[2] == row[0] for row in registry_seed_rows())


def test_existing_furniture_catalog_is_fully_mapped_for_audit() -> None:
    catalog_names = {name for entries in FURNITURE_CATALOG.values() for name, _ in entries}

    assert catalog_names
    assert catalog_names <= LEGACY_FURNITURE_NAME_TO_CATEGORY.keys()


def test_legacy_projection_is_explicit_and_rejects_drift() -> None:
    assert not validate_compatibility_projection(LEGACY_CONTROLLED_CATEGORY_CODES)
    assert set(LAYOUT_CATEGORIES) <= CATEGORY_BY_CODE.keys()
    assert {seed[0] for seed in GLOBAL_CATEGORY_SEED} <= CATEGORY_BY_CODE.keys()

    errors = validate_compatibility_projection(("sofa", "sofa", "unknown"))

    assert any("duplicate compatibility code" in error for error in errors)
    assert any("compatibility code is not registered" in error for error in errors)
