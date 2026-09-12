"""SceneSpec 冻结装配与 create_render_job 绑定集成。"""

from __future__ import annotations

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
from tests.domains.test_render_job_creation import (
    build_service,
    create_request,
    prepared_create_request,
)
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
        user.id,
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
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
        assert spec.metadata.schema_version == 4
        assert spec.metadata.input_contract.prompt_template_hash
        assert spec.design.frozen_prompt
        assert target.id == scene.structure_room_id
        orm_job = db_session.get(db_models.RenderJob, job.id)
        assert orm_job is not None
        assert spec.metadata.structure_snapshot_id == orm_job.structure_snapshot_id


def test_create_job_freezes_model_aware_dimensions_from_prepare(
    db_session: Session,
    user: db_models.User,
) -> None:
    """冻结必须恢复 prepare 钉定资产的朝向后比例，而不是再跑通用目录尺寸。"""
    from tests.domains.design_assets._ready_asset import seed_ready_asset

    seed_ready_asset(
        db_session,
        tenant_id=DEFAULT_TENANT_ID,
        asset_id="storage-rotated",
        code="storage-rotated",
        name="储物柜",
        semantic_category="storage",
        width_mm=2000.0,
        depth_mm=1000.0,
        height_mm=800.0,
        default_orientation_deg=90.0,
    )
    service, _queue = build_service(db_session)
    job = service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
    )
    scene = _orm_scenes(db_session, job.id)[0]
    assert scene.scene_spec_snapshot_id is not None
    spec = SceneSpecSnapshotService(db_session).load_spec(
        tenant_id=DEFAULT_TENANT_ID,
        snapshot_id=scene.scene_spec_snapshot_id,
    )
    furniture = next(
        item
        for item in spec.design.furniture_instances
        if item.asset_id == "storage-rotated"
    )

    assert furniture.width_mm / furniture.depth_mm == pytest.approx(
        2.0,
        abs=0.002,
    )
    assert furniture.default_orientation_deg == 180.0


def test_create_job_replays_prepare_installation_evidence(
    db_session: Session, user: db_models.User, monkeypatch,
) -> None:
    from app.domains.rendering import binding_preparation as bp
    from app.domains.rendering.placement_rules import PlacementEvidence
    from tests.domains.design_assets._ready_asset import seed_ready_asset

    seed_ready_asset(
        db_session, tenant_id=DEFAULT_TENANT_ID, asset_id="storage-with-evidence",
        code="storage-with-evidence", name="储物柜", semantic_category="storage",
        width_mm=1600, depth_mm=600, height_mm=800,
    )
    real_solve = bp.solve_model_aware_room_layout
    evidence = PlacementEvidence(
        mounting_mode="floor",
        confirmed_conditions=frozenset({"wall_clearance", "passage_clearance"}),
    )

    def with_evidence(room, *args, **kwargs):
        return real_solve(
            room, *args, **kwargs,
            placement_evidence_by_slot={f"{room.id}:storage:0": evidence},
        )

    # 只替换证据输入；真实 prepare、建单重放、SceneSpec 持久化和读取全部执行。
    monkeypatch.setattr(bp, "solve_model_aware_room_layout", with_evidence)
    service, _queue = build_service(db_session)
    request = prepared_create_request(db_session, service, user.id)
    job = service.create_render_job(user.id, request, tenant_id=DEFAULT_TENANT_ID)
    scene = _orm_scenes(db_session, job.id)[0]
    spec = SceneSpecSnapshotService(db_session).load_spec(
        tenant_id=DEFAULT_TENANT_ID, snapshot_id=scene.scene_spec_snapshot_id,
    )
    item = next(i for i in spec.design.furniture_instances if i.asset_id == "storage-with-evidence")
    assert item.mounting_mode == "floor"
    assert item.base_elevation_mm == 0
    assert item.placement_profile == "wall_cabinet"
    assert item.placement_rule_version


@pytest.mark.parametrize("change", [
    None, "model_revision", "scene_revision", "freeze_geometry",
    "freeze_site_revision", "freeze_model_revision", "camera_occluded",
])
@pytest.mark.parametrize("generated_device", [False, True])
def test_create_job_consumes_version_and_site_sources_without_injecting_evidence(
    db_session: Session, user: db_models.User, monkeypatch, change, generated_device,
) -> None:
    from copy import deepcopy

    from app.domains.design_assets.models import DesignAssetVersion
    from app.domains.rendering.binding_preparation import (
        BindingPreparationError,
        BindingPreparationService,
    )
    from app.domains.rendering.control_maps import SpatialModelBuilder
    from app.domains.rendering.furniture_layout import layout_structure_hash
    from app.domains.rendering.structure_validation import structure_snapshot_source
    from app.domains.scene_compiler.binding_context import build_binding_resolver_context
    from app.domains.scene_compiler.catalog import load_ready_design_assets
    from app.domains.scene_compiler.model_aware_layout import solve_model_aware_room_layout
    from app.domains.scene_compiler.placement_runtime import installation_geometry_hash
    from tests.domains.design_assets._ready_asset import seed_ready_asset

    asset = seed_ready_asset(
        db_session, tenant_id=DEFAULT_TENANT_ID, asset_id="source-storage",
        code="source-storage", name="落地灯" if generated_device else "储物柜",
        semantic_category="floor_lamp" if generated_device else "storage",
        width_mm=300 if generated_device else 1600, depth_mm=200 if generated_device else 600,
        height_mm=1500 if generated_device else 800,
    )
    service, _queue = build_service(db_session)
    request = prepared_create_request(db_session, service, user.id)
    structure = db_session.get(db_models.StructureSnapshot, request.structure_snapshot_id)
    source = structure_snapshot_source(structure)
    spatial = SpatialModelBuilder().build(source)
    room_id = request.structure_room_ids[0]
    room = next(room for room in spatial.rooms if room.id == room_id)
    result = solve_model_aware_room_layout(
        room, layout_structure_hash(source), room_label=room.name or room.room_type,
        ready_assets=load_ready_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID),
        context=build_binding_resolver_context(
            db_session, tenant_id=DEFAULT_TENANT_ID, style_template_id=request.style_template_id,
        ),
        walls=spatial.walls, openings=spatial.openings,
        structural_elements=spatial.structural_elements,
    )
    slot = (f"{room_id}:device:floor_lamp:0" if generated_device else
            next(item.slot_id for item in result.layout.items if item.asset_id == asset.id))
    digest = installation_geometry_hash(
        room, result.layout, result.installation_sources_by_slot,
        walls=spatial.walls, openings=spatial.openings,
        structural_elements=spatial.structural_elements,
    )
    version = db_session.get(DesignAssetVersion, asset.active_version_id)
    version.anchor_json = {"installation_v1": {
        "schema_version": 1, "source_ref": "fixture:model-review", "revision": "1",
        "confirmed": True, "mounting_mode": "floor",
    }}
    rooms = deepcopy(structure.rooms)
    raw_room = next(raw for raw in rooms if str(raw["roomId"]) == room_id)
    raw_room["installation_context"] = {
        "schema_version": 1, "source_ref": "fixture:site-review", "revision": "1",
        "confirmed": True, "room_id": room_id, "layout_geometry_hash": digest,
        "slots": [{
            "slot_id": slot, "design_asset_version_id": version.id,
            "floor_support_available": True,
            "confirmed_conditions": ["wall_clearance", "passage_clearance"],
            "ceiling_height_mm": 2800,
        }],
    }
    if generated_device:
        # 脱敏审核夹具：先用实际生成输入求候选，再记录其审核摘要。
        # prepare/create_job 不注入证据，也不替换求解器或来源读取。
        from dataclasses import replace

        from app.domains.rendering.furniture_layout import solve_room_layout
        from app.domains.rendering.placement_sources import read_scene_installation_source
        from app.domains.scene_compiler.model_aware_layout import binding_model_dimensions
        from app.domains.scene_compiler.placement_runtime import (
            installation_source_document,
            prepare_device_generation,
        )

        db_session.flush()
        ready = load_ready_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID)
        proposal_room = replace(room, installation_source=read_scene_installation_source(
            raw_room["installation_context"], room_id=room_id,
        ))
        devices, _bindings, facts = prepare_device_generation(
            proposal_room, ready, build_binding_resolver_context(
                db_session, tenant_id=DEFAULT_TENANT_ID,
                style_template_id=request.style_template_id,
            ),
        )
        proposal = solve_room_layout(
            proposal_room, layout_structure_hash(source), room_label=room.name or room.room_type,
            walls=spatial.walls, openings=spatial.openings,
            structural_elements=spatial.structural_elements,
            device_generation_by_slot=devices, placement_evidence_by_slot=facts,
            model_dimensions_by_slot={
                key: dimensions for key, binding in result.bindings_by_slot.items()
                if (dimensions := binding_model_dimensions(binding)) is not None
            },
        )
        device_asset = next(value for value in ready if value.id == asset.id)
        digest = installation_geometry_hash(
            proposal_room, proposal,
            {**result.installation_sources_by_slot,
             slot: installation_source_document(device_asset, proposal_room)},
            walls=spatial.walls, openings=spatial.openings,
            structural_elements=spatial.structural_elements,
        )
        raw_room["installation_context"]["layout_geometry_hash"] = digest
    structure.rooms = rooms
    db_session.commit()
    snapshot, token = BindingPreparationService(db_session).prepare(
        user_id=user.id, tenant_id=DEFAULT_TENANT_ID,
        structure_snapshot_id=structure.id, style_template_id=request.style_template_id,
        structure_room_ids=request.structure_room_ids,
    )
    record = next(record for record in snapshot.slot_bindings_json if record["slot_id"] == slot)
    assert record["installation_sources"]["version_id"] == version.id
    assert record["placement_geometry_hash"] == digest
    assert record["placement_evidence"]["installation_confirmed"] is True
    if generated_device:
        assert record["device_generation"] == {
            "category_code": "floor_lamp", "width_mm": 300, "depth_mm": 200, "height_mm": 1500,
            "source_slot_id": None,
        }
    db_session.commit()
    if change in {"model_revision", "scene_revision"}:
        if change == "model_revision":
            anchor = deepcopy(version.anchor_json)
            anchor["installation_v1"]["revision"] = "2"
            version.anchor_json = anchor
        else:
            changed_rooms = deepcopy(structure.rooms)
            changed_room = next(raw for raw in changed_rooms if str(raw["roomId"]) == room_id)
            changed_room["installation_context"]["revision"] = "2"
            structure.rooms = changed_rooms
        db_session.commit()
        with pytest.raises(BindingPreparationError) as error:
            BindingPreparationService(db_session).load_for_submit(
                token=token, user_id=user.id, tenant_id=DEFAULT_TENANT_ID,
                structure_snapshot_id=structure.id, style_template_id=request.style_template_id,
                structure_room_ids=request.structure_room_ids,
            )
        assert error.value.code == "binding_preparation_stale"
        return
    if change in {"freeze_site_revision", "freeze_model_revision"}:
        from sqlalchemy import update

        from app.domains.rendering import service as service_module

        original_freeze = service_module.freeze_job_scenes

        def changed_after_submit_check(*args, **kwargs):
            if change == "freeze_site_revision":
                changed_rooms = deepcopy(structure.rooms)
                changed_room = next(raw for raw in changed_rooms if str(raw["roomId"]) == room_id)
                changed_room["installation_context"]["revision"] = "2"
                statement = update(db_models.StructureSnapshot).where(
                    db_models.StructureSnapshot.id == structure.id,
                ).values(rooms=changed_rooms)
            else:
                anchor = deepcopy(version.anchor_json)
                anchor["installation_v1"]["revision"] = "2"
                statement = update(DesignAssetVersion).where(
                    DesignAssetVersion.id == version.id,
                ).values(anchor_json=anchor)
            # 模拟数据库已更新、当前身份缓存未同步；冻结必须主动重读来源。
            db_session.execute(statement.execution_options(synchronize_session=False))
            return original_freeze(*args, **kwargs)

        monkeypatch.setattr(service_module, "freeze_job_scenes", changed_after_submit_check)
        with pytest.raises(SceneSpecFreezeError) as error:
            service.create_render_job(
                user.id, request.model_copy(update={"binding_preparation_token": token}),
                tenant_id=DEFAULT_TENANT_ID,
            )
        assert error.value.code == "asset_binding_stale"
        return
    if change == "freeze_geometry":
        from dataclasses import replace

        from app.domains.scenes import freezing

        original_solve = freezing.solve_room_layout

        def moved(*args, **kwargs):
            layout = original_solve(*args, **kwargs)
            return replace(
                layout, items=[replace(item, x_mm=item.x_mm + 1) for item in layout.items],
            )

        monkeypatch.setattr(freezing, "solve_room_layout", moved)
        with pytest.raises(SceneSpecFreezeError, match="安装审核几何") as error:
            service.create_render_job(
                user.id, request.model_copy(update={"binding_preparation_token": token}),
                tenant_id=DEFAULT_TENANT_ID,
            )
        assert error.value.code == "asset_binding_stale"
        return
    if generated_device:
        if change == "camera_occluded":
            with pytest.raises(SceneSpecFreezeError, match="机位视线"):
                service.create_render_job(
                    user.id, request.model_copy(update={"binding_preparation_token": token}),
                    tenant_id=DEFAULT_TENANT_ID,
                )
            return
        request = request.model_copy(update={"room_cameras": [
            camera.model_copy(update={"eye_height_mm": 1800, "target_height_mm": 1800})
            for camera in request.room_cameras
        ]})
    job = service.create_render_job(
        user.id, request.model_copy(update={"binding_preparation_token": token}),
        tenant_id=DEFAULT_TENANT_ID,
    )
    scene = _orm_scenes(db_session, job.id)[0]
    spec = SceneSpecSnapshotService(db_session).load_spec(
        tenant_id=DEFAULT_TENANT_ID, snapshot_id=scene.scene_spec_snapshot_id,
    )
    item = next(item for item in spec.design.furniture_instances if item.asset_id == asset.id)
    assert item.mounting_mode == "floor"
    assert item.base_elevation_mm == 0
    assert item.placement_profile == ("floor_fixture" if generated_device else "wall_cabinet")
    if generated_device:
        assert item.required_category == "floor_lamp"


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
        prepared_create_request(
            db_session, service, user.id, style_template_id="style-modern-minimal"
        ),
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
            license_name="internal-license",
        )
    )
    db_session.commit()

    service, _queue = build_service(db_session)
    job = service.create_render_job(
        user.id,
        prepared_create_request(
            db_session, service, user.id, style_template_id="style-modern-minimal"
        ),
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
            prepared_create_request(
                db_session, service, user.id, style_template_id="style-modern-minimal"
            ),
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
        user.id, prepared_create_request(db_session, service, user.id), tenant_id=DEFAULT_TENANT_ID,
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

    from app.domains.rendering.binding_preparation import BindingPreparationService

    _, cam_token = BindingPreparationService(db_session).prepare(
        user_id=user.id,
        tenant_id=DEFAULT_TENANT_ID,
        structure_snapshot_id=orm_job.structure_snapshot_id,
        style_template_id="style-modern-minimal",
        structure_room_ids=["843"],
    )
    db_session.commit()
    job = service.create_render_job(
        user.id,
        CreateRenderJobRequest(
            plan_id="kjl-sz-sunshine-a2",
            style_template_id="style-modern-minimal",
            structure_room_ids=["843"],
            structure_snapshot_id=orm_job.structure_snapshot_id,
            binding_preparation_token=cam_token,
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
        prepared_create_request(db_session, service, user.id),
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
    eye: tuple[float, float],
    target: tuple[float, float],
    *,
    structure_snapshot_id: str,
    binding_preparation_token: str,
) -> CreateRenderJobRequest:
    return CreateRenderJobRequest(
        plan_id="kjl-sz-sunshine-a2",
        style_template_id="style-modern-minimal",
        structure_room_ids=["843"],
        structure_snapshot_id=structure_snapshot_id,
        binding_preparation_token=binding_preparation_token,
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
        user.id, prepared_create_request(db_session, service, user.id), tenant_id=DEFAULT_TENANT_ID,
    )
    eye, target = _room_center_camera(db_session, probe.id)
    outside_eye = (eye[0] - 1.0e5, eye[1] - 1.0e5)  # 有限但远在房间多边形外

    # 相机校验在 freeze（token 校验后）触发，需一枚未消费的新 token + 同一快照。
    from app.domains.rendering.binding_preparation import BindingPreparationService

    _, cam_token = BindingPreparationService(db_session).prepare(
        user_id=user.id,
        tenant_id=DEFAULT_TENANT_ID,
        structure_snapshot_id=(
                    db_session.get(db_models.RenderJob, probe.id).structure_snapshot_id
                ),
        style_template_id="style-modern-minimal",
        structure_room_ids=["843"],
    )
    db_session.commit()
    with pytest.raises(SceneSpecFreezeError) as exc:
        service.create_render_job(
            user.id,
            _camera_request(
                outside_eye,
                target,
                structure_snapshot_id=(
                    db_session.get(db_models.RenderJob, probe.id).structure_snapshot_id
                ),
                binding_preparation_token=cam_token,
            ),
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
        user.id, prepared_create_request(db_session, service, user.id), tenant_id=DEFAULT_TENANT_ID,
    )
    eye, target = _room_center_camera(db_session, probe.id)
    near_target = (eye[0] + 100.0, eye[1] + 100.0)  # 同房间、间距约 141mm < 300mm

    from app.domains.rendering.binding_preparation import BindingPreparationService

    _, cam_token = BindingPreparationService(db_session).prepare(
        user_id=user.id,
        tenant_id=DEFAULT_TENANT_ID,
        structure_snapshot_id=(
                    db_session.get(db_models.RenderJob, probe.id).structure_snapshot_id
                ),
        style_template_id="style-modern-minimal",
        structure_room_ids=["843"],
    )
    db_session.commit()
    with pytest.raises(SceneSpecFreezeError) as exc:
        service.create_render_job(
            user.id,
            _camera_request(
                eye,
                near_target,
                structure_snapshot_id=(
                    db_session.get(db_models.RenderJob, probe.id).structure_snapshot_id
                ),
                binding_preparation_token=cam_token,
            ),
            tenant_id=DEFAULT_TENANT_ID,
        )
    assert exc.value.code == "input_camera_invalid"
    assert exc.value.is_client_error


def test_create_job_maps_camera_obstacle_error_and_rolls_back(
    db_session: Session,
    user: db_models.User,
) -> None:
    """房内眼位贴墙时，由真实避障校验拒绝并保留具体原因，不能误报服务端故障。"""
    from app.domains.outbox.models import OutboxEvent
    from app.domains.rendering.perspective import CameraPlacementError

    service, queue = build_service(db_session)
    request = prepared_create_request(db_session, service, user.id)
    # mock 房间左界 x=-18357.5；眼位在房内，距实体墙不足 180mm。
    camera = request.room_cameras[0].model_copy(update={"eye_x_mm": -18300})
    request = request.model_copy(update={"room_cameras": [camera]})

    with pytest.raises(SceneSpecFreezeError) as exc:
        service.create_render_job(user.id, request, tenant_id=DEFAULT_TENANT_ID)

    assert exc.value.code == "input_camera_invalid"
    assert exc.value.is_client_error
    assert exc.value.room_id == "843"
    assert "相机眼位与家具或结构件重叠" in exc.value.message
    assert isinstance(exc.value.__cause__, CameraPlacementError)
    db_session.commit()  # 调用方继续提交也不能留下失败建单的任何副作用。
    for model in (
        db_models.RenderJob,
        db_models.RenderScene,
        db_models.SceneSpecSnapshot,
        db_models.DailyQuotaLedger,
        OutboxEvent,
    ):
        assert db_session.scalar(select(func.count()).select_from(model)) == 0
    assert queue.enqueued_job_ids == []


def test_create_job_keeps_unexpected_viewport_error_as_server_error(
    db_session: Session,
    user: db_models.User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """只有明确的机位异常归因于用户，普通计算异常仍按服务端故障报告。"""
    service, _queue = build_service(db_session)
    request = prepared_create_request(db_session, service, user.id)

    def fail_viewport(**_kwargs):
        raise ValueError("unexpected viewport computation failure")

    monkeypatch.setattr(
        "app.domains.scenes.freezing.build_camera_viewport_contract", fail_viewport,
    )
    with pytest.raises(SceneSpecFreezeError) as exc:
        service.create_render_job(user.id, request, tenant_id=DEFAULT_TENANT_ID)

    assert exc.value.code == "scene_spec_build_failed"
    assert not exc.value.is_client_error
    assert type(exc.value.__cause__) is ValueError


def test_create_job_rejects_non_finite_camera(
    db_session: Session,
    user: db_models.User,
) -> None:
    """非有限坐标(NaN/inf 经 JSON 进入)→ 建单客户端错误。"""
    service, _queue = build_service(db_session)
    probe = service.create_render_job(
        user.id, prepared_create_request(db_session, service, user.id), tenant_id=DEFAULT_TENANT_ID,
    )
    eye, target = _room_center_camera(db_session, probe.id)

    from app.domains.rendering.binding_preparation import BindingPreparationService

    _, cam_token = BindingPreparationService(db_session).prepare(
        user_id=user.id,
        tenant_id=DEFAULT_TENANT_ID,
        structure_snapshot_id=(
                    db_session.get(db_models.RenderJob, probe.id).structure_snapshot_id
                ),
        style_template_id="style-modern-minimal",
        structure_room_ids=["843"],
    )
    db_session.commit()
    with pytest.raises(SceneSpecFreezeError) as exc:
        service.create_render_job(
            user.id,
            _camera_request(
                (float("nan"), eye[1]),
                target,
                structure_snapshot_id=(
                    db_session.get(db_models.RenderJob, probe.id).structure_snapshot_id
                ),
                binding_preparation_token=cam_token,
            ),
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
        user.id, prepared_create_request(db_session, service, user.id), tenant_id=DEFAULT_TENANT_ID,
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
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
        idempotency_key="idem-1",
    )
    # 相同幂等键前置命中，直接返回已有 job（不再校验 token）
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
        user.id, prepared_create_request(db_session, service, user.id), tenant_id=DEFAULT_TENANT_ID,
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

    # freeze_job_scenes 现必填 preparation_snapshot；本测试关注房间 mismatch，
    # 用 prepare 快照（与 job 同 structure snapshot）满足签名。
    from app.domains.rendering.binding_preparation import BindingPreparationService

    preparation_snapshot, _ = BindingPreparationService(db_session).prepare(
        user_id=user.id,
        tenant_id=DEFAULT_TENANT_ID,
        structure_snapshot_id=orm_job.structure_snapshot_id,
        style_template_id=orm_job.style_template_id,
        structure_room_ids=["843"],
    )
    db_session.flush()
    with pytest.raises(SceneSpecFreezeError) as exc:
        freeze_job_scenes(
            db_session,
            job=orm_job,
            structure_snapshot=orm_job.structure_snapshot,
            style_template=orm_job.style_template,
            scenes=[bad_scene],
            preparation_snapshot=preparation_snapshot,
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
        user.id, prepared_create_request(db_session, service, user.id), tenant_id=DEFAULT_TENANT_ID,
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
    from app.domains.rendering.furniture_layout import LAYOUT_SOLVER_VERSION

    db_session.add(
        db_models.FurnitureLayoutOverride(
            id="ov-obsolete-slots",
            tenant_id=DEFAULT_TENANT_ID,
            user_id=user.id,
            structure_snapshot_id=orm_job.structure_snapshot_id,
            structure_hash=structure_hash,
            solver_version=LAYOUT_SOLVER_VERSION,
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
        prepared_create_request(db_session, service, user.id),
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
            user.id,
            prepared_create_request(db_session, service, user.id),
            tenant_id=DEFAULT_TENANT_ID,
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



def test_frozen_contract_defaults_to_renderer_v7(
    db_session: Session,
    user: db_models.User,
) -> None:
    """M4-7 验收后：新冻结场景默认 control-renderer-v7（几何控制图 + appearance_ref）。"""
    service, _queue = build_service(db_session)
    job = service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
    )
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
    job = service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
    )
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
    job = service.create_render_job(
        user.id,
        prepared_create_request(db_session, service, user.id),
        tenant_id=DEFAULT_TENANT_ID,
    )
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
