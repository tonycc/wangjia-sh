from __future__ import annotations

from types import SimpleNamespace

from scripts.migrate_semantic_layout_categories import build_tenant_migration_plan


def _category(tenant_id: str, code: str, *, deleted_at=None):
    return SimpleNamespace(
        tenant_id=tenant_id,
        code=code,
        deleted_at=deleted_at,
    )


def _asset(asset_id: str, category: str):
    return SimpleNamespace(id=asset_id, semantic_category=category)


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
            "reason": "registry_alias",
        },
        {
            "asset_id": "asset-storage",
            "old_semantic_category": "storage",
            "new_semantic_category": "storage_cabinet",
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
