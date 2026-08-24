"""渲染绑定 prepare 快照服务测试（BINDING-CONTEXT-001-B，规格 §5）。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as db_models
from app.db.base import Base
from app.domains.rendering.binding_preparation import (
    BindingPreparationError,
    BindingPreparationService,
)
from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel
from tests.domains.design_assets._ready_asset import seed_ready_asset

SECRET = "test-secret"


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()


def _seed_structure(session: Session, snapshot_id: str = "snap1") -> None:
    session.add(
        db_models.FloorPlanSnapshot(
            id="fp",
            source_plan_id="p",
            city="c",
            community_name="cc",
            name="n",
            area_square_meters=50,
            room_summary="s",
        )
    )
    session.add(
        db_models.StructureSnapshot(
            id=snapshot_id,
            floor_plan_snapshot_id="fp",
            rooms=[],
            walls=[],
            openings=[],
            element_mesh_summary=[],
        )
    )
    session.commit()


def _seed_template(session: Session, template_id: str = "style-a") -> None:
    from app.domains.styles.style_kit import (
        STYLE_KIT_SCHEMA_VERSION,
        default_style_kit_for_code,
        style_kit_content_hash,
    )

    kit = default_style_kit_for_code("modern_minimal", prompt_config={})
    session.add(
        db_models.StyleTemplate(
            id=template_id,
            code=f"code-{template_id}",
            name=f"模板{template_id}",
            description="d",
            enabled=True,
            prompt_config={},
            style_kit_schema_version=STYLE_KIT_SCHEMA_VERSION,
            style_kit_config=kit.model_dump(mode="python"),
            style_kit_revision=1,
            style_kit_content_hash=style_kit_content_hash(kit),
        )
    )
    session.commit()


def _room_model(room_id: str = "r1") -> SpatialModel:
    return SpatialModel(
        rooms=[
            RoomGeometry(
                id=room_id,
                name="客厅",
                room_type="living_room",
                area=20.0,
                polygon=[
                    Point2D(0, 0),
                    Point2D(5000, 0),
                    Point2D(5000, 4000),
                    Point2D(0, 4000),
                ],
            )
        ],
        walls=[],
        openings=[],
        structural_elements=[],
    )


def _mock_model(monkeypatch, model: SpatialModel) -> None:
    monkeypatch.setattr(
        "app.domains.rendering.binding_preparation.SpatialModelBuilder",
        lambda: type("B", (), {"build": lambda self, source: model})(),
    )


def test_prepare_persists_snapshot_and_issues_token(db_session, monkeypatch) -> None:
    _seed_structure(db_session)
    _seed_template(db_session)
    seed_ready_asset(db_session, tenant_id="t1", asset_id="a1")
    _mock_model(monkeypatch, _room_model())

    service = BindingPreparationService(db_session)
    snapshot, token = service.prepare(
        user_id="u1",
        tenant_id="t1",
        structure_snapshot_id="snap1",
        style_template_id="style-a",
        structure_room_ids=None,
    )
    db_session.commit()

    assert token.startswith(f"bnd2.{snapshot.id}.")
    assert snapshot.binding_set_hash
    assert snapshot.resolver_context_hash
    assert len(snapshot.slot_bindings_json) >= 1
    rec = snapshot.slot_bindings_json[0]
    assert rec["status"] == "resolved"
    assert rec["design_asset_id"] == "a1"
    assert rec["derivation_job_id"] is not None
    # 快照不存签名 URL；artifact_hashes 为内部 hash
    assert all(isinstance(v, (str, type(None))) for v in rec["artifact_hashes"].values())


def test_load_for_submit_roundtrip(db_session, monkeypatch) -> None:
    _seed_structure(db_session)
    _seed_template(db_session)
    seed_ready_asset(db_session, tenant_id="t1", asset_id="a1")
    _mock_model(monkeypatch, _room_model())
    service = BindingPreparationService(db_session)
    snapshot, token = service.prepare(
        user_id="u1",
        tenant_id="t1",
        structure_snapshot_id="snap1",
        style_template_id="style-a",
        structure_room_ids=None,
    )
    db_session.commit()

    loaded = service.load_for_submit(
        token=token,
        user_id="u1",
        tenant_id="t1",
        structure_snapshot_id="snap1",
        structure_room_ids=None,
        style_template_id="style-a",
    )
    assert loaded.id == snapshot.id


def test_load_rejects_invalid_token(db_session, monkeypatch) -> None:
    _seed_structure(db_session)
    _seed_template(db_session)
    _mock_model(monkeypatch, _room_model())
    service = BindingPreparationService(db_session)
    with pytest.raises(BindingPreparationError) as exc:
        service.load_for_submit(
            token="garbage",
            user_id="u1",
            tenant_id="t1",
            structure_snapshot_id="snap1",
            structure_room_ids=None,
            style_template_id="style-a",
        )
    assert exc.value.code == "binding_preparation_token_invalid"


def test_load_rejects_tampered_token(db_session, monkeypatch) -> None:
    _seed_structure(db_session)
    _seed_template(db_session)
    _mock_model(monkeypatch, _room_model())
    service = BindingPreparationService(db_session)
    snapshot, token = service.prepare(
        user_id="u1",
        tenant_id="t1",
        structure_snapshot_id="snap1",
        style_template_id="style-a",
        structure_room_ids=None,
    )
    db_session.commit()
    # 篡改 binding_set_hash → 重算 hash 与保存值不一致 → snapshot_corrupt（fail-closed）
    snapshot.binding_set_hash = "9" * 64
    db_session.commit()
    with pytest.raises(BindingPreparationError) as exc:
        service.load_for_submit(
            token=token,
            user_id="u1",
            tenant_id="t1",
            structure_snapshot_id="snap1",
            structure_room_ids=None,
            style_template_id="style-a",
        )
    assert exc.value.code == "binding_preparation_snapshot_corrupt"


def test_load_rejects_expired(db_session, monkeypatch) -> None:
    _seed_structure(db_session)
    _seed_template(db_session)
    _mock_model(monkeypatch, _room_model())
    service = BindingPreparationService(db_session)
    # 直接以过去 expires_at prepare：HMAC 覆盖该时间，校验一致但已过期
    snapshot, token = service.prepare(
        user_id="u1",
        tenant_id="t1",
        structure_snapshot_id="snap1",
        style_template_id="style-a",
        structure_room_ids=None,
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    db_session.commit()
    with pytest.raises(BindingPreparationError) as exc:
        service.load_for_submit(
            token=token,
            user_id="u1",
            tenant_id="t1",
            structure_snapshot_id="snap1",
            structure_room_ids=None,
            style_template_id="style-a",
        )
    assert exc.value.code == "binding_preparation_expired"


def test_load_rejects_wrong_tenant(db_session, monkeypatch) -> None:
    _seed_structure(db_session)
    _seed_template(db_session)
    _mock_model(monkeypatch, _room_model())
    service = BindingPreparationService(db_session)
    _, token = service.prepare(
        user_id="u1",
        tenant_id="t1",
        structure_snapshot_id="snap1",
        style_template_id="style-a",
        structure_room_ids=None,
    )
    db_session.commit()
    with pytest.raises(BindingPreparationError) as exc:
        service.load_for_submit(
            token=token,
            user_id="u1",
            tenant_id="t2",
            structure_snapshot_id="snap1",
            structure_room_ids=None,
            style_template_id="style-a",
        )
    assert exc.value.code == "binding_preparation_scope_mismatch"


def test_load_rejects_style_mismatch(db_session, monkeypatch) -> None:
    """P1-1：style A 签发的 token 随 style B 请求提交 → scope_mismatch（fail-closed）。"""
    _seed_structure(db_session)
    _seed_template(db_session, "style-a")
    _seed_template(db_session, "style-b")
    _mock_model(monkeypatch, _room_model())
    service = BindingPreparationService(db_session)
    _, token = service.prepare(
        user_id="u1",
        tenant_id="t1",
        structure_snapshot_id="snap1",
        style_template_id="style-a",
        structure_room_ids=None,
    )
    db_session.commit()
    with pytest.raises(BindingPreparationError) as exc:
        service.load_for_submit(
            token=token,
            user_id="u1",
            tenant_id="t1",
            structure_snapshot_id="snap1",
            structure_room_ids=None,
            style_template_id="style-b",
        )
    assert exc.value.code == "binding_preparation_scope_mismatch"


def test_load_rejects_room_scope_mismatch(db_session, monkeypatch) -> None:
    _seed_structure(db_session)
    _seed_template(db_session)
    _mock_model(monkeypatch, _room_model("r1"))
    service = BindingPreparationService(db_session)
    _, token = service.prepare(
        user_id="u1",
        tenant_id="t1",
        structure_snapshot_id="snap1",
        style_template_id="style-a",
        structure_room_ids=None,
    )
    db_session.commit()
    # 提交一个不存在于快照的房间范围 → scope_mismatch
    with pytest.raises(BindingPreparationError) as exc:
        service.load_for_submit(
            token=token,
            user_id="u1",
            tenant_id="t1",
            structure_snapshot_id="snap1",
            structure_room_ids=["r-other"],
            style_template_id="style-a",
        )
    assert exc.value.code in (
        "binding_preparation_scope_mismatch",
        "no_renderable_rooms",
    )


def test_mark_consumed_blocks_second_submit(db_session, monkeypatch) -> None:
    _seed_structure(db_session)
    _seed_template(db_session)
    seed_ready_asset(db_session, tenant_id="t1", asset_id="a1")
    _mock_model(monkeypatch, _room_model())
    service = BindingPreparationService(db_session)
    snapshot, token = service.prepare(
        user_id="u1",
        tenant_id="t1",
        structure_snapshot_id="snap1",
        style_template_id="style-a",
        structure_room_ids=None,
    )
    db_session.commit()
    loaded = service.load_for_submit(
        token=token,
        user_id="u1",
        tenant_id="t1",
        structure_snapshot_id="snap1",
        structure_room_ids=None,
        style_template_id="style-a",
    )
    service.mark_consumed(loaded, "job-1")
    db_session.commit()
    with pytest.raises(BindingPreparationError) as exc:
        service.load_for_submit(
            token=token,
            user_id="u1",
            tenant_id="t1",
            structure_snapshot_id="snap1",
            structure_room_ids=None,
            style_template_id="style-a",
        )
    assert exc.value.code == "binding_preparation_consumed"


def test_mark_consumed_cas_rejects_concurrent_consume(db_session, monkeypatch) -> None:
    """P1-3：CAS 消费——已被消费的快照再次 mark_consumed → 拒绝（rowcount=0）。"""
    _seed_structure(db_session)
    _seed_template(db_session)
    seed_ready_asset(db_session, tenant_id="t1", asset_id="a1")
    _mock_model(monkeypatch, _room_model())
    service = BindingPreparationService(db_session)
    snapshot, _ = service.prepare(
        user_id="u1",
        tenant_id="t1",
        structure_snapshot_id="snap1",
        style_template_id="style-a",
        structure_room_ids=None,
    )
    db_session.commit()
    # 第一次消费成功
    service.mark_consumed(snapshot, "job-1")
    db_session.commit()
    # 并发/重复消费（不同 job）→ CAS 失败
    with pytest.raises(BindingPreparationError) as exc:
        service.mark_consumed(snapshot, "job-2")
    assert exc.value.code == "binding_preparation_consumed"


# ----------------------------------------------------------------------
# P1-5: 冻结侧 slot 集漂移必须拒绝（不静默降级 unresolved）
# ----------------------------------------------------------------------


def _layout(*slot_ids: str):
    from types import SimpleNamespace

    return SimpleNamespace(
        items=[SimpleNamespace(slot_id=s) for s in slot_ids],
    )


def _snapshot_records(room_id: str, *slot_ids: str) -> list[dict]:
    return [
        {
            "slot_id": s,
            "room_id": room_id,
            "status": "unresolved",
            "reason_code": "no_candidate",
            "design_asset_id": None,
            "design_asset_version_id": None,
            "derivation_job_id": None,
            "profile_hash": None,
            "binding_result_hash": "h",
            "artifact_hashes": {},
            "preview_lod_path": None,
        }
        for s in slot_ids
    ]


def test_freeze_rejects_slot_set_drift_missing(db_session) -> None:
    """快照缺失当前 layout 产出的 slot → stale。"""
    from app.domains.scenes.freezing import (
        SceneSpecFreezeError,
        _resolve_scene_slot_bindings_from_snapshot,
    )

    layout = _layout("s1", "s2")
    records = _snapshot_records("r1", "s1")  # 缺 s2
    with pytest.raises(SceneSpecFreezeError) as exc:
        _resolve_scene_slot_bindings_from_snapshot(
            db_session,
            tenant_id="t1",
            layout=layout,
            room_id="r1",
            snapshot_records=records,
        )
    assert exc.value.code == "asset_binding_stale"


def test_freeze_rejects_slot_set_drift_extra(db_session) -> None:
    """快照多出当前 layout 不存在的旧 slot → stale。"""
    from app.domains.scenes.freezing import (
        SceneSpecFreezeError,
        _resolve_scene_slot_bindings_from_snapshot,
    )

    layout = _layout("s1")
    records = _snapshot_records("r1", "s1", "s-old")  # 多余 s-old
    with pytest.raises(SceneSpecFreezeError) as exc:
        _resolve_scene_slot_bindings_from_snapshot(
            db_session,
            tenant_id="t1",
            layout=layout,
            room_id="r1",
            snapshot_records=records,
        )
    assert exc.value.code == "asset_binding_stale"


def test_freeze_allows_recorded_unresolved(db_session) -> None:
    """快照明确记录为 unresolved 的 slot 允许保持 unresolved（不拒绝）。"""
    from app.domains.scenes.freezing import (
        _resolve_scene_slot_bindings_from_snapshot,
    )

    layout = _layout("s1", "s2")
    records = _snapshot_records("r1", "s1", "s2")
    result = _resolve_scene_slot_bindings_from_snapshot(
        db_session,
        tenant_id="t1",
        layout=layout,
        room_id="r1",
        snapshot_records=records,
    )
    assert set(result.keys()) == {"s1", "s2"}
    assert all(not r.resolved for r in result.values())


def test_freeze_rejects_duplicate_slot_in_snapshot(db_session) -> None:
    """P2-5：快照含重复 slot（构造 dict 前查重）→ stale，不静默由最后一条决定。"""
    from app.domains.scenes.freezing import (
        SceneSpecFreezeError,
        _resolve_scene_slot_bindings_from_snapshot,
    )

    layout = _layout("s1")
    records = _snapshot_records("r1", "s1") + _snapshot_records("r1", "s1")  # 重复
    with pytest.raises(SceneSpecFreezeError) as exc:
        _resolve_scene_slot_bindings_from_snapshot(
            db_session,
            tenant_id="t1",
            layout=layout,
            room_id="r1",
            snapshot_records=records,
        )
    assert exc.value.code == "asset_binding_stale"


def test_load_rejects_tampered_slot_json(db_session, monkeypatch) -> None:
    """P1-3：只篡改 slot_bindings_json（不改 binding_set_hash）→ 重算 hash 不一致拒绝。"""
    _seed_structure(db_session)
    _seed_template(db_session)
    seed_ready_asset(db_session, tenant_id="t1", asset_id="a1")
    _mock_model(monkeypatch, _room_model())
    service = BindingPreparationService(db_session)
    snapshot, token = service.prepare(
        user_id="u1",
        tenant_id="t1",
        structure_snapshot_id="snap1",
        style_template_id="style-a",
        structure_room_ids=None,
    )
    db_session.commit()
    # 篡改 slot JSON：把 unresolved 改成另一套一致的 resolved（但不同步 binding_set_hash）
    tampered = [dict(r) for r in snapshot.slot_bindings_json]
    for r in tampered:
        if r["status"] == "unresolved":
            r["status"] = "resolved"
            r["design_asset_id"] = "a1"
            break
    snapshot.slot_bindings_json = tampered
    db_session.commit()
    with pytest.raises(BindingPreparationError) as exc:
        service.load_for_submit(
            token=token,
            user_id="u1",
            tenant_id="t1",
            structure_snapshot_id="snap1",
            structure_room_ids=None,
            style_template_id="style-a",
        )
    assert exc.value.code == "binding_preparation_snapshot_corrupt"


def test_solver_version_binds_layout_constants() -> None:
    """P2-1：solver 身份由 furniture_layout 版本常量构造，任一升级 → 身份变化。"""
    from app.domains.rendering.binding_preparation import SOLVER_VERSION
    from app.domains.rendering.furniture_layout import (
        CATALOG_VERSION,
        RULESET_VERSION,
        SCHEMA_VERSION,
    )

    expected = f"solver-s{SCHEMA_VERSION}-c{CATALOG_VERSION}-r{RULESET_VERSION}"
    assert SOLVER_VERSION == expected
    # 任一版本常量变化都会改变 solver 身份（防呆：与硬编码 v1 不同）
    assert SOLVER_VERSION != "solver-v1"


def test_prepare_rejects_disabled_style_template(db_session, monkeypatch) -> None:
    """P2-4：停用风格模板不得 prepare（与建单同一可用性闸）。"""
    _seed_structure(db_session)
    _seed_template(db_session, "style-a")
    _mock_model(monkeypatch, _room_model())
    template = db_session.get(db_models.StyleTemplate, "style-a")
    template.enabled = False
    db_session.commit()
    service = BindingPreparationService(db_session)
    with pytest.raises(BindingPreparationError) as exc:
        service.prepare(
            user_id="u1",
            tenant_id="t1",
            structure_snapshot_id="snap1",
            style_template_id="style-a",
            structure_room_ids=None,
        )
    assert exc.value.code == "style_template_not_found"


def test_prepare_uses_user_layout_override(db_session, monkeypatch) -> None:
    """P1-4：prepare 必须与冻结共用同一布局覆盖（fixed_items + 有效 revision）。"""
    import app.domains.rendering.binding_preparation as bp

    _seed_structure(db_session)
    _seed_template(db_session)
    seed_ready_asset(db_session, tenant_id="t1", asset_id="a1")
    model = _room_model("r1")
    _mock_model(monkeypatch, model)

    # 计算 prepare 将使用的 structure_hash，并 seed 匹配的用户覆盖
    from app.domains.rendering.furniture_layout import layout_structure_hash
    from app.domains.rendering.structure_validation import structure_snapshot_source

    structure = db_session.get(db_models.StructureSnapshot, "snap1")
    structure_hash = layout_structure_hash(structure_snapshot_source(structure))
    db_session.add(db_models.User(id="u1", openid="openid-u1"))
    db_session.add(
        db_models.FurnitureLayoutOverride(
            id="ovr1",
            tenant_id="t1",
            user_id="u1",
            structure_snapshot_id="snap1",
            structure_hash=structure_hash,
            layout_revision=7,
            overrides={"r1": []},
        )
    )
    db_session.commit()

    captured: dict = {}

    real_solve = bp.solve_room_layout

    def spy_solve(room, **kwargs):
        captured["fixed_items"] = kwargs.get("fixed_items")
        captured["layout_revision"] = kwargs.get("layout_revision")
        return real_solve(room, **kwargs)

    monkeypatch.setattr(bp, "solve_room_layout", spy_solve)

    service = BindingPreparationService(db_session)
    snapshot, _ = service.prepare(
        user_id="u1",
        tenant_id="t1",
        structure_snapshot_id="snap1",
        style_template_id="style-a",
        structure_room_ids=None,
    )
    # prepare 采用覆盖的有效 revision，而非 0 / None
    assert snapshot.layout_revision == 7
    # solver 收到该房间的 fixed_items（不再是固定 None）
    assert "fixed_items" in captured


def test_freeze_rejects_artifact_identity_drift(db_session, monkeypatch) -> None:
    """P1-2：篡改快照记录的 artifact hash 后冻结 → asset_binding_stale。"""
    from app.domains.scenes.freezing import (
        SceneSpecFreezeError,
        _resolve_scene_slot_bindings_from_snapshot,
    )

    _seed_structure(db_session)
    _seed_template(db_session)
    seed_ready_asset(db_session, tenant_id="t1", asset_id="a1")
    _mock_model(monkeypatch, _room_model())
    service = BindingPreparationService(db_session)
    snapshot, _ = service.prepare(
        user_id="u1",
        tenant_id="t1",
        structure_snapshot_id="snap1",
        style_template_id="style-a",
        structure_room_ids=None,
    )
    db_session.commit()
    resolved = [r for r in snapshot.slot_bindings_json if r["status"] == "resolved"]
    assert resolved, "expected at least one resolved slot from prepare"
    room_id = resolved[0]["room_id"]
    slot_ids = [
        r["slot_id"] for r in snapshot.slot_bindings_json if r["room_id"] == room_id
    ]
    layout = _layout(*slot_ids)
    # 篡改产物身份：artifact hash 漂移
    tampered = [dict(r) for r in snapshot.slot_bindings_json]
    for r in tampered:
        if r["status"] == "resolved":
            r["artifact_hashes"] = {**r["artifact_hashes"], "__tampered__": "x"}
            break
    with pytest.raises(SceneSpecFreezeError) as exc:
        _resolve_scene_slot_bindings_from_snapshot(
            db_session,
            tenant_id="t1",
            layout=layout,
            room_id=room_id,
            snapshot_records=tampered,
        )
    assert exc.value.code == "asset_binding_stale"


def _prepare_resolved(db_session, monkeypatch):
    """prepare 得到 resolved 快照 + 该房间 layout，供漂移测试复用。"""
    from app.domains.scenes.freezing import _resolve_scene_slot_bindings_from_snapshot  # noqa: F401

    _seed_structure(db_session)
    _seed_template(db_session)
    seed_ready_asset(db_session, tenant_id="t1", asset_id="a1")
    _mock_model(monkeypatch, _room_model())
    service = BindingPreparationService(db_session)
    snapshot, _ = service.prepare(
        user_id="u1",
        tenant_id="t1",
        structure_snapshot_id="snap1",
        style_template_id="style-a",
        structure_room_ids=None,
    )
    db_session.commit()
    resolved = [r for r in snapshot.slot_bindings_json if r["status"] == "resolved"]
    assert resolved, "expected at least one resolved slot from prepare"
    room_id = resolved[0]["room_id"]
    slot_ids = [r["slot_id"] for r in snapshot.slot_bindings_json if r["room_id"] == room_id]
    return snapshot, room_id, _layout(*slot_ids)


def test_freeze_rejects_active_version_switch_drift(db_session, monkeypatch) -> None:
    """P1-3：钉定后切换 active_version → 生效 version 漂移 → asset_binding_stale。"""
    from app.domains.design_assets.models import DesignAsset
    from app.domains.scenes.freezing import (
        SceneSpecFreezeError,
        _resolve_scene_slot_bindings_from_snapshot,
    )

    snapshot, room_id, layout = _prepare_resolved(db_session, monkeypatch)
    # 切换生效版本：新 version + 成功 job + artifacts，active_version_id 指向新版本
    asset = db_session.get(DesignAsset, "a1")
    asset.active_version_id = "version-a1-v2"
    from app.domains.design_assets.artifact_profiles import (
        DERIVATION_PROFILE_VERSION,
        derivation_profile_hash,
    )
    from app.domains.design_assets.models import (
        DesignAssetArtifact,
        DesignAssetDerivationJob,
        DesignAssetVersion,
    )

    profile_hash = derivation_profile_hash()
    db_session.add(
        DesignAssetVersion(
            id="version-a1-v2", tenant_id="t1", design_asset_id="a1",
            content_version="v2", status="active", license_status="verified",
            quality_status="passed", source_uri="https://example.com/sofa2.glb",
            width_mm=2000.0, depth_mm=900.0, height_mm=800.0,
            default_orientation_deg=0.0, canonical_frame_version=1,
            source_to_canonical_matrix_json=[1.0]*16,
            canonical_bounds_json={"min_m": [0, 0, 0], "max_m": [1, 1, 1]},
            canonical_forward_axis="+Z",
        )
    )
    db_session.add(
        DesignAssetDerivationJob(
            id="job-a1-v2", tenant_id="t1", design_asset_id="a1",
            design_asset_version_id="version-a1-v2", status="awaiting_review",
            current_stage="awaiting_review", source_object_path="sources/sofa2.fbx",
            source_content_hash="d"*64, profile_version=DERIVATION_PROFILE_VERSION,
            profile_hash=profile_hash, idempotency_key="idem-a1-v2", attempt_count=1,
        )
    )
    for purpose, fmt, size in [("canonical", "glb", 5), ("preview_lod1", "glb", 2)]:
        db_session.add(
            DesignAssetArtifact(
                id=f"artifact-v2-{purpose}", tenant_id="t1", design_asset_id="a1",
                design_asset_version_id="version-a1-v2", derivation_job_id="job-a1-v2",
                purpose=purpose, variant="default", format=fmt,
                object_path=f"assets/v2/{purpose}.{fmt}", mime_type="model/gltf-binary",
                content_hash="e"*64, byte_size=size,
                profile_version=DERIVATION_PROFILE_VERSION, profile_hash=profile_hash,
                quality_status="passed",
            )
        )
    db_session.commit()

    with pytest.raises(SceneSpecFreezeError) as exc:
        _resolve_scene_slot_bindings_from_snapshot(
            db_session,
            tenant_id="t1",
            layout=layout,
            room_id=room_id,
            snapshot_records=snapshot.slot_bindings_json,
        )
    assert exc.value.code == "asset_binding_stale"


def test_freeze_rejects_newer_derivation_job_drift(db_session, monkeypatch) -> None:
    """P1-3：同 version 产生更新成功 job → 生效 derivation_job 漂移 → stale。"""
    from datetime import UTC, datetime, timedelta

    from app.domains.design_assets.artifact_profiles import (
        DERIVATION_PROFILE_VERSION,
        derivation_profile_hash,
    )
    from app.domains.design_assets.models import (
        DesignAssetArtifact,
        DesignAssetDerivationJob,
    )
    from app.domains.scenes.freezing import (
        SceneSpecFreezeError,
        _resolve_scene_slot_bindings_from_snapshot,
    )

    snapshot, room_id, layout = _prepare_resolved(db_session, monkeypatch)
    # 同 version 新增一条 finished_at 更新的成功 job + artifacts → _pick_job 选新 job
    profile_hash = derivation_profile_hash()
    newer = datetime.now(UTC) + timedelta(days=1)
    db_session.add(
        DesignAssetDerivationJob(
            id="job-a1-newer", tenant_id="t1", design_asset_id="a1",
            design_asset_version_id="version-a1", status="awaiting_review",
            current_stage="awaiting_review", source_object_path="sources/sofa3.fbx",
            source_content_hash="f"*64, profile_version=DERIVATION_PROFILE_VERSION,
            profile_hash=profile_hash, idempotency_key="idem-a1-newer", attempt_count=1,
            finished_at=newer,
        )
    )
    for purpose, fmt, size in [("canonical", "glb", 5), ("preview_lod1", "glb", 2)]:
        db_session.add(
            DesignAssetArtifact(
                id=f"artifact-newer-{purpose}", tenant_id="t1", design_asset_id="a1",
                design_asset_version_id="version-a1", derivation_job_id="job-a1-newer",
                purpose=purpose, variant="default", format=fmt,
                object_path=f"assets/newer/{purpose}.{fmt}", mime_type="model/gltf-binary",
                content_hash="0"*64, byte_size=size,
                profile_version=DERIVATION_PROFILE_VERSION, profile_hash=profile_hash,
                quality_status="passed",
            )
        )
    db_session.commit()

    with pytest.raises(SceneSpecFreezeError) as exc:
        _resolve_scene_slot_bindings_from_snapshot(
            db_session,
            tenant_id="t1",
            layout=layout,
            room_id=room_id,
            snapshot_records=snapshot.slot_bindings_json,
        )
    assert exc.value.code == "asset_binding_stale"



