from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.domains.design_assets.models import DesignAssetSemanticCategory
from app.domains.design_assets.semantic_categories import (
    GLOBAL_CATEGORY_SEED,
    GLOBAL_TENANT_ID,
    LAYOUT_CATEGORY_CODES,
    normalize_semantic_category,
    pending_global_seed_conflicts,
    resolve_category,
    seed_global_categories,
    semantic_category_catalog_document,
)

_SEED = (
    ("sofa", "沙发", "sofa", []),
    ("chair", "椅子", "chair", []),
    ("wardrobe", "衣柜", "wardrobe", ["closet"]),
    ("toilet", "马桶", "toilet", ["bathroom"]),
    ("lighting", "灯具", "lighting", ["lamp"]),
)


def _session(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'categories.db'}")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = Session()
    for code, label, layout, aliases in _SEED:
        db.add(
            DesignAssetSemanticCategory(
                id=f"seed-{code}",
                tenant_id=GLOBAL_TENANT_ID,
                code=code,
                label=label,
                layout_category=layout,
                aliases_json=aliases,
                enabled=True,
                sort_order=0,
            )
        )
    db.commit()
    return db


def test_semantic_category_catalog_is_versioned_and_unique(tmp_path) -> None:
    db = _session(tmp_path)
    document = semantic_category_catalog_document(db, "tenant")

    assert document["schema_version"] == "design-asset-semantic-categories-v2"
    codes = [item["code"] for item in document["categories"]]
    assert len(codes) == len(set(codes))
    assert {"chair", "sofa", "wardrobe"}.issubset(codes)
    assert set(document["layout_categories"]) == LAYOUT_CATEGORY_CODES
    assert {item["code"] for item in document["room_types"]} >= {
        "living",
        "bedroom",
        "dining",
        "other",
    }
    db.close()


def test_catalog_projects_registry_recommendations_from_one_source(tmp_path) -> None:
    db = _session(tmp_path)
    document = semantic_category_catalog_document(db, "tenant")

    sofa = next(item for item in document["categories"] if item["code"] == "sofa")
    assert sofa["recommendation_source"] == "system_registry"
    assert sofa["recommendation_status"] == "provided"
    assert {item["room_type_code"] for item in sofa["recommended_contexts"]} >= {"living"}
    assert sofa["recommendation_version"]
    db.close()


def test_global_seed_uses_all_registry_categories_and_repairs_snapshot(tmp_path) -> None:
    db = _session(tmp_path)

    seed_global_categories(db)

    rows = db.query(DesignAssetSemanticCategory).filter_by(tenant_id=GLOBAL_TENANT_ID).all()
    assert {row.code for row in rows} == {row[0] for row in GLOBAL_CATEGORY_SEED}
    dining = next(row for row in rows if row.code == "dining")
    assert dining.label == "餐桌椅（历史）"
    assert dining.layout_category == "dining"
    assert not pending_global_seed_conflicts(db)
    db.close()


def test_global_seed_rejects_tenant_code_or_alias_conflict(tmp_path) -> None:
    db = _session(tmp_path)
    db.add(
        DesignAssetSemanticCategory(
            id="custom-desk",
            tenant_id="tenant",
            code="custom-desk",
            label="自定义桌",
            layout_category=None,
            aliases_json=["desk"],
            enabled=True,
            sort_order=1000,
        )
    )
    db.commit()

    with pytest.raises(ValueError, match="global semantic category seed conflicts"):
        seed_global_categories(db)
    db.rollback()
    assert pending_global_seed_conflicts(db)["desk"]["existing_tenant_codes"] == ["custom-desk"]
    db.close()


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
    tmp_path, source: str, expected: str
) -> None:
    db = _session(tmp_path)
    assert normalize_semantic_category(db, "tenant", source) == expected
    db.close()


def test_normalize_semantic_category_rejects_free_form_values(tmp_path) -> None:
    db = _session(tmp_path)
    with pytest.raises(ValueError, match="unsupported semantic category"):
        normalize_semantic_category(db, "tenant", "custom-category")
    db.close()


def test_tenant_custom_category_resolves_and_shadows_nothing(tmp_path) -> None:
    db = _session(tmp_path)
    db.add(
        DesignAssetSemanticCategory(
            id="custom-1",
            tenant_id="tenant",
            code="bookshelf",
            label="书架",
            layout_category="sideboard",
            aliases_json=["bookcase"],
            enabled=True,
            sort_order=1000,
        )
    )
    db.commit()

    assert normalize_semantic_category(db, "tenant", "bookshelf") == "bookshelf"
    assert normalize_semantic_category(db, "tenant", "bookcase") == "bookshelf"
    # 其他租户看不到
    assert resolve_category(db, "other-tenant", "bookshelf") is None
    with pytest.raises(ValueError, match="unsupported semantic category"):
        normalize_semantic_category(db, "other-tenant", "bookshelf")

    document = semantic_category_catalog_document(db, "tenant")
    custom = next(item for item in document["categories"] if item["code"] == "bookshelf")
    assert custom["custom"] is True
    assert custom["layout_category"] == "sideboard"
    assert custom["recommendation_source"] == "layout_category_mapping"
    assert custom["recommendation_status"] == "provided"
    assert {item["room_type_code"] for item in custom["recommended_contexts"]} >= {"dining"}
    db.close()
