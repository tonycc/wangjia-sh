from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.domains.design_assets.models import DesignAsset
from scripts.migrate_semantic_layout_categories import (
    _apply_plan,
    _restore_manifest,
    build_tenant_migration_plan,
)


def _category(tenant_id: str, code: str, *, aliases=None, deleted_at=None):
    return SimpleNamespace(
        tenant_id=tenant_id,
        code=code,
        aliases_json=aliases or [],
        deleted_at=deleted_at,
    )


def _asset(asset_id: str, category: str, *, version: int = 1):
    return SimpleNamespace(id=asset_id, semantic_category=category, version=version)


def _db_with_asset() -> Session:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.add(
        DesignAsset(
            id="asset-closet",
            tenant_id="tenant-a",
            code="closet-asset",
            name="衣柜",
            semantic_category="closet",
            asset_kind="model",
            content_version="v1",
            status="draft",
            license_status="unverified",
            quality_status="pending",
            default_orientation_deg=0,
            version=1,
        )
    )
    db.commit()
    return db


def test_migration_plan_only_remaps_explicit_categories() -> None:
    plan = build_tenant_migration_plan(
        [
            _category("*", "wardrobe"),
            _category("*", "storage_cabinet"),
            _category("tenant-a", "custom-shelf"),
        ],
        [
            _asset("asset-closet", "closet"),
            _asset("asset-storage", "storage"),
            _asset("asset-dining", "dining"),
            _asset("asset-custom", "custom-shelf"),
        ],
        "tenant-a",
    )

    assert plan["planned_updates"] == [
        {
            "asset_id": "asset-closet",
            "old_semantic_category": "closet",
            "new_semantic_category": "wardrobe",
            "old_version": 1,
            "new_version": 2,
            "reason": "registry_alias",
        },
        {
            "asset_id": "asset-storage",
            "old_semantic_category": "storage",
            "new_semantic_category": "storage_cabinet",
            "old_version": 1,
            "new_version": 2,
            "reason": "legacy_exact_mapping",
        },
    ]
    assert plan["unresolved"] == [
        {
            "semantic_category": "dining",
            "asset_count": 1,
            "reason": "historical_dining_shape_unknown",
        }
    ]
    assert plan["spatial_applicability"]["status"] == "unknown"


def test_migration_plan_does_not_rewrite_tenant_owned_category_values() -> None:
    plan = build_tenant_migration_plan(
        [
            _category("*", "storage_cabinet"),
            _category("tenant-a", "storage", aliases=["custom-storage"]),
        ],
        [_asset("asset-custom", "storage"), _asset("asset-custom-alias", "custom-storage")],
        "tenant-a",
    )

    assert plan["planned_updates"] == []
    assert plan["unresolved"] == []


def test_apply_requires_the_dry_run_version() -> None:
    db = _db_with_asset()
    asset = db.get(DesignAsset, "asset-closet")
    assert asset is not None
    asset.version = 2
    db.commit()

    with pytest.raises(RuntimeError, match="changed since dry-run"):
        _apply_plan(
            db,
            {
                "tenant_id": "tenant-a",
                "global_seed_conflicts": {},
                "missing_global_category_codes": [],
                "planned_updates": [
                    {
                        "asset_id": "asset-closet",
                        "old_semantic_category": "closet",
                        "new_semantic_category": "wardrobe",
                        "old_version": 1,
                        "new_version": 2,
                    }
                ],
            },
            actor_id="test",
        )
    db.rollback()
    assert db.get(DesignAsset, "asset-closet").semantic_category == "closet"
    db.close()


def test_restore_requires_the_post_apply_version() -> None:
    db = _db_with_asset()
    manifest = [
        {
            "asset_id": "asset-closet",
            "old_semantic_category": "closet",
            "new_semantic_category": "wardrobe",
            "old_version": 1,
            "new_version": 2,
        }
    ]
    _apply_plan(
        db,
        {
            "tenant_id": "tenant-a",
            "global_seed_conflicts": {},
            "missing_global_category_codes": [],
            "planned_updates": manifest,
        },
        actor_id="test",
    )
    db.commit()

    asset = db.get(DesignAsset, "asset-closet")
    assert asset is not None
    asset.name = "并发编辑后的衣柜"
    asset.version = 3
    db.commit()

    with pytest.raises(RuntimeError, match="recovery precondition"):
        _restore_manifest(db, "tenant-a", manifest, actor_id="restore")
    db.rollback()
    asset = db.get(DesignAsset, "asset-closet")
    assert asset is not None
    assert asset.semantic_category == "wardrobe"
    assert asset.version == 3
    db.close()
