"""L 型实际轮廓、地毯覆盖和模型感知入口回归。"""

import time
from dataclasses import replace

import pytest
from pydantic import ValidationError
from shapely.geometry import Point, box

from app.domains.design_assets.category_registry import registry_category
from app.domains.rendering import furniture_layout as f
from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.placement_rules import (
    PlacementEvidence,
    PlacementResolutionError,
    resolve_placement_contract,
)
from app.domains.rendering.sofa_geometry import SofaGeometry
from app.domains.rendering.supplemental_generation import SupplementalFurnitureInput
from app.domains.scene_compiler.model_aware_layout import solve_model_aware_room_layout
from tests.domains.rendering.test_supplemental_generation import setup_case


def shape(side="left"):
    return SofaGeometry(
        chaise_side=side,
        source_ref="fixture:sofa-review",
        revision="1",
        confirmed=True,
        width_mm=2800,
        depth_mm=1700,
        height_mm=900,
        main_depth_mm=900,
        chaise_width_mm=900,
    )


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("yaw", [0, 90, 180, 270])
def test_l_shape_has_real_notch(side, yaw):
    import math

    item = f.FurnitureItem(
        "s",
        "沙发",
        "primary",
        0,
        0,
        2800,
        1700,
        900,
        yaw,
        required_category="sofa",
        sofa_geometry=shape(side),
    )
    footprint = f._item_polygon(item)
    assert footprint.area == pytest.approx(2800 * 900 + 900 * 800)
    u, v = (-700 if side == "left" else 700), 450
    a = math.radians(yaw)
    assert not footprint.covers(
        Point(-math.sin(a) * u + math.cos(a) * v, math.cos(a) * u + math.sin(a) * v)
    )


@pytest.mark.parametrize("side", ["left", "right"])
def test_sofa_actual_solver_and_fixed_shape(side):
    room, model, context = setup_case("sofa", "客厅")
    model = replace(
        model, width_mm=2800, depth_mm=1700, height_mm=900, sofa_metadata=shape(side).model_dump()
    )
    result = solve_model_aware_room_layout(
        room, "sofa", room_label="客厅", ready_assets=[model], context=context
    )
    item = next(i for i in result.layout.items if i.required_category == "sofa")
    assert item.sofa_geometry == shape(side)
    assert item.asset_id == model.id
    repeated = solve_model_aware_room_layout(
        room,
        "sofa",
        room_label="客厅",
        ready_assets=[model],
        context=context,
        fixed_items=result.layout.items,
    )
    assert next(
        i for i in repeated.layout.items if i.slot_id == item.slot_id
    ).sofa_geometry == shape(side)
    changed = replace(
        model, sofa_metadata=shape("right" if side == "left" else "left").model_dump(),
    )
    with pytest.raises(LayoutSolverError, match="形状资料"):
        solve_model_aware_room_layout(
            room, "sofa", room_label="客厅", ready_assets=[changed], context=context,
            fixed_items=result.layout.items,
        )


def test_rug_actual_generation_and_overlap_boundary():
    room, model, context = setup_case("rug", "客厅")
    model = replace(model, width_mm=1800, depth_mm=1400, height_mm=10)
    result = solve_model_aware_room_layout(
        room, "rug", room_label="客厅", ready_assets=[model], context=context
    )
    rug = next(i for i in result.layout.items if i.required_category == "rug")
    assert rug.asset_id == model.id
    sofa = replace(rug, required_category="sofa", height_mm=900)
    assert not f._items_have_forbidden_collision(rug, sofa)
    assert f._items_have_forbidden_collision(replace(rug, height_mm=100), sofa)
    assert f._items_have_forbidden_collision(
        rug, replace(sofa, required_category="kitchen_cabinet")
    )
    with pytest.raises(ValidationError):
        SupplementalFurnitureInput(
            category_code="rug", asset_id="r", width_mm=1000, depth_mm=800, height_mm=100
        )


@pytest.mark.parametrize("side", ["left", "right"])
def test_coffee_table_candidates_include_l_notch_with_clearance(side):
    couch = f.FurnitureItem(
        slot_id="r1:primary:0",
        name="沙发",
        role="primary",
        x_mm=4500,
        y_mm=3500,
        width_mm=2800,
        depth_mm=1700,
        height_mm=900,
        orientation_deg=0,
        required_category="sofa",
        sofa_geometry=shape(side),
    )
    anchor = f._AnchorChoice(couch, f._item_polygon(couch), "sofa@0")
    slot = f._LayoutSlot(
        order=1,
        slot_id="r1:central:0",
        name="茶几",
        required_category="coffee_table",
        role="central",
        dimensions=((1000, 500, 450),),
        supplemental=False,
        required=False,
        zone="living",
    )
    candidates = f._coffee_table_candidate_drafts(
        slot,
        anchor,
        0,
        box(0, 0, 9000, 7000),
        [anchor.footprint],
        f._CandidateGenerationBudget("r1", time.thread_time() + 10, 10_000),
    )
    rectangular_sofa = f._item_polygon(replace(couch, sofa_geometry=None))
    notch_candidates = [
        candidate
        for candidate in candidates
        if rectangular_sofa.intersection(candidate.footprint).area > 0
    ]

    assert notch_candidates
    assert all(
        candidate.footprint.distance(anchor.footprint) >= 299
        for candidate in notch_candidates
    )


@pytest.mark.parametrize("side", ["left", "right"])
def test_solver_keeps_coffee_table_clear_of_l_shaped_sofa(side):
    room, sofa, context = setup_case("sofa", "客厅")
    sofa = replace(
        sofa, width_mm=2800, depth_mm=1700, height_mm=900, sofa_metadata=shape(side).model_dump()
    )
    _, coffee, _ = setup_case("coffee_table", "客厅")
    coffee = replace(coffee, width_mm=1000, depth_mm=500, height_mm=450)
    result = solve_model_aware_room_layout(
        room,
        "sofa-coffee",
        room_label="客厅",
        ready_assets=[sofa, coffee],
        context=context,
    )
    couch = next(i for i in result.layout.items if i.required_category == "sofa")
    table = next(i for i in result.layout.items if i.required_category == "coffee_table")
    assert f._item_polygon(couch).distance(f._item_polygon(table)) >= 299


def test_wall_cabinet_requires_ceiling_and_wall_evidence():
    evidence = PlacementEvidence(
        mounting_mode="wall", installation_confirmed=True, wall_support_available=True,
        wall_mount_elevation_mm=1500, ceiling_height_mm=2800,
        confirmed_conditions=frozenset(registry_category("kitchen_wall_cabinet").required_conditions),
    )
    assert resolve_placement_contract("kitchen_wall_cabinet", height_mm=700,
                                     evidence=evidence).base_elevation_mm == 1500
    for invalid in [replace(evidence, wall_support_available=False),
                    replace(evidence, ceiling_height_mm=None),
                    replace(evidence, wall_mount_elevation_mm=2500)]:
        with pytest.raises(PlacementResolutionError):
            resolve_placement_contract("kitchen_wall_cabinet", height_mm=700, evidence=invalid)


@pytest.mark.parametrize("category,blocked", [("display_cabinet", True), ("sofa", False)])
def test_fixed_rug_obstacles_follow_candidate_category(monkeypatch, category, blocked):
    room, rug_model, context = setup_case("rug", "客厅")
    rug_model = replace(rug_model, width_mm=1800, depth_mm=1400, height_mm=10)
    initial = solve_model_aware_room_layout(
        room, "rug", room_label="客厅", ready_assets=[rug_model], context=context,
    )
    rug = next(i for i in initial.layout.items if i.required_category == "rug")
    _, model, _ = setup_case(category, "客厅")
    original = f._wall_candidate_drafts
    checked = []

    def check(slot, *args, **kwargs):
        if slot.required_category == category:
            # walls, order, windows, centroid, room, obstacles
            obstacles = args[5]
            checked.append(any(g.equals(f._item_polygon(rug)) for g in obstacles))
        return original(slot, *args, **kwargs)

    monkeypatch.setattr(f, "_wall_candidate_drafts", check)
    result = solve_model_aware_room_layout(
        room, "fixed-rug", room_label="客厅", ready_assets=[rug_model, model],
        context=context, fixed_items=[rug],
    )
    assert checked and all(value == blocked for value in checked)
    selected = next(i for i in result.layout.items if i.required_category == category)
    if blocked:
        assert f._item_polygon(selected).intersection(f._item_polygon(rug)).area < 0.001


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("yaw", [0, 90, 180, 270])
def test_instance_sofa_faces_preserve_notch(monkeypatch, side, yaw):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    from app.domains.rendering import instance_map as im

    item = f.FurnitureItem(
        "s", "沙发", "primary", 200, 300, 2800, 1700, 900, yaw,
        required_category="sofa", sofa_geometry=shape(side), base_elevation_mm=100,
    )
    faces = []
    monkeypatch.setattr(im, "_raster_triangle", lambda c, z, tri, *args: faces.append(tri))
    im._raster_furniture(None, [], item, 1200, 2300, (1, 2, 3), None, None, 100, 100)
    assert len(faces) == 16  # 四个顶面三角形、六个侧面各两个三角形。
    top_faces = [tri for tri in faces if all(v[1] == 1.0 for v in tri)]
    assert len(top_faces) == 4
    top = unary_union([
        Polygon([(v[0] * 1000 - 1200, v[2] * 1000 - 2300) for v in tri])
        for tri in top_faces
    ])
    assert top.symmetric_difference(f._item_polygon(item)).area < 0.001


def test_complete_layout_save_checks_hidden_collision_but_allows_rug():
    room, _, _ = setup_case("sofa", "客厅")
    sofa = f.FurnitureItem("s", "沙发", "primary", 2500, 2000, 1400, 800, 900, 0,
                           required_category="sofa")
    lamp = replace(sofa, slot_id="lamp", name="落地灯", required_category="floor_lamp",
                   width_mm=300, depth_mm=300, height_mm=1600)
    assert any(v.kind == "furniture_overlap" for v in f.validate_layout(
        [sofa, lamp], room, check_furniture_conflicts=True,
    ))
    rug = replace(lamp, required_category="rug", height_mm=10)
    assert not f.validate_layout([sofa, rug], room, check_furniture_conflicts=True)
    overhead = replace(lamp, required_category="pendant_lamp", base_elevation_mm=2200)
    assert not any(v.kind == "furniture_overlap" for v in f.validate_layout(
        [sofa, overhead], room, check_furniture_conflicts=True,
    ))


def test_complete_layout_save_checks_hidden_clearance():
    room, _, _ = setup_case("desk", "书房")
    desk = f.FurnitureItem("d", "书桌", "desk", 2000, 2000, 1200, 600, 750, 0,
                           required_category="desk")
    lamp = replace(desk, slot_id="lamp", name="落地灯", required_category="floor_lamp",
                   x_mm=2500, width_mm=200, depth_mm=200, height_mm=1600)
    assert not f._item_polygon(desk).intersects(f._item_polygon(lamp))
    assert any(v.kind == "furniture_clearance" for v in f.validate_layout(
        [desk, lamp], room, check_furniture_conflicts=True,
    ))


@pytest.mark.parametrize("name,reported,blocked", [
    ("主卧", 7, False), ("", 7, False), ("主卧", 8, True), ("", 0, True),
])
def test_save_clearance_uses_solver_room_context(name, reported, blocked):
    room, _, _ = setup_case("wardrobe", "主卧")
    room = replace(room, name=name, room_type="master_bedroom", area=reported)
    wardrobe = f.FurnitureItem("w", "衣柜", "storage", 2000, 2000, 1000, 600, 1800, 0,
                               required_category="wardrobe")
    lamp = replace(wardrobe, slot_id="l", required_category="floor_lamp", x_mm=2800,
                   width_mm=200, depth_mm=200, height_mm=1000)
    assert any(v.kind == "furniture_clearance" for v in f.validate_layout(
        [wardrobe, lamp], room, check_furniture_conflicts=True,
    )) == blocked
    assert f._layout_room_context(room) == f._layout_room_context(room, name or room.room_type)


def test_group_id_alone_does_not_exempt_collision():
    room, _, _ = setup_case("dining_table", "餐厅")
    table = f.FurnitureItem("t", "餐桌", "primary", 2500, 2000, 1400, 800, 750, 0,
                            required_category="dining_table", group_id="untrusted")
    chair = replace(table, slot_id="c", required_category="dining_chair",
                    parent_slot_id="t", seat_index=0, width_mm=400, depth_mm=400)
    assert any(v.kind == "furniture_overlap" for v in f.validate_layout(
        [table, chair], room, check_furniture_conflicts=True,
    ))
