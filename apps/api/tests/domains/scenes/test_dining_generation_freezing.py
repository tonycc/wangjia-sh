"""餐区实际生成到冻结读回的脱敏资料夹具；不替代真实模型验收。"""

from copy import deepcopy

import pytest

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.domains.design_assets.models import DesignAssetVersion
from app.domains.floorplans.schemas import RoomLayoutOverrideInput, SaveLayoutOverrideRequest
from app.domains.rendering.binding_preparation import (
    BindingPreparationError,
    BindingPreparationService,
)
from app.domains.rendering.pipeline import _layout_from_spec
from app.domains.scenes.service import SceneSpecSnapshotService
from tests.domains.design_assets._ready_asset import seed_ready_asset
from tests.domains.scenes.test_scene_spec_freezing import _orm_scenes
from tests.domains.test_render_job_creation import build_service, prepared_create_request
from tests.domains.test_render_job_creation import db_session as db_session
from tests.domains.test_render_job_creation import user as user
from tests.helpers.ai_models import seed_default_ai_model


def _seed_dining(db, shape="rectangle", yaw=0):
    dimensions = (1200, 800, 750) if shape == "rectangle" else (1200, 1200, 750)
    common = dict(
        version="dining-metadata-v1", source_ref="fixture:review", revision="1", confirmed=True
    )
    assets = []
    for kind, dims, extra in [
        (
            "dining_table",
            dimensions,
            {
                "geometry": {
                    "version": "dining-geometry-v1",
                    "reviewed": True,
                    "shape": shape,
                    "tabletop_underside_mm": 700.0,
                    "legs": [],
                    "pullback_mm": 350.0,
                    "tuck_mm": 0.0,
                    "min_seats": 2,
                    "max_seats": 6,
                }
            },
        ),
        ("dining_chair", (450, 500, 900), {"seat_height_mm": 450.0}),
    ]:
        asset = seed_ready_asset(
            db,
            tenant_id=DEFAULT_TENANT_ID,
            asset_id=kind,
            code=kind,
            name=kind,
            semantic_category=kind,
            width_mm=dims[0],
            depth_mm=dims[1],
            height_mm=dims[2],
            default_orientation_deg=yaw,
        )
        version = db.get(DesignAssetVersion, asset.active_version_id)
        version.anchor_json = {
            "dining_v1": {
                **common,
                "kind": kind,
                **extra,
                "coordinate_frame": "layout-aligned-mm",
                "alignment_version": "dining-alignment-v1",
                "model_dimensions_mm": list(dims),
                "default_orientation_deg": yaw,
            }
        }
        assets.append(asset)
    db.commit()
    return assets


def _prepare(db, user_id):
    service, _ = build_service(db)
    request = prepared_create_request(db, service, user_id)
    structure = db.get(db_models.StructureSnapshot, request.structure_snapshot_id)
    rooms = deepcopy(structure.rooms)
    selected = next(r for r in rooms if str(r["roomId"]) == request.structure_room_ids[0])
    selected["roomType"] = "餐厅"
    selected["name"] = "餐厅"
    structure.rooms = rooms
    db.commit()
    preparation = BindingPreparationService(db)
    snapshot, token = preparation.prepare(
        user_id=user_id,
        tenant_id=DEFAULT_TENANT_ID,
        structure_snapshot_id=structure.id,
        style_template_id=request.style_template_id,
        structure_room_ids=request.structure_room_ids,
    )
    return (
        service,
        request.model_copy(
            update={
                "binding_preparation_token": token,
                "room_cameras": [
                    c.model_copy(update={"eye_height_mm": 1800, "target_height_mm": 1800})
                    for c in request.room_cameras
                ],
            }
        ),
        snapshot,
    )


@pytest.mark.parametrize("shape,yaw", [("rectangle", 0), ("rectangle", 90), ("round", 0)])
def test_actual_prepare_freeze_and_worker_preserve_dining_members(db_session, user, shape, yaw):
    seed_default_ai_model(db_session)
    table, chair = _seed_dining(db_session, shape, yaw)
    service, request, snapshot = _prepare(db_session, user.id)
    records = [r for r in snapshot.slot_bindings_json if r.get("dining_sources")]
    selected = [r for r in records if r["selected_in_layout"]]
    assert len(selected) >= 3, [
        (r["slot_id"], r.get("dining_generation"), r.get("status"), r.get("selected_in_layout"))
        for r in snapshot.slot_bindings_json
    ]
    assert len(records) == 7  # 单桌与全部 6 个稳定座位输入，不只记录展示成员。
    job = service.create_render_job(user.id, request, tenant_id=DEFAULT_TENANT_ID)
    scene = _orm_scenes(db_session, job.id)[0]
    spec = SceneSpecSnapshotService(db_session).load_spec(
        tenant_id=DEFAULT_TENANT_ID,
        snapshot_id=scene.scene_spec_snapshot_id,
    )
    restored = _layout_from_spec(spec)
    members = {item.slot_id: item for item in restored.items if item.group_id}
    assert members.keys() == {r["slot_id"] for r in selected}
    for record in selected:
        item = members[record["slot_id"]]
        assert item.asset_id == record["design_asset_id"]
        assert item.group_id == record["group_id"]
        assert item.parent_slot_id == record["parent_slot_id"]
        assert item.seat_index == record["seat_index"]
        assert item.dining_rule_version == "dining-group-v1"
        frozen = record["dining_member"]
        assert (item.x_mm, item.y_mm, item.orientation_deg) == pytest.approx(
            (frozen["x_mm"], frozen["y_mm"], frozen["orientation_deg"]),
            abs=0.1,
        )
    assert sum(item.asset_id == table.id for item in members.values()) == 1
    assert sum(item.asset_id == chair.id for item in members.values()) == len(selected) - 1


def test_changed_dining_metadata_rejects_prepared_token(db_session, user):
    _seed_dining(db_session)
    _, request, _ = _prepare(db_session, user.id)
    version = db_session.get(DesignAssetVersion, "version-dining_table")
    metadata = deepcopy(version.anchor_json)
    metadata["dining_v1"]["revision"] = "2"
    version.anchor_json = metadata
    db_session.commit()
    with pytest.raises(BindingPreparationError, match="餐组"):
        BindingPreparationService(db_session).load_for_submit(
            token=request.binding_preparation_token,
            user_id=user.id,
            tenant_id=DEFAULT_TENANT_ID,
            structure_snapshot_id=request.structure_snapshot_id,
            style_template_id=request.style_template_id,
            structure_room_ids=request.structure_room_ids,
        )


def test_real_override_replay_preserves_group_and_invalidates_old_prepare(db_session, user):
    _seed_dining(db_session)
    service, request, _ = _prepare(db_session, user.id)
    floorplans = service.floorplan_service
    current = floorplans.get_structure_layout(request.structure_snapshot_id, user.id)
    room = next(r for r in current.rooms if r.room_id == request.structure_room_ids[0])
    table = next(i for i in room.items if i.group_id and i.parent_slot_id is None)
    # 对中心原位旋转一整圈，触发真实覆盖事务但不依赖夹具房间的额外空闲区域。
    changed = table.model_copy(update={"orientation_deg": table.orientation_deg + 360})
    updated = floorplans.save_layout_override(
        request.structure_snapshot_id,
        user.id,
        SaveLayoutOverrideRequest(
            expected_revision=current.layout_revision,
            expected_ruleset_version=current.ruleset_version,
            expected_structure_hash=current.structure_hash,
            rooms=[RoomLayoutOverrideInput(room_id=room.room_id, items=[changed])],
        ),
    )
    new_room = next(r for r in updated.rooms if r.room_id == room.room_id)
    before = {i.slot_id: i for i in room.items if i.group_id}
    after = {i.slot_id: i for i in new_room.items if i.group_id}
    assert before.keys() == after.keys()
    assert updated.layout_revision == current.layout_revision + 1
    for slot, item in before.items():
        assert (after[slot].x_mm, after[slot].y_mm) == pytest.approx(
            (item.x_mm, item.y_mm), abs=0.15
        )
        assert after[slot].parent_slot_id == item.parent_slot_id
    with pytest.raises(BindingPreparationError, match="布局已变化"):
        BindingPreparationService(db_session).load_for_submit(
            token=request.binding_preparation_token,
            user_id=user.id,
            tenant_id=DEFAULT_TENANT_ID,
            structure_snapshot_id=request.structure_snapshot_id,
            style_template_id=request.style_template_id,
            structure_room_ids=request.structure_room_ids,
        )
