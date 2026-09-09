"""用脱敏审核夹具验证所有目标设备的真实生成、prepare 和建单，不替换生产求解器。"""

from copy import deepcopy
from dataclasses import replace

import pytest

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.domains.design_assets.category_registry import registry_category
from app.domains.design_assets.models import DesignAssetVersion
from app.domains.floorplans.schemas import RoomLayoutOverrideInput, SaveLayoutOverrideRequest
from app.domains.rendering.binding_preparation import BindingPreparationService
from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.rendering.furniture_layout import (
    align_model_dimensions_to_category,
    layout_structure_hash,
    solve_room_layout,
)
from app.domains.rendering.pipeline import _layout_from_spec
from app.domains.rendering.placement_sources import read_scene_installation_source
from app.domains.rendering.structure_validation import structure_snapshot_source
from app.domains.scene_compiler.binding_context import build_binding_resolver_context
from app.domains.scene_compiler.catalog import load_ready_design_assets
from app.domains.scene_compiler.model_aware_layout import (
    binding_model_dimensions,
    solve_model_aware_room_layout,
)
from app.domains.scene_compiler.placement_runtime import (
    installation_geometry_hash,
    installation_source_document,
    prepare_device_generation,
)
from app.domains.scenes.service import SceneSpecSnapshotService
from tests.domains.design_assets._ready_asset import seed_ready_asset
from tests.domains.scenes.test_scene_spec_freezing import _orm_scenes
from tests.domains.test_render_job_creation import (  # noqa: F401
    build_service,
    prepared_create_request,
)
from tests.domains.test_render_job_creation import (
    db_session as db_session,
)
from tests.domains.test_render_job_creation import (
    user as user,
)
from tests.helpers.ai_models import seed_default_ai_model

DEVICE_MODES = [
    ("floor_lamp", "floor"),
    ("wall_lamp", "wall"),
    ("ceiling_lamp", "ceiling"),
    ("pendant_lamp", "ceiling"),
    ("table_lamp", "tabletop"),
    ("vanity", "floor"),
    ("vanity", "wall"),
    ("vanity", "tabletop"),
    ("cooktop", "floor"),
    ("cooktop", "tabletop"),
    ("kitchen_sink", "floor"),
    ("kitchen_sink", "tabletop"),
    ("washbasin", "floor"),
    ("washbasin", "wall"),
    ("washbasin", "tabletop"),
    ("shower", "floor"),
    ("shower", "wall"),
    ("toilet", "floor"),
    ("washing_machine", "floor"),
]


def _model_facts(mode):
    return {
        "installation_v1": {
            "schema_version": 1,
            "source_ref": "fixture:model-review",
            "revision": "1",
            "confirmed": True,
            "mounting_mode": mode,
        }
    }


def _site_facts(slot, version, category, mode, support=None):
    return {
        "slot_id": slot,
        "design_asset_version_id": version,
        "floor_support_available": mode == "floor",
        "wall_support_available": mode == "wall",
        "ceiling_support_available": mode == "ceiling",
        "ceiling_height_mm": 2800,
        "wall_mount_elevation_mm": 1200 if mode == "wall" else None,
        "ceiling_drop_mm": 200 if category == "pendant_lamp" else None,
        "minimum_bottom_clearance_mm": 2100 if category == "pendant_lamp" else None,
        "support_slot_id": support,
        # 明确标记为测试审核资料，不把生产类别要求当作来源。
        "confirmed_conditions": list(registry_category(category).required_conditions),
    }


def seed_device_installation_case(
    db_session, user, category, mode, default_yaw,
):
    seed_default_ai_model(db_session)
    support_asset = seed_ready_asset(
        db_session,
        tenant_id=DEFAULT_TENANT_ID,
        asset_id="fixture-support",
        code="fixture-support",
        name="储物柜",
        semantic_category="storage",
        width_mm=1600,
        depth_mm=600,
        height_mm=800,
    )
    asset = seed_ready_asset(
        db_session,
        tenant_id=DEFAULT_TENANT_ID,
        asset_id="fixture-device",
        code="fixture-device",
        name=registry_category(category).label,
        semantic_category=category,
        default_orientation_deg=default_yaw,
        width_mm=300,
        depth_mm=200,
        height_mm=300,
    )
    service, _queue = build_service(db_session)
    request = prepared_create_request(db_session, service, user.id)
    structure = db_session.get(db_models.StructureSnapshot, request.structure_snapshot_id)
    source = structure_snapshot_source(structure)
    spatial = SpatialModelBuilder().build(source)
    room = next(r for r in spatial.rooms if r.id == request.structure_room_ids[0])
    context = build_binding_resolver_context(
        db_session,
        tenant_id=DEFAULT_TENANT_ID,
        style_template_id=request.style_template_id,
    )
    geometry = dict(
        walls=spatial.walls,
        openings=spatial.openings,
        structural_elements=spatial.structural_elements,
    )
    base = solve_model_aware_room_layout(
        room,
        layout_structure_hash(source),
        room_label=room.name,
        ready_assets=load_ready_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID),
        context=context,
        **geometry,
    )
    version = db_session.get(DesignAssetVersion, asset.active_version_id)
    version.anchor_json = _model_facts(mode)
    existing = next(
        (item for item in base.layout.items if item.required_category == category), None
    )
    slot = existing.slot_id if existing else f"{room.id}:device:{category}:0"
    support_slot = next(
        item.slot_id for item in base.layout.items if item.asset_id == support_asset.id
    )
    slots = [
        _site_facts(slot, version.id, category, mode, support_slot if mode == "tabletop" else None)
    ]
    if mode == "tabletop":
        support_version = db_session.get(DesignAssetVersion, support_asset.active_version_id)
        support_version.anchor_json = _model_facts("floor")
        slots.append(_site_facts(support_slot, support_version.id, "storage_cabinet", "floor"))
    document = {
        "schema_version": 1,
        "source_ref": "fixture:site-review",
        "revision": "1",
        "confirmed": True,
        "room_id": room.id,
        "layout_geometry_hash": "0" * 64,
        "slots": slots,
    }
    db_session.flush()
    ready = load_ready_design_assets(db_session, tenant_id=DEFAULT_TENANT_ID)
    proposal_room = replace(
        room, installation_source=read_scene_installation_source(document, room_id=room.id)
    )
    devices, bindings, facts = prepare_device_generation(
        proposal_room,
        ready,
        context,
        base_layout=base.layout,
    )
    all_bindings = {**base.bindings_by_slot, **bindings}
    proposal = solve_room_layout(
        proposal_room,
        layout_structure_hash(source),
        room_label=room.name,
        **geometry,
        device_generation_by_slot=devices,
        placement_evidence_by_slot=facts,
        model_dimensions_by_slot={
            key: dims
            for key, binding in all_bindings.items()
            if (dims := binding_model_dimensions(binding)) is not None
        },
    )
    sources = {
        key: installation_source_document(
            next(a for a in ready if a.id == b.design_asset_id), proposal_room
        )
        for key, b in all_bindings.items()
        if b.status == "resolved"
    }
    document["layout_geometry_hash"] = installation_geometry_hash(
        proposal_room, proposal, sources, **geometry
    )
    rooms = deepcopy(structure.rooms)
    next(raw for raw in rooms if str(raw["roomId"]) == room.id)["installation_context"] = document
    structure.rooms = rooms
    db_session.commit()
    return service, request, structure, slot, asset, support_slot


@pytest.mark.parametrize("category,mode", DEVICE_MODES)
@pytest.mark.parametrize("default_yaw", [0, 90])
def test_all_device_modes_generate_prepare_and_freeze(
    db_session, user, category, mode, default_yaw,
):
    service, request, structure, slot, asset, support_slot = seed_device_installation_case(
        db_session, user, category, mode, default_yaw,
    )
    room_id = request.structure_room_ids[0]
    if default_yaw == 0:
        # 已审核且几何未变的布局保存，只递增用户修订，不应使安装证据过期。
        current = service.floorplan_service.get_structure_layout(structure.id, user.id)
        current_room = next(r for r in current.rooms if r.room_id == room_id)
        saved = service.floorplan_service.save_layout_override(
            structure.id,
            user.id,
            SaveLayoutOverrideRequest(
                expected_revision=current.layout_revision,
                expected_ruleset_version=current.ruleset_version,
                expected_structure_hash=current.structure_hash,
                rooms=[RoomLayoutOverrideInput(room_id=room_id, items=current_room.items)],
            ),
        )
        assert saved.layout_revision == current.layout_revision + 1
    snapshot, token = BindingPreparationService(db_session).prepare(
        user_id=user.id,
        tenant_id=DEFAULT_TENANT_ID,
        structure_snapshot_id=structure.id,
        style_template_id=request.style_template_id,
        structure_room_ids=request.structure_room_ids,
    )
    record = next(r for r in snapshot.slot_bindings_json if r["slot_id"] == slot)
    assert record["device_generation"]["category_code"] == category
    assert record["placement_contract"]["mounting_mode"] == mode
    request = request.model_copy(
        update={
            "binding_preparation_token": token,
            "room_cameras": [
                c.model_copy(update={"eye_height_mm": 1800, "target_height_mm": 1800})
                for c in request.room_cameras
            ],
        }
    )
    job = service.create_render_job(user.id, request, tenant_id=DEFAULT_TENANT_ID)
    scene = _orm_scenes(db_session, job.id)[0]
    spec = SceneSpecSnapshotService(db_session).load_spec(
        tenant_id=DEFAULT_TENANT_ID,
        snapshot_id=scene.scene_spec_snapshot_id,
    )
    item = next(i for i in spec.design.furniture_instances if i.asset_id == asset.id)
    assert item.required_category == category
    assert item.mounting_mode == mode
    assert item.base_elevation_mm == record["placement_contract"]["base_elevation_mm"]
    assert item.support_slot_id == (support_slot if mode == "tabletop" else None)
    restored = next(i for i in _layout_from_spec(spec).items if i.slot_id == slot)
    assert restored.mounting_mode == mode
    assert restored.base_elevation_mm == item.base_elevation_mm
    assert restored.support_slot_id == item.support_slot_id
    aligned, correction = align_model_dimensions_to_category(
        registry_category(category).label,
        (300, 200, 300) if default_yaw == 0 else (200, 300, 300),
    )
    assert (restored.width_mm, restored.depth_mm, restored.height_mm) == aligned
    assert restored.default_orientation_deg == default_yaw + correction
    if category == "pendant_lamp":
        assert item.base_elevation_mm == 2300
