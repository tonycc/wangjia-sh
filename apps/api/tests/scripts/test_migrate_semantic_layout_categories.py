from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db.base import Base
from app.domains.design_assets.models import (
    DesignAsset,
    DesignAssetReview,
    DesignAssetSemanticCategory,
    DesignAssetVersion,
)
from scripts import migrate_semantic_layout_categories as migration
from scripts.migrate_semantic_layout_categories import (
    _apply_plan,
    _restore_manifest,
    build_tenant_migration_plan,
    dining_review_migration,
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


@pytest.fixture
def dining_db():
    db = _db_with_asset()
    for target in ("dining_table", "dining_set"):
        db.add(
            DesignAssetSemanticCategory(
                id=target,
                tenant_id="*",
                code=target,
                label=target,
                layout_category=target,
                enabled=True,
            )
        )
    for index in range(3):
        db.add(
            DesignAsset(
                id=f"dining-{index}",
                tenant_id="tenant-a",
                code=f"dining-{index}",
                name="历史桌椅",
                semantic_category="dining",
                asset_kind="model",
                content_version="v1",
                active_version_id=f"content-{index}",
                version=1,
            )
        )
        db.add(
            DesignAssetVersion(
                id=f"content-{index}",
                tenant_id="tenant-a",
                design_asset_id=f"dining-{index}",
                content_version="v1",
                source_content_hash="a" * 64,
            )
        )
    db.commit()
    yield db
    db.close()
    db.bind.dispose()


def _review_payload():
    return {
        "schema_version": "dining-review-v1",
        "items": [
            {
                "tenant_id": "tenant-a",
                "asset_id": f"dining-{index}",
                "version": 1,
                "active_version_id": f"content-{index}",
                "source_content_hash": "a" * 64,
                "target_category": target,
                "source_ref": f"review://fixture/{index}",
                "reviewer_id": "reviewer",
                "reviewed_at": "2026-01-01T00:00:00+00:00",
            }
            for index, target in enumerate(("dining_table", "dining_set", "unknown"))
        ],
    }


def _review(db, payload=None, **kwargs):
    return dining_review_migration(db, "tenant-a", payload or _review_payload(), **kwargs)


def test_review_dry_run_apply_replay_restore_and_restore_replay(dining_db):
    db = dining_db
    report = _review(db)
    assert report["planned_update_count"] == 2
    assert report["written_count"] == 0
    assert not db.dirty and not db.new
    assert not list(db.scalars(select(DesignAssetReview)))
    assert _review(db, apply=True, actor_id="operator")["written_count"] == 2
    db.commit()
    assert _review(db, apply=True, actor_id="operator")["written_count"] == 0
    db.commit()
    assert db.get(DesignAsset, "dining-0").semantic_category == "dining_table"
    assert db.get(DesignAsset, "dining-1").semantic_category == "dining_set"
    assert db.get(DesignAsset, "dining-2").semantic_category == "dining"
    assert db.get(DesignAsset, "dining-2").version == 1
    receipts = list(db.scalars(select(DesignAssetReview)))
    assert len(receipts) == 2
    assert receipts[0].evidence_json["reviewer_id"] == "reviewer"
    assert receipts[0].created_by == "operator"
    assert _review(db, restore=True)["written_count"] == 0
    assert not db.dirty and not db.new
    assert _review(db, restore=True, apply=True, actor_id="restore")["written_count"] == 2
    db.commit()
    assert _review(db, restore=True, apply=True, actor_id="restore")["written_count"] == 0
    assert db.get(DesignAsset, "dining-0").version == 3
    assert db.get(DesignAsset, "dining-0").semantic_category == "dining"
    with pytest.raises(RuntimeError, match="重新审核"):
        _review(db, apply=True, actor_id="operator")


@pytest.mark.parametrize(
    "field,value",
    [
        ("tenant_id", "tenant-b"),
        ("version", True),
        ("version", 0),
        ("active_version_id", ""),
        ("source_content_hash", None),
        ("source_content_hash", ""),
        ("source_content_hash", "not-a-hash"),
        ("target_category", "dining_chair"),
        ("source_ref", " "),
        ("reviewer_id", ""),
        ("reviewed_at", "2026-01-01"),
        ("reviewed_at", "2999-01-01T00:00:00+00:00"),
    ],
)
def test_review_rejects_invalid_manifest_before_queries(dining_db, field, value):
    payload = _review_payload()
    payload["items"][0][field] = value
    with pytest.raises((ValueError, RuntimeError)):
        _review(dining_db, payload, apply=True, actor_id="operator")
    assert not dining_db.dirty and not dining_db.new


@pytest.mark.parametrize("mutation", ["duplicate", "missing", "extra", "empty"])
def test_review_rejects_malformed_items(dining_db, mutation):
    payload = _review_payload()
    if mutation == "duplicate":
        payload["items"].append(dict(payload["items"][0]))
    elif mutation == "missing":
        del payload["items"][0]["source_ref"]
    elif mutation == "extra":
        payload["items"][0]["guess"] = True
    else:
        payload["items"] = []
    with pytest.raises(ValueError):
        _review(dining_db, payload)


@pytest.mark.parametrize(
    "model,field,value",
    [
        (DesignAsset, "version", 2),
        (DesignAsset, "active_version_id", "content-0"),
        (DesignAsset, "semantic_category", "dining_table"),
        (DesignAsset, "deleted_at", datetime.now(UTC)),
        (DesignAsset, "tenant_id", "tenant-b"),
        (DesignAsset, "asset_kind", "texture"),
        (DesignAssetVersion, "source_content_hash", None),
        (DesignAssetVersion, "source_content_hash", "b" * 64),
        (DesignAssetVersion, "design_asset_id", "asset-closet"),
        (DesignAssetVersion, "tenant_id", "tenant-b"),
        (DesignAssetVersion, "deleted_at", datetime.now(UTC)),
    ],
)
@pytest.mark.parametrize("restore", [False, True])
def test_review_rechecks_entire_batch_before_any_write(dining_db, model, field, value, restore):
    db = dining_db
    if restore:
        _review(db, apply=True, actor_id="operator")
        db.commit()
        if model is DesignAsset and field == "version":
            value = 3
        if model is DesignAsset and field == "semantic_category":
            value = "dining"
    row = db.get(model, "dining-1" if model is DesignAsset else "content-1")
    setattr(row, field, value)
    db.commit()
    with pytest.raises(RuntimeError):
        _review(db, apply=True, restore=restore, actor_id="operator")
    assert not db.dirty and not db.new
    assert db.get(DesignAsset, "dining-0").semantic_category == (
        "dining_table" if restore else "dining"
    )


def test_review_does_not_accept_target_state_without_receipt(dining_db):
    asset = dining_db.get(DesignAsset, "dining-0")
    asset.semantic_category = "dining_table"
    asset.version = 2
    dining_db.commit()
    with pytest.raises(RuntimeError, match="前置条件"):
        _review(dining_db, apply=True, actor_id="operator")


def test_review_restore_requires_receipt_and_rejects_changed_review(dining_db):
    with pytest.raises(RuntimeError, match="缺少"):
        _review(dining_db, restore=True)
    _review(dining_db, apply=True, actor_id="operator")
    dining_db.commit()
    payload = _review_payload()
    payload["items"][0]["source_ref"] = "review://different"
    with pytest.raises(RuntimeError, match="缺少"):
        _review(dining_db, payload, restore=True, apply=True, actor_id="operator")


@pytest.mark.parametrize("unavailable", ["disabled", "deleted", "mapping", "tenant_alias"])
def test_review_category_preconditions(dining_db, unavailable):
    category = dining_db.get(DesignAssetSemanticCategory, "dining_set")
    if unavailable == "disabled":
        category.enabled = False
    elif unavailable == "deleted":
        category.deleted_at = datetime.now(UTC)
    elif unavailable == "mapping":
        category.layout_category = "dining_table"
    else:
        dining_db.add(
            DesignAssetSemanticCategory(
                id="custom",
                tenant_id="tenant-a",
                code="custom",
                label="custom",
                aliases_json=["dining"],
                layout_category="dining_table",
            )
        )
    dining_db.commit()
    with pytest.raises(RuntimeError):
        _review(dining_db, apply=True, actor_id="operator")
    assert not dining_db.dirty and not dining_db.new


def test_review_reads_fresh_rows_even_when_identity_map_is_stale(dining_db):
    asset = dining_db.get(DesignAsset, "dining-1")
    dining_db.execute(
        DesignAsset.__table__.update().where(DesignAsset.id == asset.id).values(version=8)
    )
    assert asset.version == 1
    with pytest.raises(RuntimeError, match="前置条件"):
        _review(dining_db, apply=True, actor_id="operator")
    assert asset.version == 8


def test_review_requires_explicit_actor(dining_db):
    with pytest.raises(ValueError, match="actor_id"):
        _review(dining_db, apply=True)


def test_review_cli_default_read_only_and_explicit_apply(dining_db, tmp_path, monkeypatch, capsys):
    path = tmp_path / "review.json"
    path.write_text(json.dumps(_review_payload()))
    engine = dining_db.bind
    monkeypatch.setattr(migration, "SessionLocal", lambda: Session(engine))
    args = ["--tenant-id", "tenant-a", "--review-manifest", str(path)]
    assert migration.main(args) == 0
    assert json.loads(capsys.readouterr().out)["written_count"] == 0
    assert migration.main([*args, "--apply"]) == 2
    capsys.readouterr()
    assert migration.main([*args, "--apply", "--actor-id", "operator"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["written_count"] == 2
    path.write_text(json.dumps(report))
    args[2] = "--restore-manifest"
    assert migration.main(args) == 0
    assert json.loads(capsys.readouterr().out)["written_count"] == 0
    assert migration.main([*args, "--apply", "--actor-id", "operator"]) == 0
    assert json.loads(capsys.readouterr().out)["written_count"] == 2


def test_review_cli_rolls_back_batch_on_error(dining_db, tmp_path, monkeypatch):
    payload = _review_payload()
    payload["items"][-1]["source_content_hash"] = "b" * 64
    path = tmp_path / "review.json"
    path.write_text(json.dumps(payload))
    monkeypatch.setattr(migration, "SessionLocal", lambda: Session(dining_db.bind))
    assert (
        migration.main(
            [
                "--tenant-id",
                "tenant-a",
                "--review-manifest",
                str(path),
                "--apply",
                "--actor-id",
                "operator",
            ]
        )
        == 2
    )
    dining_db.expire_all()
    assert dining_db.get(DesignAsset, "dining-0").semantic_category == "dining"
    assert not list(dining_db.scalars(select(DesignAssetReview)))


def test_review_cli_rolls_back_assets_and_receipts_after_flush_failure(
    dining_db, tmp_path, monkeypatch
):
    path = tmp_path / "review.json"
    path.write_text(json.dumps(_review_payload()))

    def failing_session():
        db = Session(dining_db.bind)

        @event.listens_for(db, "after_flush")
        def fail_after_writes(session, context):
            raise RuntimeError("模拟写入后失败")

        return db

    monkeypatch.setattr(migration, "SessionLocal", failing_session)
    assert (
        migration.main(
            [
                "--tenant-id",
                "tenant-a",
                "--review-manifest",
                str(path),
                "--apply",
                "--actor-id",
                "operator",
            ]
        )
        == 2
    )
    dining_db.expire_all()
    assert dining_db.get(DesignAsset, "dining-0").semantic_category == "dining"
    assert dining_db.get(DesignAsset, "dining-1").version == 1
    assert not list(dining_db.scalars(select(DesignAssetReview)))


def test_legacy_restore_cannot_bypass_dining_review(dining_db):
    with pytest.raises(ValueError, match="dining-review-v1"):
        _restore_manifest(
            dining_db,
            "tenant-a",
            [
                {
                    "asset_id": "dining-0",
                    "old_semantic_category": "dining",
                    "new_semantic_category": "dining_table",
                    "old_version": 1,
                    "new_version": 2,
                }
            ],
            actor_id="restore",
            apply=True,
        )


def test_legacy_restore_default_is_read_only():
    with _db_with_asset() as db:
        asset = db.get(DesignAsset, "asset-closet")
        asset.semantic_category = "wardrobe"
        asset.version = 2
        db.commit()
        manifest = [
            {
                "asset_id": asset.id,
                "old_semantic_category": "closet",
                "new_semantic_category": "wardrobe",
                "old_version": 1,
                "new_version": 2,
            }
        ]
        assert _restore_manifest(db, "tenant-a", manifest, actor_id="restore") == 1
        assert not db.dirty
        assert asset.semantic_category == "wardrobe"
        assert _restore_manifest(db, "tenant-a", manifest, actor_id="restore", apply=True) == 1
        db.commit()
        assert asset.semantic_category == "closet"
        assert asset.version == 3


def test_review_serializes_concurrent_apply_and_restore(dining_db, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'isolated.db'}", connect_args={"timeout": 0.1})
    with engine.connect() as connection:
        dining_db.connection().connection.driver_connection.backup(
            connection.connection.driver_connection
        )
    try:
        with Session(engine) as first, Session(engine) as second:
            assert _review(first, apply=True, actor_id="first")["written_count"] == 2
            with pytest.raises(OperationalError, match="locked"):
                _review(second, apply=True, actor_id="second")
            second.rollback()
            first.commit()
            assert _review(second, apply=True, actor_id="second")["written_count"] == 0
            second.commit()
            assert _review(first, restore=True, apply=True, actor_id="first")["written_count"] == 2
            with pytest.raises(OperationalError, match="locked"):
                _review(second, restore=True, apply=True, actor_id="second")
            second.rollback()
            first.commit()
            assert (
                _review(second, restore=True, apply=True, actor_id="second")["written_count"] == 0
            )
            second.commit()
    finally:
        engine.dispose()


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
