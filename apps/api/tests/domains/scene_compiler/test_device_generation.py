from dataclasses import replace

import pytest

from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.device_generation import snapshot_device_generation
from app.domains.rendering.furniture_layout import solve_room_layout
from app.domains.scene_compiler.binding_context import BindingResolverContextV2
from app.domains.scene_compiler.dining_runtime import prepare_dining_generation
from app.domains.scene_compiler.model_aware_layout import solve_model_aware_room_layout
from app.domains.scene_compiler.placement_runtime import (
    installation_geometry_hash,
    installation_source_document,
    prepare_device_generation,
)
from tests.domains.scene_compiler.test_placement_runtime import _approved, _fixture


def _inputs():
    room, _, asset, _, document = _fixture("floor_lamp")
    asset = replace(asset, width_mm=300, depth_mm=200, height_mm=1500)
    document["slots"][0]["slot_id"] = "r1:device:floor_lamp:0"
    document["slots"][0]["ceiling_height_mm"] = 2800
    context = BindingResolverContextV2("t", None, None, None, None, {}, (), "context")
    return room, asset, document, context


@pytest.mark.parametrize("yaw, custom_category", [(0, False), (90, False), (0, True)])
def test_actual_device_generation_is_version_pinned_exact_size_and_replayable(yaw, custom_category):
    room, asset, document, context = _inputs()
    asset = replace(asset, default_orientation_deg=yaw)
    if custom_category:
        asset = replace(asset, semantic_category="tenant_reading_light")
        context = replace(context, category_map={"floor_lamp": ("tenant_reading_light",)})
    room = _approved(room, document)
    devices, bindings, facts = prepare_device_generation(room, [asset], context)
    proposal = solve_room_layout(
        room,
        "structure",
        device_generation_by_slot=devices,
        placement_evidence_by_slot=facts,
        dining_generation_by_slot=prepare_dining_generation(room, [asset], context)[0],
    )
    slot = "r1:device:floor_lamp:0"
    document["layout_geometry_hash"] = installation_geometry_hash(
        room,
        proposal,
        {slot: installation_source_document(asset, room)},
    )
    result = solve_model_aware_room_layout(
        _approved(room, document),
        "structure",
        room_label=room.name,
        ready_assets=[asset],
        context=context,
    )
    lamp = next(item for item in result.layout.items if item.slot_id == slot)
    assert (lamp.width_mm, lamp.depth_mm, lamp.height_mm) == (
        (300, 200, 1500) if yaw == 0 else (200, 300, 1500)
    )
    assert lamp.asset_id == asset.id
    assert lamp.mounting_mode == "floor" and lamp.base_elevation_mm == 0
    assert result.bindings_by_slot[slot] == bindings[slot]
    records = [
        {"room_id": room.id, "slot_id": slot, "device_generation": devices[slot].model_dump()}
    ]
    replay = solve_room_layout(
        room,
        "structure",
        device_generation_by_slot=snapshot_device_generation(records, room_id=room.id),
        placement_evidence_by_slot=result.placement_evidence_by_slot,
        dining_generation_by_slot=result.dining_generation_by_slot,
    )
    # 纯求解器不附资产身份；冻结在后续绑定恢复时附加，几何必须完全一致。
    expected = replace(
        result.layout, items=[replace(item, asset_id=None) for item in result.layout.items]
    )
    assert replay.to_dict() == expected.to_dict()


@pytest.mark.parametrize(
    "mutation, code",
    [
        ("missing_model", "installation_version_mismatch"),
        ("wrong_category", "device_binding_unresolved"),
        ("unconfirmed_model", "installation_evidence_unknown"),
        ("no_floor", "floor_support_missing"),
        ("no_clearance", "placement_condition_unknown"),
        ("wrong_version", "installation_version_mismatch"),
        ("unconfirmed_site", "installation_scene_unknown"),
        ("unsupported", "device_generation_unsupported"),
        ("stale_geometry", "installation_geometry_stale"),
        ("no_ceiling", "ceiling_height_unknown"),
        ("too_tall", "ceiling_clearance_exceeded"),
    ],
)
def test_actual_device_entry_fails_closed(mutation, code):
    room, asset, document, context = _inputs()
    assets = [asset]
    if mutation == "missing_model":
        assets = []
    elif mutation == "wrong_category":
        assets = [replace(asset, semantic_category="lighting")]
    elif mutation == "unconfirmed_model":
        assets = [
            replace(
                asset, installation_source=replace(asset.installation_source, status="unconfirmed")
            )
        ]
    elif mutation == "no_floor":
        document["slots"][0]["floor_support_available"] = None
    elif mutation == "no_clearance":
        document["slots"][0]["confirmed_conditions"] = []
    elif mutation == "wrong_version":
        document["slots"][0]["design_asset_version_id"] = "another-version"
    elif mutation == "unconfirmed_site":
        document["confirmed"] = False
    elif mutation == "unsupported":
        document["slots"][0]["slot_id"] = "r1:device:floor_lamp:1"
    elif mutation == "no_ceiling":
        document["slots"][0]["ceiling_height_mm"] = None
    elif mutation == "too_tall":
        assets = [replace(asset, height_mm=3000)]
    with pytest.raises(LayoutSolverError, match=code):
        solve_model_aware_room_layout(
            _approved(room, document),
            "structure",
            room_label=room.name,
            ready_assets=assets,
            context=context,
        )


def test_ready_floor_lamp_without_site_record_does_not_expand_default_catalog():
    room, asset, _, context = _inputs()
    result = solve_model_aware_room_layout(
        room,
        "structure",
        room_label=room.name,
        ready_assets=[asset],
        context=context,
    )
    assert result.device_generation_by_slot == {}
    assert all(item.required_category != "floor_lamp" for item in result.layout.items)


def test_oversized_device_is_rejected_instead_of_scaled_to_generic_furniture():
    room, asset, document, context = _inputs()
    asset = replace(asset, width_mm=10000, depth_mm=10000)
    with pytest.raises(LayoutSolverError, match="installation_slot_mismatch"):
        solve_model_aware_room_layout(
            _approved(room, document),
            "structure",
            room_label=room.name,
            ready_assets=[asset],
            context=context,
        )


def test_existing_kitchen_device_keeps_its_slot_and_is_not_duplicated():
    from app.domains.rendering.control_maps import Point2D
    from tests.domains.scene_compiler.test_placement_runtime import _asset

    room, _, _, context = _inputs()
    room = replace(
        room,
        name="厨房",
        room_type="kitchen",
        area=30,
        polygon=[Point2D(0, 0), Point2D(6000, 0), Point2D(6000, 5000), Point2D(0, 5000)],
    )
    asset = replace(_asset("cooktop"), width_mm=600, depth_mm=600, height_mm=800)
    base = solve_room_layout(room, "structure")
    slot = next(item.slot_id for item in base.items if item.required_category == "cooktop")
    document = {
        "schema_version": 1,
        "source_ref": "fixture:site",
        "revision": "1",
        "confirmed": True,
        "room_id": room.id,
        "layout_geometry_hash": "0" * 64,
        "slots": [
            {
                "slot_id": slot,
                "design_asset_version_id": asset.installation_source.origin_id,
                "floor_support_available": True,
                "confirmed_conditions": ["passage_clearance"],
                "ceiling_height_mm": 2800,
            }
        ],
    }
    approved = _approved(room, document)
    devices, _, facts = prepare_device_generation(approved, [asset], context, base_layout=base)
    proposal = solve_room_layout(
        approved, "structure", device_generation_by_slot=devices, placement_evidence_by_slot=facts
    )
    assert len([item for item in proposal.items if item.required_category == "cooktop"]) == 1
    document["layout_geometry_hash"] = installation_geometry_hash(
        room,
        proposal,
        {slot: installation_source_document(asset, approved)},
    )
    result = solve_model_aware_room_layout(
        _approved(room, document),
        "structure",
        room_label=room.name,
        ready_assets=[asset],
        context=context,
    )
    assert result.device_generation_by_slot[slot].source_slot_id == slot
    assert next(item for item in result.layout.items if item.asset_id == asset.id).slot_id == slot
    document["slots"][0]["slot_id"] = "r1:device:cooktop:0"
    with pytest.raises(LayoutSolverError, match="device_duplicate_request"):
        solve_model_aware_room_layout(
            _approved(room, document),
            "structure",
            room_label=room.name,
            ready_assets=[asset],
            context=context,
        )


@pytest.mark.parametrize("failure", ["missing", "cycle", "too_small"])
def test_tabletop_generation_does_not_invent_support(failure):
    from app.domains.rendering.device_generation import DeviceGenerationInput
    from app.domains.rendering.placement_rules import PlacementEvidence

    room, _, _, _ = _inputs()
    room = replace(room, name="储物间", room_type="storage")
    slot = "r1:device:table_lamp:0"
    parent = slot if failure == "cycle" else "missing-parent"
    devices = {
        slot: DeviceGenerationInput(
            category_code="table_lamp", width_mm=300, depth_mm=200, height_mm=300
        )
    }
    facts = {
        slot: PlacementEvidence(
            mounting_mode="tabletop", installation_confirmed=True, support_slot_id=parent
        )
    }
    if failure == "cycle":
        with pytest.raises(LayoutSolverError, match="support_dependency_cycle"):
            solve_room_layout(
                room,
                "structure",
                device_generation_by_slot=devices,
                placement_evidence_by_slot=facts,
            )
    else:
        if failure == "too_small":
            parent = next(item.slot_id for item in solve_room_layout(room, "structure").items)
            facts[parent] = PlacementEvidence(
                mounting_mode="floor",
                installation_confirmed=True,
                confirmed_conditions=frozenset({"wall_clearance", "passage_clearance"}),
            )
            facts[slot] = replace(facts[slot], support_slot_id=parent)
            devices[slot] = DeviceGenerationInput(
                category_code="table_lamp", width_mm=10000, depth_mm=10000, height_mm=300
            )
        layout = solve_room_layout(
            room, "structure", device_generation_by_slot=devices, placement_evidence_by_slot=facts
        )
        assert all(item.slot_id != slot for item in layout.items)


@pytest.mark.parametrize(
    "document",
    [
        {"category_code": "lighting", "width_mm": 300, "depth_mm": 200, "height_mm": 1500},
        {"category_code": "floor_lamp", "width_mm": True, "depth_mm": 200, "height_mm": 1500},
        {"category_code": "floor_lamp", "width_mm": -1, "depth_mm": 200, "height_mm": 1500},
        {},
    ],
)
def test_device_snapshot_rejects_invalid_generation_input(document):
    with pytest.raises(LayoutSolverError, match="设备生成快照无效"):
        snapshot_device_generation(
            [
                {
                    "room_id": "r1",
                    "slot_id": "r1:device:floor_lamp:0",
                    "device_generation": document,
                },
            ],
            room_id="r1",
        )
