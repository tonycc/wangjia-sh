"""catalog.load_ready_design_assets 三产物（plan_2d/preview_lod1/preview_lod2）挑取测试。"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db.base import Base
from app.domains.scene_compiler.catalog import load_ready_design_assets
from tests.domains.design_assets._ready_asset import seed_ready_asset


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


def test_ready_asset_picks_plan_2d_and_preview_lod2(db_session: Session) -> None:
    row = seed_ready_asset(db_session, tenant_id=DEFAULT_TENANT_ID, with_optional=True)
    row.applicable_room_type_codes_json = ["living", "living_dining"]
    ready = load_ready_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID)
    assert len(ready) == 1
    asset = ready[0]
    assert asset.plan_2d is not None
    assert asset.plan_2d.purpose == "plan_2d"
    assert asset.plan_2d.format == "webp"
    assert asset.preview_lod2 is not None
    assert asset.preview_lod2.purpose == "preview_lod2"
    assert asset.preview_lod2.byte_size == 800_000
    # preview_lod / render_lod 均指向 preview_lod1，不把 canonical 下发给 C 端
    assert asset.preview_lod.purpose == "preview_lod1"
    assert asset.render_lod.purpose == "preview_lod1"
    assert asset.render_lod.id == asset.preview_lod.id
    assert asset.render_lod.uri == asset.preview_lod.uri
    assert "canonical" not in asset.render_lod.uri
    assert asset.applicable_room_type_codes == ("living", "living_dining")


def _installation_anchor(mode="wall", revision="review-1"):
    return {
        "installation_v1": {
            "schema_version": 1,
            "source_ref": "fixture:model-review",
            "revision": revision,
            "confirmed": True,
            "mounting_mode": mode,
        }
    }


@pytest.mark.parametrize("state", ["ready", "foreign", "draft", "unqualified", "missing_artifact"])
def test_filtered_catalog_keeps_tenant_and_readiness_gates(db_session, state):
    from app.domains.design_assets.models import DesignAssetArtifact

    asset = seed_ready_asset(db_session, tenant_id=DEFAULT_TENANT_ID)
    if state == "foreign":
        asset.tenant_id = "other-tenant"
    elif state == "draft":
        asset.status = "draft"
    elif state == "unqualified":
        asset.quality_status = "failed"
    elif state == "missing_artifact":
        artifact = db_session.query(DesignAssetArtifact).filter_by(purpose="canonical").one()
        artifact.quality_status = "failed"
    db_session.commit()
    ready = load_ready_design_assets(
        db_session, tenant_id=DEFAULT_TENANT_ID, asset_ids={asset.id, "absent"},
    )
    assert [item.id for item in ready] == ([asset.id] if state == "ready" else [])
    assert load_ready_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID, asset_ids=set()) == []


def test_source_recheck_cost_depends_on_pinned_assets_not_tenant_catalog(db_session, monkeypatch):
    from sqlalchemy import event

    from app.domains.design_assets.service import DesignAssetCatalogService
    from app.domains.rendering.control_maps import RoomGeometry
    from app.domains.scene_compiler.placement_runtime import (
        installation_source_document,
        validate_installation_source_records,
    )

    asset = seed_ready_asset(db_session, tenant_id=DEFAULT_TENANT_ID)
    room = RoomGeometry("r1", "", "", None, [])
    ready = load_ready_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID)[0]
    record = {
        "room_id": room.id, "slot_id": "slot", "design_asset_id": asset.id,
        "design_asset_version_id": asset.active_version_id,
        "installation_sources": installation_source_document(ready, room),
    }
    checked = []
    original = DesignAssetCatalogService._is_resolver_ready_design

    def check(self, candidate):
        checked.append(candidate.id)
        return original(self, candidate)

    monkeypatch.setattr(DesignAssetCatalogService, "_is_resolver_ready_design", check)

    def measure(records):
        db_session.expire_all()
        checked.clear()
        queries = []

        def count(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("SELECT"):
                queries.append(statement)

        event.listen(db_session.bind, "before_cursor_execute", count)
        try:
            validate_installation_source_records(
                db_session, tenant_id=DEFAULT_TENANT_ID, records=records, rooms=[room],
            )
        finally:
            event.remove(db_session.bind, "before_cursor_execute", count)
        assert checked == [record["design_asset_id"]]
        return len(queries)

    baseline = measure([record])
    for index in range(12):
        seed_ready_asset(
            db_session, tenant_id=DEFAULT_TENANT_ID,
            asset_id=f"unrelated-{index}", code=f"unrelated-{index}",
        )
    expanded = measure([record])
    duplicated = measure([{**record, "slot_id": f"slot-{i}"} for i in range(8)])
    assert expanded == duplicated == baseline
    print(f"来源复核 SELECT：1 资产={baseline}，13 资产={expanded}，8 重复绑定={duplicated}")


def test_installation_facts_come_from_artifact_version_not_mutable_asset_root(db_session):
    from app.domains.design_assets.models import DesignAssetVersion

    asset = seed_ready_asset(db_session, tenant_id=DEFAULT_TENANT_ID)
    version = db_session.get(DesignAssetVersion, asset.active_version_id)
    asset.anchor_json = _installation_anchor("floor")
    version.anchor_json = _installation_anchor("wall")
    db_session.commit()
    ready = load_ready_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID)
    source = ready[0].installation_source
    assert source.status == "confirmed"
    assert source.origin_id == version.id
    assert source.facts.mounting_mode == "wall"
    original_hash = source.content_hash

    asset.anchor_json = _installation_anchor("ceiling")
    db_session.commit()
    unchanged = load_ready_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID)[0]
    assert unchanged.installation_source.content_hash == original_hash
    version.anchor_json = _installation_anchor("wall", "review-2")
    db_session.commit()
    changed = load_ready_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID)[0]
    assert changed.installation_source.content_hash != original_hash


def test_missing_version_installation_does_not_fall_back_to_asset_root(db_session):
    asset = seed_ready_asset(db_session, tenant_id=DEFAULT_TENANT_ID)
    asset.anchor_json = _installation_anchor()
    db_session.commit()
    ready = load_ready_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID)
    source = ready[0].installation_source
    assert source.status == "missing"
    assert source.facts is None


@pytest.mark.parametrize(
    "mismatch",
    ["tenant", "asset", "deleted", "preview_version", "active_version", "missing_version"],
)
def test_installation_source_rejects_version_scope_mismatch(db_session, monkeypatch, mismatch):
    from datetime import UTC, datetime

    from app.domains.design_assets.models import DesignAssetVersion
    from app.domains.scene_compiler import catalog as catalog_module

    asset = seed_ready_asset(db_session, tenant_id=DEFAULT_TENANT_ID)
    artifacts = catalog_module.resolve_active_artifacts(db_session, asset)
    version = db_session.get(DesignAssetVersion, asset.active_version_id)
    version.anchor_json = _installation_anchor()
    if mismatch == "tenant":
        version.tenant_id = "other-tenant"
    elif mismatch == "asset":
        version.design_asset_id = "other-asset"
    elif mismatch == "deleted":
        version.deleted_at = datetime.now(UTC)
    elif mismatch == "active_version":
        asset.active_version_id = "other-version"
    elif mismatch == "missing_version":
        artifacts["canonical"].design_asset_version_id = "missing-version"
        artifacts["preview_lod1"].design_asset_version_id = "missing-version"
    else:
        artifacts["preview_lod1"].design_asset_version_id = "other-version"
    # 模拟错误的产物关联；读取器仍必须单独校验实际版本归属。
    monkeypatch.setattr(catalog_module, "resolve_active_artifacts", lambda *_args: artifacts)
    ready = load_ready_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID)
    if mismatch == "active_version":
        # 生效版本已变时，目录入口就应排除尚无可用产物的资产。
        assert ready == []
        return
    source = ready[0].installation_source
    assert source.status == "invalid"
    assert source.facts is None
    assert source.reason_code == "installation_version_mismatch"


def test_ready_asset_without_optional_lods_still_ready(db_session: Session) -> None:
    """存量资产无 plan_2d/preview_lod2 仍 ready（可选下发，不降级）。"""
    seed_ready_asset(db_session, tenant_id=DEFAULT_TENANT_ID, with_optional=False)
    ready = load_ready_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID)
    assert len(ready) == 1
    assert ready[0].plan_2d is None
    assert ready[0].preview_lod2 is None
    assert ready[0].preview_lod is not None
    assert ready[0].render_lod is not None
    assert ready[0].render_lod.id == ready[0].preview_lod.id
    assert ready[0].render_lod.uri == ready[0].preview_lod.uri


def test_ready_asset_disambiguates_multiple_profiles(db_session: Session) -> None:
    """同 version 存在多套不同 profile 的成功任务时，编译器挑当前 profile 最新任务。"""
    from datetime import UTC, datetime

    from app.domains.design_assets.artifact_profiles import (
        DERIVATION_PROFILE_VERSION,
    )
    from app.domains.design_assets.models import (
        DesignAssetArtifact,
        DesignAssetDerivationJob,
    )

    asset = seed_ready_asset(db_session, tenant_id=DEFAULT_TENANT_ID, with_optional=False)
    # 旧 profile 任务（finished_at 更旧）
    old_job_id = "job-asset-1-old"
    db_session.add(
        DesignAssetDerivationJob(
            id=old_job_id,
            tenant_id=DEFAULT_TENANT_ID,
            design_asset_id=asset.id,
            design_asset_version_id=f"version-{asset.id}",
            status="awaiting_review",
            current_stage="awaiting_review",
            source_object_path="sources/sofa-old.fbx",
            source_content_hash="d" * 64,
            profile_version=DERIVATION_PROFILE_VERSION,
            profile_hash="old-profile-hash",
            idempotency_key="idem-old",
            attempt_count=1,
            finished_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
    )
    db_session.add(
        DesignAssetArtifact(
            id="artifact-old-preview",
            tenant_id=DEFAULT_TENANT_ID,
            design_asset_id=asset.id,
            design_asset_version_id=f"version-{asset.id}",
            derivation_job_id=old_job_id,
            purpose="preview_lod1",
            variant="default",
            format="glb",
            object_path="assets/old-preview.glb",
            mime_type="model/gltf-binary",
            content_hash="e" * 64,
            byte_size=999_999,
            profile_version=DERIVATION_PROFILE_VERSION,
            profile_hash="old-profile-hash",
            quality_status="passed",
        )
    )
    db_session.commit()

    ready = load_ready_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID)
    assert len(ready) == 1
    # 当前 profile 的任务应优先（seed_ready_asset 用的是 derivation_profile_hash()）
    assert ready[0].preview_lod.byte_size == 2_000_000
    assert ready[0].preview_lod.id == "artifact-asset-1-preview_lod1"
    assert ready[0].derivation_job_id == f"job-{asset.id}"
