from __future__ import annotations

import pytest

from app.domains.design_assets.semantic_categories import (
    SEMANTIC_CATEGORY_CODES,
    normalize_semantic_category,
    semantic_category_catalog_document,
)


def test_semantic_category_catalog_is_versioned_and_unique() -> None:
    document = semantic_category_catalog_document()

    assert document["schema_version"] == "design-asset-semantic-categories-v1"
    codes = [item["code"] for item in document["categories"]]
    assert len(codes) == len(set(codes))
    assert set(codes) == SEMANTIC_CATEGORY_CODES
    assert {"chair", "coffee_table", "sofa", "wardrobe"}.issubset(codes)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (" SOFA ", "sofa"),
        ("closet", "wardrobe"),
        ("bathroom", "toilet"),
        ("lamp", "lighting"),
    ],
)
def test_normalize_semantic_category_supports_canonical_values_and_legacy_aliases(
    source: str,
    expected: str,
) -> None:
    assert normalize_semantic_category(source) == expected


def test_normalize_semantic_category_rejects_free_form_values() -> None:
    with pytest.raises(ValueError, match="unsupported semantic category"):
        normalize_semantic_category("custom-category")
