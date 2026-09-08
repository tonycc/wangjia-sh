"""餐组通过实际 CP-SAT 入口的集成回归；审核证据均为合成夹具。"""

import math
from dataclasses import replace
from itertools import combinations

import pytest
from shapely.geometry import Polygon, box

from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RoomGeometry,
    StructuralElementGeometry,
)
from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.dining_generation import DiningGenerationInput
from app.domains.rendering.dining_groups import dining_chair_slot_id, dining_group_id
from app.domains.rendering.dining_seating import DiningTableGeometry
from app.domains.rendering.furniture_layout import (
    FurnitureItem,
    _item_polygon,
    solve_room_layout,
)


def _room(width=6000, depth=5000, *, combined=False):
    return RoomGeometry(
        id="dining-room",
        name="客餐厅" if combined else "餐厅",
        room_type="living_dining" if combined else "dining",
        area=width * depth / 1e6,
        polygon=[Point2D(0, 0), Point2D(width, 0), Point2D(width, depth), Point2D(0, depth)],
    )


def _slot(room):
    return f"{room.id}:central:{1 if room.room_type == 'living_dining' else 0}"


def _descriptor(*, shape="rectangle", tuck=100, min_seats=2, pullback=450):
    return DiningGenerationInput(
        mode="independent",
        table_dimensions=(1400, 1400, 750) if shape == "round" else (1200, 800, 750),
        chair_dimensions=(450, 450, 850),
        geometry=DiningTableGeometry(
            version="dining-geometry-v1",
            reviewed=True,
            shape=shape,
            tabletop_underside_mm=680.0,
            legs=(),
            chair_seat_height_mm=450.0,
            pullback_mm=pullback,
            tuck_mm=tuck,
            min_seats=min_seats,
            max_seats=8,
        ),
    )


def _solve(room, descriptor=None, **kwargs):
    return solve_room_layout(
        room,
        "dining-structure",
        dining_generation_by_slot={
            _slot(room): descriptor or _descriptor(),
        },
        **kwargs,
    )


def _fixed_table(room, descriptor=None, *, x=None, y=None, yaw=0):
    descriptor = descriptor or _descriptor()
    w, d, h = descriptor.table_dimensions
    return FurnitureItem(
        slot_id=_slot(room),
        name="餐桌",
        role="central",
        x_mm=x if x is not None else room.polygon[2].x / 2,
        y_mm=y if y is not None else room.polygon[2].y / 2,
        width_mm=w,
        depth_mm=d,
        height_mm=h,
        orientation_deg=yaw,
        required_category="dining_table",
        group_id=dining_group_id(room.id, _slot(room)),
        dining_rule_version="dining-group-v1",
    )


def _chairs(layout):
    return [item for item in layout.items if item.required_category == "dining_chair"]


def _pullback(chair, distance):
    """独立计算椅背后的扫掠增量，避免测试复用生成模块的碰撞结果。"""
    a = math.radians(chair.orientation_deg)
    nx, ny = math.cos(a), math.sin(a)
    tx, ty = -ny, nx
    return Polygon(
        [
            (chair.x_mm - nx * back + tx * side, chair.y_mm - ny * back + ty * side)
            for back, side in (
                (chair.depth_mm / 2, -chair.width_mm / 2),
                (chair.depth_mm / 2 + distance, -chair.width_mm / 2),
                (chair.depth_mm / 2 + distance, chair.width_mm / 2),
                (chair.depth_mm / 2, chair.width_mm / 2),
            )
        ]
    )


def _assert_geometry(room, layout, descriptor, obstacles=()):
    boundary = Polygon([(p.x, p.y) for p in room.polygon])
    for item in layout.items:
        body = _item_polygon(item)
        assert boundary.buffer(1e-6).covers(body), item.slot_id
        assert all(body.intersection(o).area < 1e-6 for o in obstacles), item.slot_id
    for first, second in combinations(layout.items, 2):
        if first.parent_slot_id == second.slot_id or second.parent_slot_id == first.slot_id:
            continue  # 唯一允许的桌面/椅座收纳重叠，椅身之间仍检查。
        assert _item_polygon(first).intersection(_item_polygon(second)).area < 1e-6, (
            first.slot_id,
            second.slot_id,
        )
    for chair in _chairs(layout):
        clearance = _pullback(chair, descriptor.geometry.pullback_mm)
        assert boundary.buffer(1e-6).covers(clearance)
        assert all(clearance.intersection(o).area < 1e-6 for o in obstacles)
        assert all(
            clearance.intersection(_item_polygon(other)).area < 1e-6 for other in layout.items
        )


@pytest.mark.parametrize("combined", [False, True])
def test_spacious_actual_solver_selects_one_complete_group(combined):
    room = _room(8000, 6000, combined=combined)
    descriptor = _descriptor()
    layout = _solve(room, descriptor)
    tables = [i for i in layout.items if i.required_category == "dining_table"]
    assert len(tables) == 1
    assert len(_chairs(layout)) == 6
    table = tables[0]
    assert (table.width_mm, table.depth_mm, table.height_mm) == descriptor.table_dimensions
    assert table.group_id == dining_group_id(room.id, _slot(room))
    assert {c.seat_index for c in _chairs(layout)} == set(range(6))
    for chair in _chairs(layout):
        assert chair.parent_slot_id == table.slot_id
        assert chair.group_id == table.group_id
        assert chair.slot_id == dining_chair_slot_id(table.group_id, chair.seat_index)
        assert (chair.width_mm, chair.depth_mm, chair.height_mm) == descriptor.chair_dimensions
    if combined:
        assert any(i.required_category == "sofa" for i in layout.items)
    _assert_geometry(room, layout, descriptor)


@pytest.mark.parametrize("yaw", [17, 37, 123])
def test_fixed_table_arbitrary_angle_and_original_group_replay(yaw):
    room, descriptor = _room(), _descriptor()
    fixed = _fixed_table(room, yaw=yaw)
    first = _solve(room, descriptor, fixed_items=[fixed])
    chairs = _chairs(first)
    assert len(chairs) == 6
    table = next(i for i in first.items if i.slot_id == fixed.slot_id)
    assert (table.x_mm, table.y_mm, table.orientation_deg) == (
        fixed.x_mm,
        fixed.y_mm,
        yaw,
    )
    # 旋转后的局部座位坐标必须仍符合 width 沿 Y、depth 沿 X。
    a = math.radians(yaw)
    first_chair = next(c for c in chairs if c.seat_index == 0)
    dx, dy = first_chair.x_mm - fixed.x_mm, first_chair.y_mm - fixed.y_mm
    assert dx * math.cos(a) + dy * math.sin(a) == pytest.approx(525)
    assert -dx * math.sin(a) + dy * math.cos(a) == pytest.approx(-225)
    replay = _solve(room, descriptor, fixed_items=[table, *chairs])
    assert sorted((c.to_dict() for c in _chairs(replay)), key=lambda c: c["slot_id"]) == sorted(
        (c.to_dict() for c in chairs),
        key=lambda c: c["slot_id"],
    )
    _assert_geometry(room, replay, descriptor)


@pytest.mark.parametrize("mutation", ["position", "orientation", "orphan"])
def test_illegal_fixed_single_chair_is_rejected(mutation):
    room, descriptor = _room(), _descriptor()
    table = _fixed_table(room, yaw=37)
    initial = _solve(room, descriptor, fixed_items=[table])
    chairs = _chairs(initial)
    assert chairs
    if mutation == "position":
        chairs[0] = replace(chairs[0], x_mm=chairs[0].x_mm + 100)
    elif mutation == "orientation":
        chairs[0] = replace(chairs[0], orientation_deg=chairs[0].orientation_deg + 15)
    with pytest.raises(LayoutSolverError) as error:
        _solve(room, descriptor, fixed_items=chairs if mutation == "orphan" else [table, *chairs])
    assert error.value.code == "LAYOUT_DINING_UNRESOLVED"


def test_compact_fixed_group_reduces_end_seats_without_shrinking():
    room, descriptor = _room(2500, 1900), _descriptor()
    layout = _solve(room, descriptor, fixed_items=[_fixed_table(room)])
    assert [c.seat_index for c in _chairs(layout)] == [0, 1, 2, 3]
    _assert_geometry(room, layout, descriptor)


def test_impossible_minimum_skips_table_and_all_chairs():
    room = _room(1500, 1500)
    layout = _solve(room)
    assert not any(i.required_category in {"dining_table", "dining_chair"} for i in layout.items)
    assert _slot(room) in layout.skipped_reasons


def test_door_side_group_preserves_body_and_pullback_passage():
    room, descriptor = _room(4200, 3400), _descriptor()
    door = OpeningGeometry(
        id="entry",
        kind="door",
        points=[Point2D(1500, 0), Point2D(2500, 0)],
        host_ids=[],
    )
    layout = _solve(room, descriptor, openings=[door])
    assert len(_chairs(layout)) >= descriptor.geometry.min_seats
    _assert_geometry(room, layout, descriptor, [box(1500, 0, 2500, 800)])


@pytest.mark.parametrize("target", ["body", "pullback"])
def test_structural_obstacle_in_last_seat_forces_reduction(target):
    room, descriptor = _room(), _descriptor()
    fixed = _fixed_table(room)
    initial = _solve(room, descriptor, fixed_items=[fixed])
    last = next(c for c in _chairs(initial) if c.seat_index == 5)
    footprint = _item_polygon(last) if target == "body" else _pullback(last, 450)
    obstacle = footprint.centroid.buffer(30).envelope
    if target == "pullback":
        assert all(obstacle.intersection(_item_polygon(i)).area < 1e-6 for i in initial.items)
    column = StructuralElementGeometry(
        id="column",
        kind="pillar",
        polygon=[Point2D(x, y) for x, y in list(obstacle.exterior.coords)[:-1]],
    )
    layout = _solve(room, descriptor, fixed_items=[fixed], structural_elements=[column])
    assert [c.seat_index for c in _chairs(layout)] == [0, 1, 2, 3, 4]
    _assert_geometry(room, layout, descriptor, [obstacle])


@pytest.mark.parametrize("combined", [False, True])
def test_unavailable_evidence_never_leaves_a_default_single_table(combined):
    room = _room(combined=combined)
    descriptor = DiningGenerationInput(mode="unavailable", reason_code="unknown_geometry")
    layout = _solve(room, descriptor)
    assert not any(
        i.required_category in {"dining_table", "dining_chair", "dining_set"} for i in layout.items
    )
    assert layout.skipped_reasons[_slot(room)] == "unknown_geometry"


def test_unavailable_fixed_group_requires_reconfirmation():
    room = _room()
    descriptor = DiningGenerationInput(mode="unavailable", reason_code="unknown_geometry")
    with pytest.raises(LayoutSolverError) as error:
        _solve(room, descriptor, fixed_items=[_fixed_table(room)])
    assert error.value.code == "LAYOUT_DINING_UNRESOLVED"


def test_complete_set_uses_actual_dimensions_and_adds_no_chairs():
    room = _room()
    descriptor = DiningGenerationInput(mode="complete_set", table_dimensions=(2200, 1800, 900))
    layout = _solve(room, descriptor)
    groups = [i for i in layout.items if i.required_category == "dining_set"]
    assert len(groups) == 1
    assert (groups[0].width_mm, groups[0].depth_mm, groups[0].height_mm) == (2200, 1800, 900)
    assert not _chairs(layout)
    assert not any(i.required_category == "dining_table" for i in layout.items)


def test_fixed_dining_bundle_constrains_other_living_room_furniture():
    room, descriptor = _room(8000, 6000, combined=True), _descriptor()
    fixed = _fixed_table(room, x=5800, y=3000, yaw=23)
    layout = _solve(room, descriptor, fixed_items=[fixed])
    assert len(_chairs(layout)) == 6
    assert any(i.required_category == "sofa" for i in layout.items)
    assert any(i.group_id != fixed.group_id for i in layout.items)
    _assert_geometry(room, layout, descriptor)


def test_unknown_table_slot_is_rejected_instead_of_ignored():
    room = _room()
    with pytest.raises(LayoutSolverError) as error:
        solve_room_layout(
            room,
            "dining-structure",
            dining_generation_by_slot={
                "unknown:central:0": _descriptor(),
            },
        )
    assert error.value.code == "LAYOUT_DINING_UNRESOLVED"


@pytest.mark.parametrize("yaw", [0, 31])
def test_round_tuck_geometry_survives_actual_solver(yaw):
    room, descriptor = _room(), _descriptor(shape="round", tuck=100)
    fixed = _fixed_table(room, descriptor, yaw=yaw)
    layout = _solve(room, descriptor, fixed_items=[fixed])
    chairs = sorted(_chairs(layout), key=lambda c: c.seat_index)
    assert len(chairs) >= descriptor.geometry.min_seats
    for index, chair in enumerate(chairs):
        theta = math.radians(yaw + 360 * index / len(chairs))
        dx, dy = chair.x_mm - fixed.x_mm, chair.y_mm - fixed.y_mm
        assert math.atan2(dy, dx) == pytest.approx(math.atan2(math.sin(theta), math.cos(theta)))
        assert chair.orientation_deg == pytest.approx((yaw + 360 * index / len(chairs) + 180) % 360)
        # 桌沿至椅正面距离，不能超过明确允许的 tuck。
        actual_tuck = 700 - (math.hypot(dx, dy) - chair.depth_mm / 2)
        assert actual_tuck <= descriptor.geometry.tuck_mm + 1e-6
    _assert_geometry(room, layout, descriptor)
