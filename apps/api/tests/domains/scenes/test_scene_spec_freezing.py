"""SceneSpec 冻结装配与 create_render_job 绑定集成。"""

from __future__ import annotations

from copy import deepcopy
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.runtime_config import invalidate_cache
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.domains.rendering import error_codes
from app.domains.rendering.schemas import CreateRenderJobRequest, RoomCameraOverride
from app.domains.scenes.freezing import SceneSpecFreezeError
from app.domains.scenes.schemas import ValueSource
from app.domains.scenes.schemas_v2 import SceneSpecV2
from app.domains.scenes.service import SceneSpecSnapshotService
from app.domains.styles.seed import seed_default_style_templates
from tests.domains.test_render_job_creation import build_service, create_request
from tests.helpers.ai_models import seed_default_ai_model


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def user(db_session: Session) -> db_models.User:
    user = db_models.User(id="user-001", openid="mock-openid-001")
    db_session.add(user)
    db_session.commit()
    return user


@pytest.fixture(autouse=True)
def default_ai_model(db_session: Session) -> None:
    seed_default_ai_model(db_session)


def _orm_scenes(db_session: Session, job_id: str) -> list[db_models.RenderScene]:
    return list(
        db_session.scalars(
            select(db_models.RenderScene).where(
                db_models.RenderScene.render_job_id == job_id
            )
        )
    )


def test_create_job_binds_snapshot_per_scene(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, _queue = build_service(db_session)
    job = service.create_render_job(
        user.id, create_request(), tenant_id=DEFAULT_TENANT_ID,
    )
    scenes = _orm_scenes(db_session, job.id)
    assert scenes
    snap_ids = {scene.scene_spec_snapshot_id for scene in scenes}
    assert None not in snap_ids
    assert len(snap_ids) == len(scenes)

    loader = SceneSpecSnapshotService(db_session)
    for scene in scenes:
        assert scene.scene_spec_snapshot_id is not None
        spec = loader.load_spec(
            tenant_id=DEFAULT_TENANT_ID,
            snapshot_id=scene.scene_spec_snapshot_id,
        )
        target = next(r for r in spec.structure.rooms if r.is_target)
        assert isinstance(spec, SceneSpecV2)
        assert spec.metadata.schema_version == 3
        assert spec.metadata.input_contract.prompt_template_hash
        assert spec.design.frozen_prompt
        assert target.id == scene.structure_room_id
        orm_job = db_session.get(db_models.RenderJob, job.id)
        assert orm_job is not None
        assert spec.metadata.structure_snapshot_id == orm_job.structure_snapshot_id


def test_create_job_freezes_style_kit_and_ignores_later_template_edits(
    db_session: Session,
    user: db_models.User,
) -> None:
    from app.domains.styles.schemas import UpdateStyleTemplateRequest
    from app.domains.styles.service import StyleTemplateService

    seed_default_style_templates(db_session)
    style = db_session.get(db_models.StyleTemplate, "style-modern-minimal")
    assert style is not None
    frozen_revision = style.style_kit_revision
    frozen_hash = style.style_kit_content_hash

    service, _queue = build_service(db_session)
    job = service.create_render_job(
        user.id,
        create_request(style_template_id="style-modern-minimal"),
        tenant_id=DEFAULT_TENANT_ID,
    )
    scenes = _orm_scenes(db_session, job.id)
    loader = SceneSpecSnapshotService(db_session)
    specs = [
        loader.load_spec(
            tenant_id=DEFAULT_TENANT_ID,
            snapshot_id=scene.scene_spec_snapshot_id,
        )
        for scene in scenes
        if scene.scene_spec_snapshot_id
    ]
    assert specs
    for spec in specs:
        assert spec.design.style_kit is not None
        assert spec.metadata.style_kit_revision == frozen_revision
        assert spec.metadata.style_kit_content_hash == frozen_hash

    StyleTemplateService(db_session).update_template(
        "style-modern-minimal",
        UpdateStyleTemplateRequest(
            prompt_config={
                "style_keywords": ["事后修改"],
                "material_keywords": ["x"],
                "lighting": "y",
                "negative_prompt": "z",
            },
        ),
    )
    style_after = db_session.get(db_models.StyleTemplate, "style-modern-minimal")
    assert style_after is not None
    assert style_after.style_kit_revision == (frozen_revision or 0) + 1
    assert style_after.style_kit_content_hash != frozen_hash

    for scene in scenes:
        assert scene.scene_spec_snapshot_id is not None
        reloaded = loader.load_spec(
            tenant_id=DEFAULT_TENANT_ID,
            snapshot_id=scene.scene_spec_snapshot_id,
        )
        assert reloaded.metadata.style_kit_revision == frozen_revision
        assert reloaded.metadata.style_kit_content_hash == frozen_hash


def test_create_job_freezes_approved_style_reference_snapshot(
    db_session: Session,
    user: db_models.User,
) -> None:
    seed_default_style_templates(db_session)
    db_session.add(
        db_models.StyleReferenceAsset(
            id="style-ref-approved",
            tenant_id=DEFAULT_TENANT_ID,
            style_template_id="style-modern-minimal",
            room_family="all",
            object_path="style-references/default/style-modern-minimal/all/r1.png",
            content_hash="a" * 64,
            mime_type="image/png",
            width=1200,
            height=800,
            byte_size=1024,
            revision=1,
            status="active",
            quality_status="approved",
            license_status="approved",
            license_name="internal-license",
        )
    )
    db_session.commit()

    service, _queue = build_service(db_session)
    job = service.create_render_job(
        user.id,
        create_request(style_template_id="style-modern-minimal"),
        tenant_id=DEFAULT_TENANT_ID,
    )
    scene = _orm_scenes(db_session, job.id)[0]
    assert scene.scene_spec_snapshot_id is not None
    spec = SceneSpecSnapshotService(db_session).load_spec(
        tenant_id=DEFAULT_TENANT_ID,
        snapshot_id=scene.scene_spec_snapshot_id,
    )
    assert isinstance(spec, SceneSpecV2)
    assert spec.design.style_reference is not None
    assert spec.design.style_reference.asset_id == "style-ref-approved"
    assert spec.design.style_reference.content_hash == "a" * 64
    assert spec.metadata.input_contract.style_reference_recipe_version == (
        "style-reference-recipe-v2"
    )

    row = db_session.get(db_models.StyleReferenceAsset, "style-ref-approved")
    assert row is not None
    row.status = "inactive"
    db_session.commit()
    reloaded = SceneSpecSnapshotService(db_session).load_spec(
        tenant_id=DEFAULT_TENANT_ID,
        snapshot_id=scene.scene_spec_snapshot_id,
    )
    assert reloaded.design.style_reference.asset_id == "style-ref-approved"
    assert reloaded.design.style_reference.status == "active"


def test_required_style_reference_mode_rejects_missing_asset(
    db_session: Session,
    user: db_models.User,
) -> None:
    db_session.add(
        db_models.AdminConfig(
            id="cfg-style-reference-required",
            tenant_id=DEFAULT_TENANT_ID,
            key="rendering",
            value_json={"render_style_reference_mode": "required"},
        )
    )
    db_session.commit()
    invalidate_cache(DEFAULT_TENANT_ID)
    service, _queue = build_service(db_session)

    with pytest.raises(SceneSpecFreezeError) as exc:
        service.create_render_job(
            user.id,
            create_request(style_template_id="style-modern-minimal"),
            tenant_id=DEFAULT_TENANT_ID,
        )

    assert exc.value.code == error_codes.INPUT_STYLE_REFERENCE_MISSING
    assert db_session.scalar(
        select(func.count()).select_from(db_models.RenderJob)
    ) == 0
    invalidate_cache(DEFAULT_TENANT_ID)


def test_create_job_with_camera_marks_user_override_source(
    db_session: Session,
    user: db_models.User,
) -> None:
    from app.domains.rendering.control_maps import Point2D, SpatialModelBuilder
    from app.domains.rendering.room_openings import point_in_polygon
    from app.domains.rendering.structure_validation import structure_snapshot_source

    service, _queue = build_service(db_session)
    probe = service.create_render_job(
        user.id, create_request(), tenant_id=DEFAULT_TENANT_ID,
    )
    orm_job = db_session.get(db_models.RenderJob, probe.id)
    assert orm_job is not None and orm_job.structure_snapshot is not None
    model = SpatialModelBuilder().build(
        structure_snapshot_source(orm_job.structure_snapshot)
    )
    room = next(r for r in model.rooms if r.id == "843")
    # 取多边形内两点作为合法机位（与统一机位校验同口径）
    xs = [p.x for p in room.polygon]
    ys = [p.y for p in room.polygon]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    eye = (cx - 200.0, cy - 200.0)
    target = (cx + 200.0, cy + 200.0)
    assert point_in_polygon(Point2D(*eye), room.polygon)
    assert point_in_polygon(Point2D(*target), room.polygon)

    job = service.create_render_job(
        user.id,
        CreateRenderJobRequest(
            plan_id="kjl-sz-sunshine-a2",
            style_template_id="style-modern-minimal",
            structure_room_ids=["843"],
            room_cameras=[
                RoomCameraOverride(
                    room_id="843",
                    eye_x_mm=eye[0],
                    eye_y_mm=eye[1],
                    target_x_mm=target[0],
                    target_y_mm=target[1],
                    eye_height_mm=1600,
                    target_height_mm=1000,
                    fov_horizontal_deg=65,
                )
            ],
        ),
        tenant_id=DEFAULT_TENANT_ID,
    )
    scene = _orm_scenes(db_session, job.id)[0]
    assert scene.scene_spec_snapshot_id is not None
    spec = SceneSpecSnapshotService(db_session).load_spec(
        tenant_id=DEFAULT_TENANT_ID,
        snapshot_id=scene.scene_spec_snapshot_id,
    )
    assert spec.presentation.camera.source == ValueSource.USER_OVERRIDE
    assert spec.presentation.camera.plan_eye.x == pytest.approx(eye[0], abs=0.5)
    assert spec.presentation.camera.plan_eye.y == pytest.approx(eye[1], abs=0.5)


def test_create_job_freezes_complete_user_camera(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, _queue = build_service(db_session)
    job = service.create_render_job(
        user.id,
        create_request(),
        tenant_id=DEFAULT_TENANT_ID,
    )
    scene = _orm_scenes(db_session, job.id)[0]
    spec = SceneSpecSnapshotService(db_session).load_spec(
        tenant_id=DEFAULT_TENANT_ID,
        snapshot_id=scene.scene_spec_snapshot_id,
    )

    assert isinstance(spec, SceneSpecV2)
    viewport = spec.presentation.viewport_contract
    assert viewport is not None
    assert viewport.camera_preset_id == "user-selected-v1:843"
    assert viewport.eye_mm.model_dump() == {
        "x": -17800.0,
        "y": 1600.0,
        "z": -1700.0,
    }
    assert viewport.target_mm.model_dump() == {
        "x": -14500.0,
        "y": 1000.0,
        "z": 500.0,
    }
    assert viewport.fov_horizontal_deg == 65
    assert viewport.requested_output.width == 960
    assert viewport.requested_output.height == 1280


def _room_center_camera(
    db_session: Session, job_id: str
) -> tuple[tuple[float, float], tuple[float, float]]:
    """mock 户型 843 房间的合法机位基线（多边形内、间距 > 300mm）。"""
    from app.domains.rendering.control_maps import SpatialModelBuilder
    from app.domains.rendering.structure_validation import structure_snapshot_source

    orm_job = db_session.get(db_models.RenderJob, job_id)
    assert orm_job is not None and orm_job.structure_snapshot is not None
    model = SpatialModelBuilder().build(
        structure_snapshot_source(orm_job.structure_snapshot)
    )
    room = next(r for r in model.rooms if r.id == "843")
    xs = [p.x for p in room.polygon]
    ys = [p.y for p in room.polygon]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    # 多边形中心 ±300mm：对间距约 848mm > 300mm，是合法用户机位
    return (cx - 300.0, cy - 300.0), (cx + 300.0, cy + 300.0)


def _camera_request(
    eye: tuple[float, float], target: tuple[float, float]
) -> CreateRenderJobRequest:
    return CreateRenderJobRequest(
        plan_id="kjl-sz-sunshine-a2",
        style_template_id="style-modern-minimal",
        structure_room_ids=["843"],
        room_cameras=[
            RoomCameraOverride(
                room_id="843",
                eye_x_mm=eye[0],
                eye_y_mm=eye[1],
                target_x_mm=target[0],
                target_y_mm=target[1],
                eye_height_mm=1600,
                target_height_mm=1000,
                fov_horizontal_deg=65,
            )
        ],
    )


def test_create_job_rejects_camera_outside_room_with_client_error(
    db_session: Session,
    user: db_models.User,
) -> None:
    """用户机位越出目标房间 → 建单客户端错误(→422)，不建 job、不冻结默认机位。

    设计「用户机位不得静默改道」：非法机位不得在 Builder 里被静默替换成系统
    默认机位后再冻结——worker 看到的必须不是用户没确认的视角。
    """
    service, _queue = build_service(db_session)
    probe = service.create_render_job(
        user.id, create_request(), tenant_id=DEFAULT_TENANT_ID,
    )
    eye, target = _room_center_camera(db_session, probe.id)
    outside_eye = (eye[0] - 1.0e5, eye[1] - 1.0e5)  # 有限但远在房间多边形外

    with pytest.raises(SceneSpecFreezeError) as exc:
        service.create_render_job(
            user.id,
            _camera_request(outside_eye, target),
            tenant_id=DEFAULT_TENANT_ID,
        )
    assert exc.value.code == "input_camera_invalid"
    assert exc.value.is_client_error

    # 事务整单回滚：不建 job/scene/快照、不扣配额
    assert db_session.scalar(
        select(func.count()).select_from(db_models.RenderJob)
    ) == 1  # 只剩 probe
    assert db_session.scalar(
        select(func.count()).select_from(db_models.DailyQuotaLedger)
    ) == 1


def test_create_job_rejects_degenerate_camera_separation(
    db_session: Session,
    user: db_models.User,
) -> None:
    """eye/target 间距 < 300mm（forward 退化）→ 建单客户端错误，不静默回退默认机位。"""
    service, _queue = build_service(db_session)
    probe = service.create_render_job(
        user.id, create_request(), tenant_id=DEFAULT_TENANT_ID,
    )
    eye, target = _room_center_camera(db_session, probe.id)
    near_target = (eye[0] + 100.0, eye[1] + 100.0)  # 同房间、间距约 141mm < 300mm

    with pytest.raises(SceneSpecFreezeError) as exc:
        service.create_render_job(
            user.id,
            _camera_request(eye, near_target),
            tenant_id=DEFAULT_TENANT_ID,
        )
    assert exc.value.code == "input_camera_invalid"
    assert exc.value.is_client_error


def test_create_job_rejects_non_finite_camera(
    db_session: Session,
    user: db_models.User,
) -> None:
    """非有限坐标(NaN/inf 经 JSON 进入)→ 建单客户端错误。"""
    service, _queue = build_service(db_session)
    probe = service.create_render_job(
        user.id, create_request(), tenant_id=DEFAULT_TENANT_ID,
    )
    eye, target = _room_center_camera(db_session, probe.id)

    with pytest.raises(SceneSpecFreezeError) as exc:
        service.create_render_job(
            user.id,
            _camera_request((float("nan"), eye[1]), target),
            tenant_id=DEFAULT_TENANT_ID,
        )
    assert exc.value.code == "input_camera_invalid"
    assert exc.value.is_client_error


def test_style_change_after_create_does_not_mutate_snapshot(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, _queue = build_service(db_session)
    job = service.create_render_job(
        user.id, create_request(), tenant_id=DEFAULT_TENANT_ID,
    )
    scene = _orm_scenes(db_session, job.id)[0]
    snap_id = scene.scene_spec_snapshot_id
    assert snap_id
    before = SceneSpecSnapshotService(db_session).get(
        tenant_id=DEFAULT_TENANT_ID, snapshot_id=snap_id,
    )
    before_json = before.canonical_json
    before_hash = before.content_hash

    orm_job = db_session.get(db_models.RenderJob, job.id)
    assert orm_job is not None
    style = db_session.get(db_models.StyleTemplate, orm_job.style_template_id)
    assert style is not None
    style.prompt_config = {**dict(style.prompt_config or {}), "mood": "被篡改"}
    db_session.commit()

    after = SceneSpecSnapshotService(db_session).get(
        tenant_id=DEFAULT_TENANT_ID, snapshot_id=snap_id,
    )
    assert after.canonical_json == before_json
    assert after.content_hash == before_hash


def test_idempotent_create_does_not_duplicate_snapshots(
    db_session: Session,
    user: db_models.User,
) -> None:
    service, _queue = build_service(db_session)
    first = service.create_render_job(
        user.id,
        create_request(),
        tenant_id=DEFAULT_TENANT_ID,
        idempotency_key="idem-1",
    )
    second = service.create_render_job(
        user.id,
        create_request(),
        tenant_id=DEFAULT_TENANT_ID,
        idempotency_key="idem-1",
    )
    assert first.id == second.id
    snap_count = db_session.scalar(
        select(func.count()).select_from(db_models.SceneSpecSnapshot)
    )
    assert snap_count == len(_orm_scenes(db_session, first.id))


def test_freeze_rejects_mismatched_structure_room_id_without_single_room_fallback(
    db_session: Session,
    user: db_models.User,
) -> None:
    """structure_room_id 未命中时不得回退到唯一有效房间。"""
    from app.domains.rendering.control_maps import SpatialModelBuilder
    from app.domains.rendering.structure_validation import structure_snapshot_source
    from app.domains.scenes.freezing import SceneSpecFreezeError, freeze_job_scenes

    service, _queue = build_service(db_session)
    probe = service.create_render_job(
        user.id, create_request(), tenant_id=DEFAULT_TENANT_ID,
    )
    orm_job = db_session.get(db_models.RenderJob, probe.id)
    assert orm_job is not None and orm_job.structure_snapshot is not None
    model = SpatialModelBuilder().build(
        structure_snapshot_source(orm_job.structure_snapshot)
    )
    assert len(model.rooms) >= 1

    bad_scene = db_models.RenderScene(
        id="scene-bad-room",
        render_job_id=orm_job.id,
        room_type="客厅",
        structure_room_id="broken-room",
        status="PENDING",
    )
    db_session.add(bad_scene)
    db_session.flush()

    with pytest.raises(SceneSpecFreezeError) as exc:
        freeze_job_scenes(
            db_session,
            job=orm_job,
            structure_snapshot=orm_job.structure_snapshot,
            style_template=orm_job.style_template,
            scenes=[bad_scene],
        )
    assert exc.value.code == "target_room_missing"
    assert bad_scene.scene_spec_snapshot_id is None


def test_obsolete_override_slots_do_not_fail_create_job(
    db_session: Session,
    user: db_models.User,
) -> None:
    """布局保存可能残留已退出 catalog 的旧 slot；冻结应忽略而非 500。"""
    from app.domains.rendering.control_maps import SpatialModelBuilder
    from app.domains.rendering.furniture_layout import (
        layout_structure_hash,
        solve_room_layout,
    )
    from app.domains.rendering.structure_validation import structure_snapshot_source
    from app.domains.scenes.schemas import ValueSource

    service, _queue = build_service(db_session)
    probe = service.create_render_job(
        user.id, create_request(), tenant_id=DEFAULT_TENANT_ID,
    )
    orm_job = db_session.get(db_models.RenderJob, probe.id)
    assert orm_job is not None and orm_job.structure_snapshot is not None
    source = structure_snapshot_source(orm_job.structure_snapshot)
    structure_hash = layout_structure_hash(source)
    model = SpatialModelBuilder().build(source)
    room = next(r for r in model.rooms if r.id == "843")
    baseline = solve_room_layout(
        room,
        structure_hash=structure_hash,
        room_label=room.name or room.room_type,
        openings=model.openings,
    )
    assert baseline.items, "fixture room must place at least one catalog item"
    pinned = baseline.items[0]

    obsolete_slot = f"{room.id}:legacy_removed:0"
    db_session.add(
        db_models.FurnitureLayoutOverride(
            id="ov-obsolete-slots",
            tenant_id=DEFAULT_TENANT_ID,
            user_id=user.id,
            structure_snapshot_id=orm_job.structure_snapshot_id,
            structure_hash=structure_hash,
            layout_revision=2,
            overrides={
                room.id: [
                    {
                        "slot_id": obsolete_slot,
                        "name": "已下线家具",
                        "role": "legacy_removed",
                        "x_mm": 1500.0,
                        "y_mm": 1500.0,
                        "width_mm": 800,
                        "depth_mm": 600,
                        "height_mm": 700,
                        "orientation_deg": 0.0,
                    },
                    pinned.to_dict(),
                ]
            },
        )
    )
    db_session.commit()

    job = service.create_render_job(
        user.id,
        create_request(),
        tenant_id=DEFAULT_TENANT_ID,
    )
    scene = next(s for s in _orm_scenes(db_session, job.id) if s.structure_room_id == "843")
    assert scene.scene_spec_snapshot_id is not None
    spec = SceneSpecSnapshotService(db_session).load_spec(
        tenant_id=DEFAULT_TENANT_ID,
        snapshot_id=scene.scene_spec_snapshot_id,
    )
    by_source = {item.slot_id: item.source for item in spec.design.furniture_instances}
    assert obsolete_slot not in by_source
    assert by_source.get(pinned.slot_id) == ValueSource.USER_OVERRIDE


def test_freeze_failure_rolls_back_even_if_caller_commits(
    db_session: Session,
    user: db_models.User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """冻结失败后 Service 必须自行 rollback，调用方再 commit 也不能留下残缺任务。"""
    from app.domains.scenes.freezing import SceneSpecFreezeError

    service, _queue = build_service(db_session)

    def _boom(*_args, **_kwargs):
        raise SceneSpecFreezeError("forced", "freeze failed for test")

    monkeypatch.setattr(
        "app.domains.rendering.service.freeze_job_scenes",
        _boom,
    )
    with pytest.raises(SceneSpecFreezeError):
        service.create_render_job(
            user.id, create_request(), tenant_id=DEFAULT_TENANT_ID,
        )
    db_session.commit()
    assert db_session.scalar(select(func.count()).select_from(db_models.RenderJob)) == 0
    assert (
        db_session.scalar(select(func.count()).select_from(db_models.RenderScene)) == 0
    )
    assert (
        db_session.scalar(
            select(func.count()).select_from(db_models.SceneSpecSnapshot)
        )
        == 0
    )
    assert (
        db_session.scalar(
            select(func.count()).select_from(db_models.DailyQuotaLedger)
        )
        == 0
    )


def test_historical_null_snapshot_binding_still_readable(db_session: Session) -> None:
    seed_default_style_templates(db_session)
    db_session.commit()
    user = db_models.User(id="u-hist", openid="hist-openid")
    plan = db_models.FloorPlanSnapshot(
        id="fps-hist",
        source_plan_id="p",
        city="深圳",
        community_name="c",
        name="n",
        area_square_meters=Decimal("80"),
        room_summary="1室",
    )
    structure = db_models.StructureSnapshot(
        id="ss-hist",
        floor_plan_snapshot_id=plan.id,
        rooms=[{"id": "r1", "roomType": "卧室"}],
        walls=[],
        openings=[],
        element_mesh_summary=[],
    )
    style = db_session.scalar(select(db_models.StyleTemplate).limit(1))
    assert style is not None
    job = db_models.RenderJob(
        id="job-hist",
        tenant_id=DEFAULT_TENANT_ID,
        user_id=user.id,
        floor_plan_snapshot_id=plan.id,
        structure_snapshot_id=structure.id,
        style_template_id=style.id,
        status="QUEUED",
    )
    scene = db_models.RenderScene(
        id="scene-hist",
        render_job_id=job.id,
        room_type="卧室",
        structure_room_id="r1",
        scene_spec_snapshot_id=None,
        status="PENDING",
    )
    db_session.add_all([user, plan, structure, job, scene])
    db_session.commit()
    reloaded = db_session.get(db_models.RenderScene, "scene-hist")
    assert reloaded is not None
    assert reloaded.scene_spec_snapshot_id is None


def _bindings_for_snapshot(
    db_session: Session,
    structure_snapshot_id: str,
    *,
    resolved_slot_id: str,
    resolved_asset_id: str | None,
) -> list:
    """按当前结构快照的布局签发完整绑定（与冻结校验同源）。"""
    from app.core.config import get_settings
    from app.domains.design_assets.active_artifacts import (
        BINDING_TOKEN_PURPOSES,
        resolve_asset_binding_snapshot,
    )
    from app.domains.design_assets.binding_token import (
        binding_token_document,
        compute_binding_token,
    )
    from app.domains.design_assets.models import DesignAsset
    from app.domains.floorplans.service import FloorPlanService
    from app.domains.rendering.schemas import (
        ResolvedSlotBinding,
        UnresolvedSlotBinding,
    )
    from app.integrations.kujiale.cache import KujialeCache
    from app.integrations.kujiale.mock import MockKujialeAdapter

    fps = FloorPlanService(
        db_session=db_session,
        adapter=MockKujialeAdapter(),
        cache=KujialeCache(db_session),
    )
    layout = fps.get_structure_layout(structure_snapshot_id)
    revision = layout.layout_revision
    secret = get_settings().jwt_secret_key
    bindings: list = []
    for room in layout.rooms:
        room_id = room.room_id
        for item in room.items:
            slot_id = item.slot_id
            if slot_id == resolved_slot_id and resolved_asset_id is not None:
                asset = db_session.get(DesignAsset, resolved_asset_id)
                snapshot = resolve_asset_binding_snapshot(db_session, asset)
                doc = binding_token_document(
                    tenant_id=DEFAULT_TENANT_ID,
                    structure_snapshot_id=structure_snapshot_id,
                    room_id=room_id,
                    slot_id=slot_id,
                    status="resolved",
                    asset_id=snapshot.asset_id,
                    design_asset_version_id=snapshot.design_asset_version_id,
                    derivation_job_id=snapshot.derivation_job_id,
                    profile_hash=snapshot.profile_hash,
                    layout_revision=revision,
                    unresolved_reason=None,
                    artifact_hashes=snapshot.artifact_hashes(),
                )
                bindings.append(
                    ResolvedSlotBinding(
                        status="resolved",
                        slot_id=slot_id,
                        asset_id=resolved_asset_id,
                        binding_token=compute_binding_token(doc, secret),
                    )
                )
            else:
                doc = binding_token_document(
                    tenant_id=DEFAULT_TENANT_ID,
                    structure_snapshot_id=structure_snapshot_id,
                    room_id=room_id,
                    slot_id=slot_id,
                    status="unresolved",
                    asset_id=None,
                    design_asset_version_id=None,
                    derivation_job_id=None,
                    profile_hash=None,
                    layout_revision=revision,
                    unresolved_reason="no_match",
                    artifact_hashes={key: None for key in BINDING_TOKEN_PURPOSES},
                )
                bindings.append(
                    UnresolvedSlotBinding(
                        status="unresolved",
                        slot_id=slot_id,
                        reason_code="no_match",
                        binding_token=compute_binding_token(doc, secret),
                    )
                )
    return bindings


def _two_phase_bindings(
    db_session: Session,
    *,
    plan_id: str,
    resolved_slot_id: str,
    resolved_asset_id: str | None,
) -> tuple[str, list]:
    """M4-6 所见绑定两步流程：建结构快照 → 布局接口下发逐 slot token → 构造完整绑定。

    返回 (structure_snapshot_id, asset_bindings)。目标 slot 标记 resolved 并用
    服务端同一 resolve_asset_binding_snapshot + 上下文重签 token（与冻结校验一致）；
    其余 slot 沿用布局接口下发的 token（保持其 resolved/unresolved 状态）。空覆盖时
    layout_revision=0。
    """
    from app.domains.floorplans.service import FloorPlanService
    from app.integrations.kujiale.cache import KujialeCache
    from app.integrations.kujiale.mock import MockKujialeAdapter

    fps = FloorPlanService(
        db_session=db_session,
        adapter=MockKujialeAdapter(),
        cache=KujialeCache(db_session),
    )
    snap = fps.create_snapshots(plan_id)
    structure_snapshot_id = snap.structure_snapshot.id
    return structure_snapshot_id, _bindings_for_snapshot(
        db_session,
        structure_snapshot_id,
        resolved_slot_id=resolved_slot_id,
        resolved_asset_id=resolved_asset_id,
    )


def test_freeze_pins_client_asset_binding_and_artifacts(
    db_session: Session,
    user: db_models.User,
) -> None:
    """M4-1/D5+D2：携带所见绑定引用 → 冻结钉定 asset_id 与 artifact 快照。"""
    from tests.domains.design_assets._ready_asset import seed_ready_asset

    asset = seed_ready_asset(
        db_session, tenant_id=DEFAULT_TENANT_ID, asset_id="asset-storage",
        code="storage", name="储物柜", semantic_category="storage",
    )
    snapshot_id, bindings = _two_phase_bindings(
        db_session,
        plan_id="kjl-sz-sunshine-a2",
        resolved_slot_id="843:storage:0",
        resolved_asset_id=asset.id,
    )
    service, _queue = build_service(db_session)
    request = create_request().model_copy(
        update={
            "structure_snapshot_id": snapshot_id,
            "asset_bindings": bindings,
        }
    )
    job = service.create_render_job(user.id, request, tenant_id=DEFAULT_TENANT_ID)
    scenes = _orm_scenes(db_session, job.id)
    loader = SceneSpecSnapshotService(db_session)
    spec = loader.load_spec(
        tenant_id=DEFAULT_TENANT_ID,
        snapshot_id=scenes[0].scene_spec_snapshot_id,
    )
    pinned = [
        inst
        for inst in spec.design.furniture_instances
        if inst.asset_id == asset.id
    ]
    assert pinned, "引用命中的 slot 应钉定 asset_id"
    for inst in pinned:
        assert inst.resolution_status == "resolved"
        snaps = spec.design.furniture_artifacts.get(inst.slot_id) or []
        assert snaps, f"slot {inst.slot_id} 应有 artifact 快照"
        assert all(s.asset_id == asset.id for s in snaps)
        assert all(s.design_asset_version_id == asset.active_version_id for s in snaps)
        assert all(s.content_hash for s in snaps)
        purposes = [s.purpose for s in snaps]
        assert purposes == sorted(purposes)


def test_compat_reresolve_marks_resolved_and_keeps_ai_control(
    db_session: Session,
    user: db_models.User,
) -> None:
    """asset_bindings=None 补解析成功必须 resolved，并保留 ai_control。"""
    from app.domains.design_assets import constants as C
    from app.domains.design_assets.artifact_profiles import (
        DERIVATION_PROFILE_VERSION,
        derivation_profile_hash,
    )
    from app.domains.design_assets.models import DesignAssetArtifact
    from tests.domains.design_assets._ready_asset import seed_ready_asset

    asset = seed_ready_asset(
        db_session, tenant_id=DEFAULT_TENANT_ID, asset_id="asset-storage",
        code="storage", name="储物柜", semantic_category="storage",
    )
    db_session.add(
        DesignAssetArtifact(
            id="artifact-ai_control",
            tenant_id=DEFAULT_TENANT_ID,
            design_asset_id=asset.id,
            design_asset_version_id=asset.active_version_id,
            derivation_job_id=f"job-{asset.id}",
            purpose="ai_control",
            variant="default",
            format="glb",
            object_path="assets/ai_control.glb",
            mime_type="model/gltf-binary",
            content_hash="d" * 64,
            byte_size=1000,
            profile_version=DERIVATION_PROFILE_VERSION,
            profile_hash=derivation_profile_hash(),
            quality_status=C.QUALITY_STATUS_PASSED,
        )
    )
    db_session.commit()
    service, _queue = build_service(db_session)
    job = service.create_render_job(
        user.id, create_request(), tenant_id=DEFAULT_TENANT_ID,
    )
    scenes = _orm_scenes(db_session, job.id)
    loader = SceneSpecSnapshotService(db_session)
    spec = loader.load_spec(
        tenant_id=DEFAULT_TENANT_ID,
        snapshot_id=scenes[0].scene_spec_snapshot_id,
    )
    pinned = [
        inst
        for inst in spec.design.furniture_instances
        if inst.asset_id == asset.id
    ]
    assert pinned, "兼容补解析应钉定命中的 storage 资产"
    for inst in pinned:
        assert inst.resolution_status == "resolved"
        snaps = spec.design.furniture_artifacts.get(inst.slot_id) or []
        assert any(item.purpose == "ai_control" for item in snaps)
    # 默认 v7 冻结：产物钉定后 prompt 走真几何 + 几何控制图，不宣称 footprint。
    assert "真几何实体投影" in spec.design.frozen_prompt
    assert spec.metadata.input_contract.control_renderer_version == "control-renderer-v7"
    assert "深度控制图" in spec.design.frozen_prompt


def test_freeze_rejects_stale_asset_binding(
    db_session: Session,
    user: db_models.User,
) -> None:
    """M4-6 fail-fast：所见绑定 token 与服务端重算不符（重派生/换版/篡改）→ 冻结报错。"""
    from app.domains.rendering.schemas import ResolvedSlotBinding
    from tests.domains.design_assets._ready_asset import seed_ready_asset

    asset = seed_ready_asset(
        db_session, tenant_id=DEFAULT_TENANT_ID, asset_id="asset-storage",
        code="storage", name="储物柜", semantic_category="storage",
    )
    snapshot_id, bindings = _two_phase_bindings(
        db_session,
        plan_id="kjl-sz-sunshine-a2",
        resolved_slot_id="843:storage:0",
        resolved_asset_id=asset.id,
    )
    # 篡改目标 slot 的 token（模拟所见产物已漂移/版本失效）
    tampered = [
        (
            ResolvedSlotBinding(
                status="resolved",
                slot_id=b.slot_id, asset_id=b.asset_id, binding_token="v1." + "0" * 32
            )
            if getattr(b, "slot_id", None) == "843:storage:0"
            else b
        )
        for b in bindings
    ]
    service, _queue = build_service(db_session)
    request = create_request().model_copy(
        update={
            "structure_snapshot_id": snapshot_id,
            "asset_bindings": tampered,
        }
    )
    with pytest.raises(SceneSpecFreezeError) as excinfo:
        service.create_render_job(user.id, request, tenant_id=DEFAULT_TENANT_ID)
    assert excinfo.value.code == "asset_binding_stale"


def test_freeze_accepts_complete_bindings_across_multiple_rooms(
    db_session: Session,
    user: db_models.User,
) -> None:
    """多房间提交：并集覆盖校验，不得把其他待渲房间的 slot 判为多余。

    mock 户型只有一间有效房，故在同一快照上克隆 843 为第二间房，以覆盖
    create_render_job 把全局绑定字典传入逐场景冻结的路径。
    """
    from tests.domains.design_assets._ready_asset import seed_ready_asset

    asset = seed_ready_asset(
        db_session, tenant_id=DEFAULT_TENANT_ID, asset_id="asset-storage",
        code="storage", name="储物柜", semantic_category="storage",
    )
    snapshot_id, _ = _two_phase_bindings(
        db_session,
        plan_id="kjl-sz-sunshine-a2",
        resolved_slot_id="843:storage:0",
        resolved_asset_id=asset.id,
    )
    structure = db_session.get(db_models.StructureSnapshot, snapshot_id)
    assert structure is not None
    rooms = list(structure.rooms or [])
    source_room = next(
        room
        for room in rooms
        if str(room.get("roomId") or room.get("id")) == "843"
    )
    clone = deepcopy(source_room)
    clone["roomId"] = "999"
    clone["id"] = "999"
    structure.rooms = rooms + [clone]
    db_session.commit()

    bindings = _bindings_for_snapshot(
        db_session,
        snapshot_id,
        resolved_slot_id="843:storage:0",
        resolved_asset_id=asset.id,
    )
    selected = {"843", "999"}
    filtered = [
        binding
        for binding in bindings
        if any(binding.slot_id.startswith(f"{room_id}:") for room_id in selected)
    ]
    assert any(b.slot_id.startswith("843:") for b in filtered)
    assert any(b.slot_id.startswith("999:") for b in filtered)
    cam_843 = create_request().room_cameras[0]
    service, _queue = build_service(db_session, daily_limit=4)
    request = create_request().model_copy(
        update={
            "structure_snapshot_id": snapshot_id,
            "structure_room_ids": ["843", "999"],
            "room_cameras": [
                cam_843,
                cam_843.model_copy(update={"room_id": "999"}),
            ],
            "asset_bindings": filtered,
        }
    )
    job = service.create_render_job(user.id, request, tenant_id=DEFAULT_TENANT_ID)
    scenes = _orm_scenes(db_session, job.id)
    assert {scene.structure_room_id for scene in scenes} == selected
    assert all(scene.scene_spec_snapshot_id for scene in scenes)


def test_frozen_contract_defaults_to_renderer_v7(
    db_session: Session,
    user: db_models.User,
) -> None:
    """M4-7 验收后：新冻结场景默认 control-renderer-v7（几何控制图 + appearance_ref）。"""
    service, _queue = build_service(db_session)
    job = service.create_render_job(user.id, create_request(), tenant_id=DEFAULT_TENANT_ID)
    scenes = _orm_scenes(db_session, job.id)
    loader = SceneSpecSnapshotService(db_session)
    spec = loader.load_spec(
        tenant_id=DEFAULT_TENANT_ID,
        snapshot_id=scenes[0].scene_spec_snapshot_id,
    )
    assert spec.metadata.input_contract.control_renderer_version == "control-renderer-v7"
    assert "深度控制图" in spec.design.frozen_prompt


def test_frozen_contract_uses_renderer_v5_when_online_gate_disabled(
    db_session: Session,
    user: db_models.User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """关闭发布选择器后，新任务回退冻结 control-renderer-v5。"""
    from app.domains.rendering.control_bundle import CONTROL_RENDERER_VERSION_V5

    monkeypatch.setattr(
        "app.domains.rendering.config_freeze.freeze_control_renderer_version",
        lambda: CONTROL_RENDERER_VERSION_V5,
    )
    service, _queue = build_service(db_session)
    job = service.create_render_job(user.id, create_request(), tenant_id=DEFAULT_TENANT_ID)
    scenes = _orm_scenes(db_session, job.id)
    loader = SceneSpecSnapshotService(db_session)
    spec = loader.load_spec(
        tenant_id=DEFAULT_TENANT_ID,
        snapshot_id=scenes[0].scene_spec_snapshot_id,
    )
    assert spec.metadata.input_contract.control_renderer_version == "control-renderer-v5"


def test_frozen_contract_accepts_renderer_v7_when_gate_enabled(
    db_session: Session,
    user: db_models.User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """显式冻 v7 时 FrozenInputContractV2 接受该 Literal，图序含几何控制图。"""
    from app.domains.rendering.control_bundle import CONTROL_RENDERER_VERSION_V7
    from app.domains.rendering.prompt import planned_model_input_map_ids_from_spec

    monkeypatch.setattr(
        "app.domains.rendering.config_freeze.freeze_control_renderer_version",
        lambda: CONTROL_RENDERER_VERSION_V7,
    )
    service, _queue = build_service(db_session)
    job = service.create_render_job(user.id, create_request(), tenant_id=DEFAULT_TENANT_ID)
    scenes = _orm_scenes(db_session, job.id)
    loader = SceneSpecSnapshotService(db_session)
    spec = loader.load_spec(
        tenant_id=DEFAULT_TENANT_ID,
        snapshot_id=scenes[0].scene_spec_snapshot_id,
    )
    assert spec.metadata.input_contract.control_renderer_version == "control-renderer-v7"
    map_ids = planned_model_input_map_ids_from_spec(spec)
    assert "depth" in map_ids
    assert "normal" in map_ids
    assert "silhouette" in map_ids
    primaries = [
        item
        for item in spec.design.appearance_delivery_plan
        if item.delivery_kind == "primary"
    ]
    assert len(primaries) <= 2
    assert "深度控制图" in spec.design.frozen_prompt
