"""整套餐区的真实求解、固定回读和严格保存校验；不依赖 SVG 或内部座位资料。"""

import math
from dataclasses import replace

import pytest
from shapely import affinity
from shapely.geometry import Polygon

from app.domains.rendering.control_maps import OpeningGeometry, Point2D
from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.dining_generation import DiningGenerationInput
from app.domains.rendering.furniture_layout import (
    FurnitureItem,
    _dining_set_grid_drafts,
    _door_clearance_geometry,
    _item_polygon,
    _new_candidate_generation_budget,
    layout_generation_catalog,
    validate_layout,
)
from tests.domains.rendering.test_dining_layout import _fixed_table, _room, _solve


def descriptor():
    return DiningGenerationInput(mode="complete_set", table_dimensions=(1800, 1200, 900))


def fixed_set(room, **pose):
    return replace(
        _fixed_table(room, descriptor(), **pose),
        required_category="dining_set", name="餐桌椅组合",
    )


def perimeter(item):
    # 独立从实际整套轮廓外扩，不读取生产净空函数结果作为期望。
    return _item_polygon(item).buffer(450, join_style="mitre")


@pytest.mark.parametrize("yaw", [0, 90, 180, 37])
def test_set_prefers_kitchen_side_after_rotation(yaw):
    room = _room()
    def rotate(p):
        return (
            p[0] * math.cos(math.radians(yaw)) - p[1] * math.sin(math.radians(yaw)),
            p[0] * math.sin(math.radians(yaw)) + p[1] * math.cos(math.radians(yaw)),
        )
    boundary = affinity.rotate(Polygon([(p.x, p.y) for p in room.polygon]), yaw, origin=(0, 0))
    room = replace(room, polygon=[Point2D(x, y) for x, y in list(boundary.exterior.coords)[:-1]])
    layout = _solve(room, descriptor(), kitchen_hint=rotate((3000, -1500)))
    table = next(i for i in layout.items if i.required_category == "dining_set")
    origin = (min(p.x for p in room.polygon), min(p.y for p in room.polygon))
    world = (table.x_mm + origin[0], table.y_mm + origin[1])
    assert math.dist(world, rotate((3000, -1500))) < math.dist(world, rotate((3000, 6500)))
    local_boundary = affinity.translate(boundary, xoff=-origin[0], yoff=-origin[1])
    assert local_boundary.buffer(2).covers(perimeter(table))
    assert not any(i.required_category == "dining_chair" for i in layout.items)
    # 餐边柜依附整组，不能因为根类别改名而消失。
    assert any(i.required_category == "sideboard" for i in layout.items)


def test_no_kitchen_hint_still_generates_valid_set_and_fixed_replay():
    room = _room()
    initial = _solve(room, descriptor())
    table = next(i for i in initial.items if i.required_category == "dining_set")
    assert validate_layout(initial.items, room, check_furniture_conflicts=True) == []
    reread = _solve(room, descriptor(), fixed_items=initial.items)
    saved = next(i for i in reread.items if i.slot_id == table.slot_id)
    assert (saved.x_mm, saved.y_mm, saved.orientation_deg) == (
        table.x_mm, table.y_mm, table.orientation_deg,
    )


def test_small_room_skips_set_instead_of_shrinking_or_losing_clearance():
    room = _room(2400, 1800)
    layout = _solve(room, descriptor())
    assert not any(i.required_category == "dining_set" for i in layout.items)
    assert layout.skipped_reasons


@pytest.mark.parametrize("yaw", [0, 37, 90])
def test_fixed_set_wall_clearance_rejected_by_solve_and_save(yaw):
    room = _room()
    table = fixed_set(room, x=0, y=2500, yaw=yaw)
    table = replace(table, x_mm=200 - _item_polygon(table).bounds[0])
    # 实体仍在屋内，但至少一侧不够外围净空。
    assert Polygon([(p.x, p.y) for p in room.polygon]).covers(_item_polygon(table))
    assert any(v.kind == "dining_clearance" for v in validate_layout(
        [table], room, check_furniture_conflicts=True,
    ))
    with pytest.raises(LayoutSolverError):
        _solve(room, descriptor(), fixed_items=[table])


def test_door_clearance_checked_on_set_perimeter_not_just_body():
    room = _room()
    door = OpeningGeometry(id="entry", kind="door", host_ids=[],
                           points=[Point2D(2500, 0), Point2D(3500, 0)])
    table = fixed_set(room, x=3000, y=1750, yaw=90)
    assert _item_polygon(table).bounds[1] > 1000
    assert any(v.kind == "dining_clearance" for v in validate_layout(
        [table], room, openings=[door], check_furniture_conflicts=True,
    ))
    with pytest.raises(LayoutSolverError):
        _solve(room, descriptor(), fixed_items=[table], openings=[door])
    layout = _solve(room, descriptor(), openings=[door], kitchen_hint=(3000, -1000))
    assert validate_layout(
        layout.items, room, openings=[door], check_furniture_conflicts=True,
    ) == []


def test_other_furniture_cannot_occupy_set_perimeter_on_save():
    room = _room()
    table = fixed_set(room)
    other = FurnitureItem(
        slot_id="other", name="座椅", role="chair", x_mm=3850, y_mm=2500,
        width_mm=200, depth_mm=200, height_mm=800, orientation_deg=0,
        required_category="chair",
    )
    assert not _item_polygon(table).intersects(_item_polygon(other))
    assert any(v.kind == "furniture_clearance" for v in validate_layout(
        [table, other], room, check_furniture_conflicts=True,
    ))


def test_fixed_set_and_sofa_keep_distinct_zones_on_solve_and_save():
    room = _room(8000, 6000, combined=True)
    table = fixed_set(room, x=5000, y=3000)
    sofa = FurnitureItem(
        slot_id=f"{room.id}:primary:0", name="沙发", role="primary",
        x_mm=2750, y_mm=3000, width_mm=2000, depth_mm=800,
        height_mm=900, orientation_deg=0, required_category="sofa",
    )
    assert not perimeter(table).intersects(_item_polygon(sofa))
    assert any(v.kind == "dining_zone_clearance" for v in validate_layout(
        [table, sofa], room, check_furniture_conflicts=True,
    ))
    with pytest.raises(LayoutSolverError):
        _solve(room, descriptor(), fixed_items=[table, sofa])


@pytest.mark.parametrize("yaw", [0, 37, 90])
@pytest.mark.parametrize("pocket_size", [(3000, 2400), (2730, 2130)])
def test_bounded_grid_finds_off_axis_pocket_without_reducing_clearance(yaw, pocket_size):
    from shapely.geometry import box

    room = _room(8000, 9000)
    boundary = affinity.rotate(box(0, 0, 8000, 9000), yaw, origin=(0, 0))
    pocket = affinity.rotate(
        box(1700, 4500, 1700 + pocket_size[0], 4500 + pocket_size[1]), yaw, origin=(0, 0),
    )
    vertices = list(boundary.exterior.coords)
    walls = list(zip(vertices[:-1], vertices[1:], strict=True))
    slot = replace(next(iter(layout_generation_catalog(room).values())),
                   required_category="dining_set", dimensions=(descriptor().table_dimensions,))
    budget = _new_candidate_generation_budget(room.id, None)
    before = budget.remaining_operations
    drafts = _dining_set_grid_drafts(
        slot, walls, (4000, 4500), (4000, 4500), boundary, [boundary.difference(pocket)],
        budget, proximity_point=(4000, 10000),
    )
    assert drafts
    assert len(drafts) <= 64
    assert before - budget.remaining_operations <= 64 * 64 * 2
    assert all(pocket.buffer(2).covers(perimeter(d.item)) for d in drafts)


@pytest.mark.parametrize("yaw", [0, 37, 90, 180])
@pytest.mark.parametrize("kind,subtype", [("door", "door:4"), ("opening", "opening")])
def test_non_swing_opening_keeps_passage_without_swing_depth(yaw, kind, subtype):
    from shapely.geometry import Point, box

    def rotate(point):
        return tuple(affinity.rotate(Point(*point), yaw, origin=(0, 0)).coords[0])

    room = affinity.rotate(box(0, 0, 6000, 6000), yaw, origin=(0, 0))
    actual = _door_clearance_geometry(
        {"a": rotate((2000, 0)), "b": rotate((4000, 0)), "kind": kind, "subtype": subtype},
        (rotate((0, 0)), rotate((6000, 0))), rotate((3000, 3000)), room,
    )
    expected = affinity.rotate(box(1900, 0, 4100, 900), yaw, origin=(0, 0))
    assert actual.symmetric_difference(expected).area < 1e-6


@pytest.mark.parametrize("subtype", [None, "door:1", "unknown"])
def test_swing_and_unknown_openings_keep_conservative_protection(subtype):
    from shapely.geometry import box

    actual = _door_clearance_geometry(
        {"a": (2000, 0), "b": (4000, 0), "kind": "door", "subtype": subtype},
        ((0, 0), (6000, 0)), (3000, 3000), box(0, 0, 6000, 6000),
    )
    assert actual.equals(box(1900, -100, 4100, 1200))


def test_sliding_kitchen_entry_preserves_real_dining_clearance_and_living_core():
    room = _room(4400, 7800, combined=True)
    value = DiningGenerationInput(mode="complete_set", table_dimensions=(1504, 1258, 1458))
    doors = [
        OpeningGeometry("kitchen", "door", [Point2D(1100, 7860), Point2D(3350, 7860)],
                        [], subtype="door:4", sill_mm=0),
        OpeningGeometry("bedroom-left", "door", [Point2D(-120, 3800), Point2D(-120, 4600)],
                        [], subtype="door:1", sill_mm=0),
        OpeningGeometry("bedroom-right", "door", [Point2D(4460, 3800), Point2D(4460, 4600)],
                        [], subtype="door:1", sill_mm=0),
    ]
    layout = _solve(room, value, openings=doors, kitchen_hint=(2200, 9000))
    assert {"sofa", "tv_stand", "coffee_table", "dining_set"}.issubset(
        {i.required_category for i in layout.items},
    )
    table = next(i for i in layout.items if i.required_category == "dining_set")
    assert table.y_mm > 5000
    assert (table.width_mm, table.depth_mm, table.height_mm) == value.table_dimensions
    assert validate_layout(layout.items, room, openings=doors, check_furniture_conflicts=True) == []
    replay = _solve(room, value, fixed_items=layout.items, openings=doors)
    assert next(i for i in replay.items if i.slot_id == table.slot_id) == table
