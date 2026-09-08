"""渲染绑定 prepare 快照服务测试（BINDING-CONTEXT-001-B，规格 §5）。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as db_models
from app.db.base import Base
from app.domains.rendering.binding_preparation import (
    BindingPreparationError,
    BindingPreparationService,
)
from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel
from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.dining_generation import snapshot_dining_generation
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


@pytest.fixture
def shared_session_factory():
    # StaticPool 共享连接：两个 session 可见同一内存库（模拟并发事务）
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    yield factory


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


def test_prepare_detects_concurrent_context_change_via_recheck(
    shared_session_factory, monkeypatch
) -> None:
    # P2-1：prepare 主流程加载实体（装入 identity map）后，另一事务并发更新
    # StyleTemplate（改变 style_kit_revision/hash → resolver context hash）。复核必须
    # 重查数据库（expire_all）读到新值，返回 binding_prepare_context_changed，而非
    # 凭缓存签发 stale token。
    s1 = shared_session_factory()
    try:
        _seed_structure(s1)
        _seed_template(s1)
        seed_ready_asset(s1, tenant_id="t1", asset_id="a1")
        _mock_model(monkeypatch, _room_model())

        service = BindingPreparationService(s1)
        # 预加载模板入 s1 的 identity map（模拟 prepare 主流程已读取）
        template = s1.get(db_models.StyleTemplate, "style-a")
        assert template is not None

        # 并发事务：另一 session 更新 style kit revision/hash/config
        s2 = shared_session_factory()
        try:
            from app.domains.styles.style_kit import (
                default_style_kit_for_code,
                style_kit_content_hash,
            )

            t2 = s2.get(db_models.StyleTemplate, "style-a")
            kit2 = default_style_kit_for_code("modern_minimal", prompt_config={"concurrent": True})
            t2.prompt_config = {"concurrent": True}
            t2.style_kit_config = kit2.model_dump(mode="python")
            t2.style_kit_revision = t2.style_kit_revision + 1
            t2.style_kit_content_hash = style_kit_content_hash(kit2)
            s2.commit()
        finally:
            s2.close()

        # s1 执行 prepare：复核应重查到并发更新后的 context hash → 409
        with pytest.raises(BindingPreparationError) as excinfo:
            service.prepare(
                user_id="u1",
                tenant_id="t1",
                structure_snapshot_id="snap1",
                style_template_id="style-a",
                structure_room_ids=None,
            )
        assert excinfo.value.code == "binding_prepare_context_changed"
    finally:
        s1.close()


@pytest.mark.parametrize("timing", ["during_prepare", "before_submit"])
def test_installation_source_change_rejects_cached_prepare(
    shared_session_factory,
    monkeypatch,
    timing,
) -> None:
    from app.domains.design_assets.models import DesignAssetVersion
    from app.domains.rendering import binding_preparation as bp

    with shared_session_factory() as session:
        _seed_structure(session)
        _seed_template(session)
        seed_ready_asset(session, tenant_id="t1", asset_id="a1")
        _mock_model(monkeypatch, _room_model())
        version = session.get(DesignAssetVersion, "version-a1")
        original = bp.solve_model_aware_room_layout

        def concurrent_change():
            with shared_session_factory() as other:
                current = other.get(DesignAssetVersion, version.id)
                current.anchor_json = {
                    "installation_v1": {
                        "schema_version": 1,
                        "source_ref": "fixture:model-review",
                        "revision": "2",
                        "confirmed": True,
                        "mounting_mode": "floor",
                    }
                }
                other.commit()
            assert version.anchor_json is None  # 当前 Session 仍持有旧版本缓存。

        def changed_after_solve(*args, **kwargs):
            result = original(*args, **kwargs)
            concurrent_change()
            return result

        if timing == "during_prepare":
            monkeypatch.setattr(bp, "solve_model_aware_room_layout", changed_after_solve)
        request = dict(
            user_id="u1",
            tenant_id="t1",
            structure_snapshot_id="snap1",
            style_template_id="style-a",
            structure_room_ids=None,
        )
        service = BindingPreparationService(session)
        if timing == "during_prepare":
            with pytest.raises(BindingPreparationError) as error:
                service.prepare(**request)
            assert error.value.code == "binding_prepare_context_changed"
        else:
            snapshot, token = service.prepare(**request)
            session.commit()
            version = session.get(DesignAssetVersion, "version-a1")
            concurrent_change()
            with pytest.raises(BindingPreparationError) as error:
                service.load_for_submit(token=token, **request)
            assert error.value.code == "binding_preparation_stale"


def test_prepare_propagates_layout_solver_failure(db_session, monkeypatch) -> None:
    _seed_structure(db_session)
    _seed_template(db_session)
    _mock_model(monkeypatch, _room_model())

    def fail_layout(*_args, **_kwargs):
        raise LayoutSolverError(
            "LAYOUT_SOLVER_TIMEOUT",
            "家具布局计算超时，请稍后重试",
            room_id="r1",
            retryable=True,
        )

    monkeypatch.setattr(
        "app.domains.rendering.binding_preparation.solve_model_aware_room_layout",
        fail_layout,
    )

    with pytest.raises(BindingPreparationError) as exc_info:
        BindingPreparationService(db_session).prepare(
            user_id="u1",
            tenant_id="t1",
            structure_snapshot_id="snap1",
            style_template_id="style-a",
            structure_room_ids=None,
        )

    assert exc_info.value.code == "LAYOUT_SOLVER_TIMEOUT"
    assert exc_info.value.room_id == "r1"
    assert exc_info.value.retryable is True
    assert str(exc_info.value) == "家具布局计算超时，请稍后重试"
    assert db_session.query(db_models.RenderBindingPreparationSnapshot).count() == 0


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
    assert rec.get("default_orientation_deg") == 0.0
    assert (
        rec["asset_width_mm"],
        rec["asset_depth_mm"],
        rec["asset_height_mm"],
    ) == (2000.0, 900.0, 800.0)
    # 快照不存签名 URL；artifact_hashes 为内部 hash
    assert all(isinstance(v, (str, type(None))) for v in rec["artifact_hashes"].values())


def test_prepare_replays_explicit_installation_and_rejects_contract_drift(
    db_session,
    monkeypatch,
) -> None:
    from dataclasses import replace

    from app.domains.rendering import binding_preparation as bp
    from app.domains.rendering.furniture_layout import solve_room_layout
    from app.domains.rendering.furniture_model_dimensions import snapshot_model_dimensions_by_slot
    from app.domains.rendering.placement_rules import PlacementEvidence
    from app.domains.rendering.placement_snapshot import (
        placement_contract_document,
        snapshot_placement_evidence_by_slot,
    )
    from app.domains.scenes.freezing import (
        SceneSpecFreezeError,
        _resolve_scene_slot_bindings_from_snapshot,
    )

    _seed_structure(db_session)
    _seed_template(db_session)
    seed_ready_asset(db_session, tenant_id="t1", asset_id="a1")
    model = _room_model()
    _mock_model(monkeypatch, model)
    # 注入明确的测试证据，绝不声称此夹具证明生产模型或现场净空。
    evidence = PlacementEvidence(confirmed_conditions=frozenset({"passage_clearance"}))
    real_solve = bp.solve_model_aware_room_layout
    inputs = {"r1:primary:0": evidence, "r1:unused-input": PlacementEvidence()}

    def with_evidence(*args, **kwargs):
        return real_solve(*args, **kwargs, placement_evidence_by_slot=inputs)

    monkeypatch.setattr(bp, "solve_model_aware_room_layout", with_evidence)
    service = BindingPreparationService(db_session)
    request = dict(
        user_id="u1",
        tenant_id="t1",
        structure_snapshot_id="snap1",
        style_template_id="style-a",
        structure_room_ids=None,
    )
    snapshot, token = service.prepare(**request)
    records = snapshot.slot_bindings_json
    restored = snapshot_placement_evidence_by_slot(records, room_id="r1")
    assert restored == inputs
    unused = next(rec for rec in records if rec["slot_id"] == "r1:unused-input")
    assert unused["selected_in_layout"] is False
    assert unused["placement_contract"] is None
    layout = solve_room_layout(
        model.rooms[0],
        snapshot.structure_hash,
        model_dimensions_by_slot=snapshot_model_dimensions_by_slot(records, room_id="r1"),
        placement_evidence_by_slot=restored,
        dining_generation_by_slot=snapshot_dining_generation(records, room_id="r1"),
    )
    sofa = next(item for item in layout.items if item.slot_id == "r1:primary:0")
    record = next(rec for rec in records if rec["slot_id"] == sofa.slot_id)
    assert record["placement_contract"] == placement_contract_document(sofa)
    assert sofa.mounting_mode == "floor"
    _resolve_scene_slot_bindings_from_snapshot(
        db_session,
        tenant_id="t1",
        layout=layout,
        room_id="r1",
        snapshot_records=records,
    )
    changed = replace(sofa, base_elevation_mm=100)
    drifted = replace(
        layout,
        items=[changed if i.slot_id == sofa.slot_id else i for i in layout.items],
    )
    with pytest.raises(SceneSpecFreezeError, match="安装合同"):
        _resolve_scene_slot_bindings_from_snapshot(
            db_session,
            tenant_id="t1",
            layout=drifted,
            room_id="r1",
            snapshot_records=records,
        )
    record["placement_evidence"]["installation_confirmed"] = True
    with pytest.raises(BindingPreparationError) as error:
        service.load_for_submit(token=token, **request)
    assert error.value.code == "binding_preparation_snapshot_corrupt"


def test_prepare_freeze_keeps_dimensions_of_skipped_model_slots(db_session, monkeypatch) -> None:
    """真实求解回归：最终跳过的餐区尺寸仍须冻结，否则重放会凭目录尺寸加回餐区。"""
    from app.domains.design_assets.models import DesignAssetVersion
    from app.domains.rendering.furniture_layout import solve_room_layout
    from app.domains.rendering.furniture_model_dimensions import snapshot_model_dimensions_by_slot
    from app.domains.scenes.freezing import _resolve_scene_slot_bindings_from_snapshot

    _seed_structure(db_session)
    _seed_template(db_session)
    room = RoomGeometry(
        id="r1",
        name="客厅",
        room_type="living_room",
        area=10.5,
        polygon=[Point2D(0, 0), Point2D(3000, 0), Point2D(3000, 3500), Point2D(0, 3500)],
    )
    _mock_model(
        monkeypatch,
        SpatialModel(rooms=[room], walls=[], openings=[], structural_elements=[]),
    )
    for asset_id, category, width, depth, height in [
        ("sofa", "sofa", 2100, 1350, 800),
        ("tv", "tv_stand", 1800, 600, 500),
        ("ct", "coffee_table", 1200, 1000, 450),
        ("dt", "dining_table", 1800, 1600, 750),
        ("dc", "dining_chair", 450, 500, 900),
        ("sb", "sideboard", 1200, 700, 800),
    ]:
        seed_ready_asset(
            db_session,
            tenant_id="t1",
            asset_id=asset_id,
            code=asset_id,
            semantic_category=category,
            width_mm=width,
            depth_mm=depth,
            height_mm=height,
        )
        if category in {"dining_table", "dining_chair"}:
            metadata = {
                "version": "dining-metadata-v1",
                "source_ref": "fixture:review",
                "revision": "1",
                "confirmed": True,
                "kind": category,
                "coordinate_frame": "layout-aligned-mm",
                "alignment_version": "dining-alignment-v1",
                "model_dimensions_mm": [width, depth, height],
                "default_orientation_deg": 0.0,
            }
            if category == "dining_table":
                metadata["geometry"] = {
                    "version": "dining-geometry-v1",
                    "reviewed": True,
                    "shape": "rectangle",
                    "tabletop_underside_mm": 700.0,
                    "legs": [],
                    "pullback_mm": 500.0,
                    "tuck_mm": 0.0,
                    "min_seats": 2,
                    "max_seats": 4,
                }
            else:
                metadata["seat_height_mm"] = 450.0
            db_session.get(DesignAssetVersion, f"version-{asset_id}").anchor_json = {
                "dining_v1": metadata,
            }
    service = BindingPreparationService(db_session)
    request = dict(
        user_id="u1",
        tenant_id="t1",
        structure_snapshot_id="snap1",
        style_template_id="style-a",
        structure_room_ids=None,
    )
    snapshot, token = service.prepare(**request)
    db_session.commit()
    assert service.load_for_submit(token=token, **request).id == snapshot.id

    records = snapshot.slot_bindings_json
    selected = {record["slot_id"] for record in records if record["selected_in_layout"]}
    skipped = {record["slot_id"] for record in records if not record["selected_in_layout"]}
    assert selected == {"r1:primary:0", "r1:storage:0", "r1:central:0"}
    assert "r1:central:1" in skipped
    assert len(skipped) == 5  # 未选中的真实单桌及全部四个座位仍保存模型输入。
    dimensions = snapshot_model_dimensions_by_slot(records, room_id=room.id)
    assert set(dimensions) == selected | skipped
    replay = solve_room_layout(
        room,
        snapshot.structure_hash,
        room_label=room.name,
        model_dimensions_by_slot=dimensions,
        dining_generation_by_slot=snapshot_dining_generation(records, room_id=room.id),
    )
    assert {item.slot_id for item in replay.items} == selected
    bindings = _resolve_scene_slot_bindings_from_snapshot(
        db_session,
        tenant_id="t1",
        layout=replay,
        room_id=room.id,
        snapshot_records=records,
    )
    assert set(bindings) == selected
    assert all(binding.resolved for binding in bindings.values())

    # 尺寸和选中标记都必须进入整包 hash；跳过的 slot 也不允许绕过 token 完整性校验。
    for field, value in [("asset_width_mm", 1.0), ("selected_in_layout", True)]:
        tampered = [dict(record) for record in records]
        next(record for record in tampered if record["slot_id"] in skipped)[field] = value
        snapshot.slot_bindings_json = tampered
        db_session.commit()
        with pytest.raises(BindingPreparationError) as exc_info:
            service.load_for_submit(token=token, **request)
        assert exc_info.value.code == "binding_preparation_snapshot_corrupt"
    snapshot.slot_bindings_json = records
    db_session.commit()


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
    from app.domains.rendering.furniture_layout import (
        LAYOUT_SOLVER_VERSION,
        layout_structure_hash,
    )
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
            solver_version=LAYOUT_SOLVER_VERSION,
            layout_revision=7,
            overrides={"r1": []},
        )
    )
    db_session.commit()

    captured: dict = {}

    real_solve = bp.solve_model_aware_room_layout

    def spy_solve(room, structure_hash, **kwargs):
        captured["fixed_items"] = kwargs.get("fixed_items")
        captured["layout_revision"] = kwargs.get("layout_revision")
        return real_solve(room, structure_hash, **kwargs)

    monkeypatch.setattr(bp, "solve_model_aware_room_layout", spy_solve)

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
    slot_ids = [r["slot_id"] for r in snapshot.slot_bindings_json if r["room_id"] == room_id]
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
            id="version-a1-v2",
            tenant_id="t1",
            design_asset_id="a1",
            content_version="v2",
            status="active",
            license_status="verified",
            quality_status="passed",
            source_uri="https://example.com/sofa2.glb",
            width_mm=2000.0,
            depth_mm=900.0,
            height_mm=800.0,
            default_orientation_deg=0.0,
            canonical_frame_version=1,
            source_to_canonical_matrix_json=[1.0] * 16,
            canonical_bounds_json={"min_m": [0, 0, 0], "max_m": [1, 1, 1]},
            canonical_forward_axis="+Z",
        )
    )
    db_session.add(
        DesignAssetDerivationJob(
            id="job-a1-v2",
            tenant_id="t1",
            design_asset_id="a1",
            design_asset_version_id="version-a1-v2",
            status="awaiting_review",
            current_stage="awaiting_review",
            source_object_path="sources/sofa2.fbx",
            source_content_hash="d" * 64,
            profile_version=DERIVATION_PROFILE_VERSION,
            profile_hash=profile_hash,
            idempotency_key="idem-a1-v2",
            attempt_count=1,
        )
    )
    for purpose, fmt, size in [("canonical", "glb", 5), ("preview_lod1", "glb", 2)]:
        db_session.add(
            DesignAssetArtifact(
                id=f"artifact-v2-{purpose}",
                tenant_id="t1",
                design_asset_id="a1",
                design_asset_version_id="version-a1-v2",
                derivation_job_id="job-a1-v2",
                purpose=purpose,
                variant="default",
                format=fmt,
                object_path=f"assets/v2/{purpose}.{fmt}",
                mime_type="model/gltf-binary",
                content_hash="e" * 64,
                byte_size=size,
                profile_version=DERIVATION_PROFILE_VERSION,
                profile_hash=profile_hash,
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
            id="job-a1-newer",
            tenant_id="t1",
            design_asset_id="a1",
            design_asset_version_id="version-a1",
            status="awaiting_review",
            current_stage="awaiting_review",
            source_object_path="sources/sofa3.fbx",
            source_content_hash="f" * 64,
            profile_version=DERIVATION_PROFILE_VERSION,
            profile_hash=profile_hash,
            idempotency_key="idem-a1-newer",
            attempt_count=1,
            finished_at=newer,
        )
    )
    for purpose, fmt, size in [("canonical", "glb", 5), ("preview_lod1", "glb", 2)]:
        db_session.add(
            DesignAssetArtifact(
                id=f"artifact-newer-{purpose}",
                tenant_id="t1",
                design_asset_id="a1",
                design_asset_version_id="version-a1",
                derivation_job_id="job-a1-newer",
                purpose=purpose,
                variant="default",
                format=fmt,
                object_path=f"assets/newer/{purpose}.{fmt}",
                mime_type="model/gltf-binary",
                content_hash="0" * 64,
                byte_size=size,
                profile_version=DERIVATION_PROFILE_VERSION,
                profile_hash=profile_hash,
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


def _seed_snapshot_row(
    session: Session,
    *,
    sid: str,
    consumed: bool,
    expires_at: datetime,
    updated_at: datetime | None = None,
) -> None:
    row = db_models.RenderBindingPreparationSnapshot(
        id=sid,
        tenant_id="t1",
        identity_user_id="u1",
        structure_snapshot_id="snap1",
        structure_hash="h" * 64,
        layout_revision=1,
        solver_version="solver-v1",
        style_template_id="style-a",
        style_kit_content_hash=None,
        resolver_context_hash="r" * 64,
        slot_bindings_json=[],
        structure_room_ids=None,
        binding_set_hash="b" * 64,
        expires_at=expires_at,
        consumed_render_job_id=("job-1" if consumed else None),
    )
    session.add(row)
    session.commit()
    if updated_at is not None:
        from sqlalchemy import update as _upd

        session.execute(
            _upd(db_models.RenderBindingPreparationSnapshot)
            .where(db_models.RenderBindingPreparationSnapshot.id == sid)
            .values(updated_at=updated_at)
        )
        session.commit()


def test_cleanup_preparation_snapshots(db_session) -> None:
    from app.domains.rendering.binding_preparation import (
        PREPARATION_CONSUMED_RETENTION,
        PREPARATION_EXPIRED_GRACE,
        cleanup_preparation_snapshots,
    )

    now = datetime.now(UTC)
    _seed_snapshot_row(db_session, sid="fresh", consumed=False, expires_at=now + timedelta(hours=1))
    _seed_snapshot_row(
        db_session,
        sid="grace",
        consumed=False,
        expires_at=now - PREPARATION_EXPIRED_GRACE + timedelta(hours=1),
    )
    _seed_snapshot_row(
        db_session,
        sid="expired",
        consumed=False,
        expires_at=now - PREPARATION_EXPIRED_GRACE - timedelta(hours=1),
    )
    _seed_snapshot_row(
        db_session,
        sid="consumed-fresh",
        consumed=True,
        expires_at=now - timedelta(days=30),
        updated_at=now - PREPARATION_CONSUMED_RETENTION + timedelta(hours=1),
    )
    _seed_snapshot_row(
        db_session,
        sid="consumed-old",
        consumed=True,
        expires_at=now - timedelta(days=30),
        updated_at=now - PREPARATION_CONSUMED_RETENTION - timedelta(hours=1),
    )

    report = cleanup_preparation_snapshots(db_session, now=now)
    assert report["expired_deleted"] == 1
    assert report["consumed_deleted"] == 1

    remaining = set(db_session.scalars(select(db_models.RenderBindingPreparationSnapshot.id)).all())
    assert remaining == {"fresh", "grace", "consumed-fresh"}
    report2 = cleanup_preparation_snapshots(db_session, now=now)
    assert report2["expired_deleted"] == 0
    assert report2["consumed_deleted"] == 0
