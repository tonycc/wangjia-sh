"""可选物品实际生成与书桌净空回归；合成输入不替代实模验收。"""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from shapely.geometry import box

from app.domains.rendering import furniture_layout as f
from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.supplemental_generation import snapshot_supplemental_generation
from app.domains.scene_compiler.model_aware_layout import solve_model_aware_room_layout
from app.domains.scene_compiler.placement_runtime import (
    installation_geometry_hash,
    installation_source_document,
    prepare_device_generation,
)
from app.domains.scene_compiler.supplemental_runtime import prepare_supplemental_generation
from tests.domains.scene_compiler.test_dining_runtime import asset, inputs
from tests.domains.scene_compiler.test_placement_runtime import _approved, _fixture

CASES = [
    ("armchair", "书房"),
    ("stool", "餐厅"),
    ("side_table", "主卧"),
    ("console_table", "玄关"),
    ("display_cabinet", "客厅"),
    ("dresser", "儿童房"),
]


def setup_case(code, label, yaw=0):
    room, _, context = inputs()
    room = replace(room, name=label, room_type=label)
    model = replace(
        asset("dining_table"),
        id=code,
        code=code,
        semantic_category=code,
        width_mm=600,
        depth_mm=350,
        height_mm=800,
        default_orientation_deg=yaw,
        dining_metadata=None,
        dining_version_id=None,
    )
    return room, model, context


def record(slot, desc, model):
    return dict(
        room_id="r1",
        slot_id=slot,
        supplemental_generation=desc.model_dump(),
        design_asset_id=model.id,
        asset_width_mm=model.width_mm,
        asset_depth_mm=model.depth_mm,
        asset_height_mm=model.height_mm,
        default_orientation_deg=model.default_orientation_deg,
    )


@pytest.mark.parametrize("code,label", CASES)
@pytest.mark.parametrize("yaw", [0, 90])
def test_actual_generation_uses_exact_model_dimensions_and_snapshot_replay(code, label, yaw):
    room, model, context = setup_case(code, label, yaw)
    result = solve_model_aware_room_layout(
        room,
        "audit",
        room_label=label,
        ready_assets=[model],
        context=context,
    )
    selected = [i for i in result.layout.items if i.required_category == code]
    assert len(selected) == 1
    item = selected[0]
    desc = result.supplemental_generation_by_slot[item.slot_id]
    assert item.asset_id == model.id
    assert (item.width_mm, item.depth_mm, item.height_mm) == (
        desc.width_mm,
        desc.depth_mm,
        desc.height_mm,
    )
    assert sorted((item.width_mm, item.depth_mm)) == [350, 600]
    frozen = snapshot_supplemental_generation([record(item.slot_id, desc, model)], room_id=room.id)
    replay = f.solve_room_layout(
        room,
        "audit",
        room_label=label,
        supplemental_generation_by_slot=frozen,
        dining_generation_by_slot=result.dining_generation_by_slot,
    )

    def geometry(items):
        return [{k: v for k, v in i.to_dict().items() if k != "asset_id"} for i in items]

    assert geometry(replay.items) == geometry(result.layout.items)
    assert frozen[item.slot_id].asset_id == item.asset_id


@pytest.mark.parametrize("code,label", CASES)
def test_missing_or_wrong_category_does_not_invent_optional_item(code, label):
    room, model, context = setup_case(code, label)
    for models in ([], [replace(model, semantic_category="table")]):
        generated, bindings = prepare_supplemental_generation(room, models, context)
        assert not generated and not bindings


def test_unrelated_room_does_not_generate_six_categories():
    room, model, context = setup_case("console_table", "卫生间")
    assert prepare_supplemental_generation(room, [model], context) == ({}, {})


@pytest.mark.parametrize("has_installation_metadata", [False, True])
def test_oversized_optional_keeps_replay_input_without_scaling(has_installation_metadata):
    room, model, context = setup_case("console_table", "玄关")
    model = replace(model, width_mm=20000, depth_mm=20000)
    if has_installation_metadata:
        model = replace(model, installation_source=_fixture("console_table")[2].installation_source)
    result = solve_model_aware_room_layout(
        room,
        "audit",
        room_label=room.name,
        ready_assets=[model],
        context=context,
    )
    assert not any(i.required_category == "console_table" for i in result.layout.items)
    assert len(result.supplemental_generation_by_slot) == 1
    desc = next(iter(result.supplemental_generation_by_slot.values()))
    assert desc.width_mm == desc.depth_mm == 20000


def test_selected_optional_model_still_requires_its_declared_installation_evidence():
    room, model, context = setup_case("console_table", "玄关")
    model = replace(model, installation_source=_fixture("console_table")[2].installation_source)
    with pytest.raises(LayoutSolverError, match="installation_scene_unknown"):
        solve_model_aware_room_layout(
            room, "audit", room_label=room.name, ready_assets=[model], context=context,
        )


@pytest.mark.parametrize("change", ["duplicate", "asset", "dimensions", "slot"])
def test_snapshot_rejects_inconsistent_input(change):
    room, model, context = setup_case("console_table", "玄关")
    generated, _ = prepare_supplemental_generation(room, [model], context)
    slot, desc = next(iter(generated.items()))
    value = record(slot, desc, model)
    records = [value]
    if change == "duplicate":
        records.append(value)
    elif change == "asset":
        value["design_asset_id"] = "other"
    elif change == "dimensions":
        value["asset_width_mm"] = 999
    else:
        value["slot_id"] = "other:optional:console_table:0"
    with pytest.raises(LayoutSolverError):
        snapshot_supplemental_generation(records, room_id=room.id)


def test_desk_front_ten_mm_gap_is_candidate_conflict_and_final_rejection():
    items = [
        f.FurnitureItem(
            "d", "书桌", "desk", 350, 2000, 1200, 600, 750, 0, required_category="desk"
        ),
        f.FurnitureItem(
            "b", "书架", "storage", 860, 2000, 1200, 400, 1200, 180, required_category="bookshelf"
        ),
    ]
    candidates = []
    for n, it in enumerate(items):
        slot = f._LayoutSlot(
            n,
            it.slot_id,
            it.name,
            it.required_category,
            it.role,
            ((it.width_mm, it.depth_mm, it.height_mm),),
            False,
            True,
            "general",
        )
        candidates.append(
            f._placement_candidate_from_draft(
                slot,
                f._CandidateDraft(it, f._item_polygon(it), 100),
                0,
                room_key="书房",
                area_m2=5.55,
                room_id="audit",
                placement_evidence_by_slot=None,
            )
        )
    assert f._candidate_conflicts(
        {c.item.slot_id: [c] for c in candidates},
        SimpleNamespace(consume=lambda *a: None),
        room_key="书房",
        area_m2=5.55,
    ) == {("b@0", "d@0")}
    walls = [
        ((0, 0), (1110, 0)),
        ((1110, 0), (1110, 5000)),
        ((1110, 5000), (0, 5000)),
        ((0, 5000), (0, 0)),
    ]
    with pytest.raises(LayoutSolverError, match="净空"):
        f._validate_cp_sat_solution(
            "audit", box(0, 0, 1110, 5000), [], {}, candidates, walls, [None] * 4, []
        )


@pytest.mark.parametrize("yaw", [0, 90, 180, 270])
def test_desk_clearance_follows_front_and_label_is_not_identity(yaw):
    it = f.FurnitureItem(
        "d", "任意展示名", "desk", 2000, 2000, 1200, 600, 750, yaw, required_category="desk"
    )
    clearance = f._item_use_clearance(it, f._item_polygon(it))
    assert clearance.area == pytest.approx(1200 * 900)
    assert clearance.intersection(f._item_polygon(it)).area == pytest.approx(0, abs=1e-6)


def test_fixed_desk_cannot_put_its_front_clearance_outside_room():
    room, _, _ = setup_case("armchair", "书房")
    catalog = f.layout_generation_catalog(room, room_label="书房")
    slot = next(s for s, value in catalog.items() if value.required_category == "desk")
    # 桌体在房内，朝右的使用空间越过右侧墙面。
    fixed = f.FurnitureItem(
        slot, "书桌", "desk", 5500, 2500, 1200, 600, 750, 0, required_category="desk"
    )
    with pytest.raises(LayoutSolverError, match="书桌固定摆位缺少必要使用净空"):
        f.solve_room_layout(room, "audit", room_label="书房", fixed_items=[fixed])


def test_optional_explicit_installation_source_pins_version_and_consumes_evidence():
    room, _, model, _, document = _fixture("console_table")
    room = replace(room, name="玄关", room_type="玄关")
    model = replace(model, width_mm=600, depth_mm=350, height_mm=800)
    _, _, context = inputs()
    slot = "r1:optional:console_table:0"
    document["slots"][0]["slot_id"] = slot
    document["slots"][0]["ceiling_height_mm"] = 2800
    source_room = _approved(room, document)
    generated, bindings = prepare_supplemental_generation(source_room, [model], context)
    devices, _, evidence = prepare_device_generation(
        source_room,
        [model],
        context,
        additional_catalog=generated,
    )
    proposal = f.solve_room_layout(
        source_room,
        "audit",
        room_label=room.name,
        supplemental_generation_by_slot=generated,
        device_generation_by_slot=devices,
        placement_evidence_by_slot=evidence,
    )
    document["layout_geometry_hash"] = installation_geometry_hash(
        room,
        proposal,
        {slot: installation_source_document(model, room)},
    )
    result = solve_model_aware_room_layout(
        _approved(room, document),
        "audit",
        room_label=room.name,
        ready_assets=[model],
        context=context,
    )
    assert result.bindings_by_slot[slot].design_asset_id == bindings[slot].design_asset_id
    assert result.placement_evidence_by_slot[slot].installation_confirmed
    assert result.placement_geometry_hash == document["layout_geometry_hash"]
