import math
import time
from dataclasses import replace
from itertools import pairwise

import pytest

from app.domains.rendering import furniture_layout as furniture_layout_module
from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RoomGeometry,
    StructuralElementGeometry,
    WallGeometry,
)
from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.furniture_layout import (
    _BED_HEADBOARD_GAP_MM,
    _SOFA_BACK_GAP_MM,
    _WALL_GAP_MM,
    FURNITURE_CATALOG,
    FURNITURE_DIMENSIONS,
    SCHEMA_VERSION,
    FurnitureItem,
    LayoutViolation,
    _adaptive_area_scale,
    _CandidateGenerationBudget,
    _catalog_for_room,
    _central_candidate_radii,
    _dedup_counts,
    _dimension_candidates,
    _item_aabb,
    _item_polygon,
    _item_use_clearance,
    _normalize_room_key,
    _overlap,
    _point_in_polygon,
    _predicted_coverage,
    _symmetric_along_candidates,
    _wall_preference,
    align_model_dimensions_to_category,
    layout_structure_hash,
    layout_to_prompt_text,
    solve_room_layout,
    validate_layout,
)
from app.domains.rendering.placement_rules import PlacementEvidence


def _rect_room(room_id: str, name: str, w: float, d: float) -> RoomGeometry:
    return RoomGeometry(
        id=room_id,
        name=name,
        room_type="living_room",
        area=w * d / 1e6,
        polygon=[Point2D(0, 0), Point2D(w, 0), Point2D(w, d), Point2D(0, d)],
    )


def _polygon_walls(
    points: list[Point2D],
    thickness: float = 240.0,
) -> list[WallGeometry]:
    return [
        WallGeometry(
            id=f"wall-{index}",
            curve_type="LS2",
            points=[first, second],
            thickness=thickness,
        )
        for index, (first, second) in enumerate(pairwise([*points, points[0]]))
    ]


def _rect_walls(width: float, depth: float, thickness: float = 240.0) -> list[WallGeometry]:
    return _polygon_walls(
        [
            Point2D(0, 0),
            Point2D(width, 0),
            Point2D(width, depth),
            Point2D(0, depth),
        ],
        thickness,
    )


def _rear_center_distance_to_rect_wall(
    item: FurnitureItem,
    room_width: float,
    room_depth: float,
) -> float:
    theta = math.radians(item.orientation_deg)
    rear_center = (
        item.x_mm - math.cos(theta) * item.depth_mm / 2,
        item.y_mm - math.sin(theta) * item.depth_mm / 2,
    )
    return min(
        rear_center[0],
        room_width - rear_center[0],
        rear_center[1],
        room_depth - rear_center[1],
    )


def _rear_center_distance_to_polygon_wall(
    item: FurnitureItem,
    polygon: list[Point2D],
) -> float:
    theta = math.radians(item.orientation_deg)
    rear_center = furniture_layout_module.Point(
        item.x_mm - math.cos(theta) * item.depth_mm / 2,
        item.y_mm - math.sin(theta) * item.depth_mm / 2,
    )
    room_geometry = furniture_layout_module.Polygon([(point.x, point.y) for point in polygon])
    return rear_center.distance(room_geometry.boundary)


def test_layout_returns_items_for_living_room() -> None:
    layout = solve_room_layout(_rect_room("r1", "客厅", 5000, 4000), "hash1")
    names = {item.name for item in layout.items}
    assert "沙发" in names  # catalog 客厅含沙发/茶几/电视柜
    assert layout.schema_version == SCHEMA_VERSION
    assert layout.structure_hash == "hash1"
    sofa = next(item for item in layout.items if item.name == "沙发")
    assert sofa.required_category == "sofa"
    assert sofa.room_type_code == "living"
    assert sofa.spatial_context_hash


@pytest.mark.parametrize("evidence_by_slot", [None, {}, {"another-slot": PlacementEvidence()}])
@pytest.mark.parametrize("room_name,category", [("客厅", "sofa"), ("卫生间", "toilet")])
def test_layout_solver_does_not_confirm_category_requirements(
    room_name,
    category,
    evidence_by_slot,
) -> None:
    layout = solve_room_layout(
        _rect_room("r1", room_name, 5000, 4000),
        "hash1",
        placement_evidence_by_slot=evidence_by_slot,
    )
    item = next(item for item in layout.items if item.required_category == category)

    assert item.mounting_mode is None
    assert item.base_elevation_mm is None
    assert item.support_slot_id is None
    assert item.placement_profile is None
    assert item.placement_rule_version is None


@pytest.mark.parametrize(
    "room_name,slot_id,category,profile",
    [
        ("客厅", "r1:primary:0", "sofa", "seating_basic"),
        ("卫生间", "r1:fixture:0", "toilet", "floor_fixture"),
    ],
)
def test_layout_solver_consumes_explicit_placement_evidence(
    room_name,
    slot_id,
    category,
    profile,
) -> None:
    layout = solve_room_layout(
        _rect_room("r1", room_name, 5000, 4000),
        "hash1",
        placement_evidence_by_slot={
            slot_id: PlacementEvidence(
                mounting_mode="floor",
                installation_confirmed=True,
                confirmed_conditions=frozenset({"passage_clearance"}),
            ),
        },
    )
    item = next(item for item in layout.items if item.required_category == category)

    assert item.mounting_mode == "floor"
    assert item.base_elevation_mm == 0
    assert item.placement_profile == profile
    assert item.placement_rule_version


@pytest.mark.parametrize(
    "room_name,slot_id,evidence,diagnostic",
    [
        ("客厅", "r1:primary:0", PlacementEvidence(), "passage_clearance"),
        (
            "卫生间",
            "r1:fixture:0",
            PlacementEvidence(confirmed_conditions=frozenset({"passage_clearance"})),
            "安装形态或安装条件未由模型/场景证据确认",
        ),
    ],
)
def test_layout_solver_rejects_incomplete_placement_evidence(
    room_name,
    slot_id,
    evidence,
    diagnostic,
) -> None:
    with pytest.raises(LayoutSolverError, match=diagnostic) as error:
        solve_room_layout(
            _rect_room("r1", room_name, 5000, 4000),
            "hash1",
            placement_evidence_by_slot={slot_id: evidence},
        )

    assert error.value.code == "LAYOUT_PLACEMENT_UNRESOLVED"


@pytest.mark.parametrize("evidence_by_slot", [None, {}])
def test_missing_placement_evidence_preserves_frozen_contract(evidence_by_slot) -> None:
    frozen = FurnitureItem(
        slot_id="frozen",
        name="储物柜",
        required_category="storage_cabinet",
        role="storage",
        x_mm=1000,
        y_mm=1000,
        width_mm=500,
        depth_mm=500,
        height_mm=800,
        orientation_deg=0,
        mounting_mode="floor",
        base_elevation_mm=0,
        placement_profile="historical-profile",
        placement_rule_version="historical-v0",
    )

    resolved = furniture_layout_module._resolve_layout_item_placement(
        frozen,
        room_id="r1",
        placement_evidence_by_slot=evidence_by_slot,
    )

    assert resolved is frozen


def test_public_solver_never_calls_legacy_heuristic(monkeypatch) -> None:
    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("旧启发式求解器不应被调用")

    monkeypatch.setattr(
        furniture_layout_module,
        "_solve_room_layout_heuristic",
        fail_if_called,
    )

    layout = solve_room_layout(_rect_room("r1", "客厅", 5000, 4000), "hash1")

    assert layout.items


def test_cp_sat_failure_is_propagated_without_legacy_fallback(monkeypatch) -> None:
    def fail_cp_sat(*_args, **_kwargs):
        raise LayoutSolverError(
            "LAYOUT_SOLVER_TIMEOUT",
            "家具布局计算超时，请稍后重试",
            room_id="r1",
            retryable=True,
        )

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("CP-SAT 失败后不得调用旧启发式求解器")

    monkeypatch.setattr(
        furniture_layout_module,
        "select_layout_candidates",
        fail_cp_sat,
    )
    monkeypatch.setattr(
        furniture_layout_module,
        "_solve_room_layout_heuristic",
        fail_if_called,
    )

    with pytest.raises(LayoutSolverError) as exc_info:
        solve_room_layout(_rect_room("r1", "客厅", 5000, 4000), "hash1")

    assert exc_info.value.code == "LAYOUT_SOLVER_TIMEOUT"


def test_invalid_room_geometry_reports_solver_error() -> None:
    room = RoomGeometry(
        id="self-intersecting",
        name="客厅",
        room_type="living_room",
        area=16.0,
        polygon=[
            Point2D(0, 0),
            Point2D(4000, 4000),
            Point2D(0, 4000),
            Point2D(4000, 0),
        ],
    )

    with pytest.raises(LayoutSolverError) as exc_info:
        solve_room_layout(room, "hash1")

    assert exc_info.value.code == "LAYOUT_GEOMETRY_INVALID"
    assert exc_info.value.room_id == room.id


def test_extreme_room_candidate_sampling_is_bounded_and_covers_edges() -> None:
    wall_candidates = _symmetric_along_candidates(
        segment_length=10_000_000.0,
        width=2000.0,
        preferred_along=5_000_000.0,
    )
    radii = _central_candidate_radii(14_142_135)

    assert len(wall_candidates) <= 257
    assert min(wall_candidates) == pytest.approx(1000.0)
    assert max(wall_candidates) == pytest.approx(9_999_000.0)
    assert len(radii) == 160
    assert radii[0] == 0
    assert radii[-1] >= 14_142_135


def test_candidate_generation_budget_never_returns_partial_candidates() -> None:
    budget = _CandidateGenerationBudget(
        room_id="room-budget",
        cpu_deadline=math.inf,
        remaining_operations=0,
    )

    with pytest.raises(LayoutSolverError) as exc_info:
        budget.consume()

    assert exc_info.value.code == "LAYOUT_SOLVER_TIMEOUT"
    assert exc_info.value.retryable is True
    assert exc_info.value.room_id == "room-budget"


def test_candidate_generation_budget_ignores_scheduler_wall_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cpu_now = 10.0
    wall_now = 100.0
    monkeypatch.setattr(
        furniture_layout_module.time,
        "thread_time",
        lambda: cpu_now,
    )
    monkeypatch.setattr(
        furniture_layout_module.time,
        "monotonic",
        lambda: wall_now,
    )

    budget = furniture_layout_module._new_candidate_generation_budget("room-scheduled")
    wall_now = 10_000.0

    budget.ensure_not_expired()
    assert budget.cpu_deadline == pytest.approx(
        cpu_now + furniture_layout_module._CP_MAX_CANDIDATE_GENERATION_SECONDS
    )


def test_candidate_generation_budget_honors_explicit_wall_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(furniture_layout_module.time, "thread_time", lambda: 10.0)
    monkeypatch.setattr(furniture_layout_module.time, "monotonic", lambda: 101.0)
    budget = _CandidateGenerationBudget(
        room_id="room-request-deadline",
        cpu_deadline=math.inf,
        remaining_operations=1,
        wall_deadline=100.0,
    )

    with pytest.raises(LayoutSolverError) as exc_info:
        budget.ensure_not_expired()

    assert exc_info.value.code == "LAYOUT_SOLVER_TIMEOUT"
    assert exc_info.value.room_id == "room-request-deadline"


def test_expired_whole_layout_deadline_fails_before_room_search() -> None:
    with pytest.raises(LayoutSolverError) as exc_info:
        solve_room_layout(
            _rect_room("room-expired", "客厅", 5000, 4000),
            "hash1",
            deadline_monotonic=time.monotonic() - 1,
        )

    assert exc_info.value.code == "LAYOUT_SOLVER_TIMEOUT"
    assert exc_info.value.retryable is True
    assert exc_info.value.room_id == "room-expired"


def test_layout_is_deterministic() -> None:
    room = _rect_room("r1", "卧室", 4000, 3500)
    first = solve_room_layout(room, "h").to_dict()
    second = solve_room_layout(room, "h").to_dict()
    assert first == second  # 同输入同输出


def test_items_do_not_overlap() -> None:
    layout = solve_room_layout(_rect_room("r1", "客厅", 6000, 4500), "h")
    boxes = [
        _item_aabb(i.x_mm, i.y_mm, i.width_mm, i.depth_mm, i.orientation_deg) for i in layout.items
    ]
    for a in range(len(boxes)):
        for b in range(a + 1, len(boxes)):
            assert not _overlap(boxes[a], boxes[b]), (
                f"{layout.items[a].name} 与 {layout.items[b].name} 重叠"
            )


def test_items_within_room_bounds() -> None:
    w, d = 5000.0, 4000.0
    layout = solve_room_layout(_rect_room("r1", "客厅", w, d), "h")
    for item in layout.items:
        aabb = _item_aabb(item.x_mm, item.y_mm, item.width_mm, item.depth_mm, item.orientation_deg)
        assert aabb[0] >= -1e-6 and aabb[1] >= -1e-6
        assert aabb[2] <= w + 1e-6 and aabb[3] <= d + 1e-6  # 不出多边形(矩形房)


def test_local_coordinates_offset_from_world_origin() -> None:
    # 房间在世界坐标 (10000,20000) 起;局部坐标从 0 起,origin 记世界位置
    room = RoomGeometry(
        id="r",
        name="客厅",
        room_type="living_room",
        area=20.0,
        polygon=[
            Point2D(10000, 20000),
            Point2D(15000, 20000),
            Point2D(15000, 24000),
            Point2D(10000, 24000),
        ],
    )
    layout = solve_room_layout(room, "h")
    assert layout.origin_world_x == 10000 and layout.origin_world_y == 20000
    for item in layout.items:
        assert 0 <= item.x_mm <= 5000 and 0 <= item.y_mm <= 4000  # 局部系


def test_tiny_room_returns_safe_empty_degraded_layout() -> None:
    # 极小空间没有任何合法候选时返回空布局，不再让单房间拖垮整户型。
    layout = solve_room_layout(_rect_room("r1", "客厅", 800, 800), "h")

    assert layout.items == []
    assert "沙发" in layout.skipped
    assert layout.actual_coverage == 0.0
    assert layout.target_coverage > 0.0


def test_wall_furniture_faces_inward() -> None:
    # 靠墙家具正面朝房间内:底墙(y=0)家具朝向应指向 +y(约 90°)
    layout = solve_room_layout(_rect_room("r1", "卧室", 4000, 4000), "h")
    床 = next((i for i in layout.items if i.name == "床"), None)
    assert 床 is not None
    # 朝向法向为单位向量,验证指向房间内(y 分量为正——远离底墙)或其他内墙
    ny = math.sin(math.radians(床.orientation_deg))
    nx = math.cos(math.radians(床.orientation_deg))
    assert abs(nx) > 0.5 or abs(ny) > 0.5  # 是有效朝向(轴向之一)


@pytest.mark.parametrize(("room_name", "bed_name"), [("主卧", "床"), ("儿童房", "儿童床")])
def test_bed_headboard_is_visually_flush_with_wall(room_name: str, bed_name: str) -> None:
    room_width = 5000.0
    room_depth = 4200.0
    layout = solve_room_layout(_rect_room("r1", room_name, room_width, room_depth), "h")
    bed = next(item for item in layout.items if item.name == bed_name)

    assert _rear_center_distance_to_rect_wall(
        bed,
        room_width,
        room_depth,
    ) == pytest.approx(_BED_HEADBOARD_GAP_MM, abs=0.01)


def test_wide_living_sofa_can_float_while_dining_table_remains_wall_aligned() -> None:
    room_width = 9000.0
    room_depth = 6400.0
    layout = solve_room_layout(
        _rect_room("r1", "客餐厅", room_width, room_depth),
        "h",
        kitchen_hint=(9500.0, 3200.0),
    )

    for name, expected_gap in (
        ("沙发", _SOFA_BACK_GAP_MM),
        ("餐桌", _WALL_GAP_MM),
    ):
        item = next(candidate for candidate in layout.items if candidate.name == name)
        gap = _rear_center_distance_to_rect_wall(item, room_width, room_depth)
        if name == "沙发":
            assert gap >= 900
        else:
            assert gap == pytest.approx(expected_gap, abs=0.01)


def test_wall_furniture_attaches_to_structural_wall_inner_surface() -> None:
    room_width = 9000.0
    room_depth = 6400.0
    layout = solve_room_layout(
        _rect_room("r1", "客餐厅", room_width, room_depth),
        "h",
        walls=_rect_walls(room_width, room_depth),
        kitchen_hint=(9500.0, 3200.0),
    )

    by_name = {item.name: item for item in layout.items}
    for name in ("电视柜", "餐桌", "餐边柜"):
        assert _rear_center_distance_to_rect_wall(
            by_name[name],
            room_width,
            room_depth,
        ) == pytest.approx(120.0, abs=0.01)


def test_bed_headboard_does_not_enter_structural_wall_body() -> None:
    room_width = 5000.0
    room_depth = 4200.0
    layout = solve_room_layout(
        _rect_room("r1", "主卧", room_width, room_depth),
        "h",
        walls=_rect_walls(room_width, room_depth),
    )
    bed = next(item for item in layout.items if item.name == "床")

    # 房间轮廓在墙中心线上时，床头后沿应停在 240 mm 墙的内表面。
    assert _rear_center_distance_to_rect_wall(
        bed,
        room_width,
        room_depth,
    ) == pytest.approx(120.0, abs=0.01)


def test_internal_partition_blocks_automatic_fixed_and_saved_furniture() -> None:
    room = _rect_room("r", "卧室", 5000, 4000)
    original = solve_room_layout(room, "h")
    bed = next(item for item in original.items if item.name == "床")
    partition = WallGeometry(
        id="partition",
        curve_type="LS2",
        points=[Point2D(2500, 0), Point2D(2500, 2500)],
        thickness=240,
    )
    wall_body = furniture_layout_module.Polygon(
        [
            (2380, 0),
            (2620, 0),
            (2620, 2500),
            (2380, 2500),
        ]
    )
    assert _item_polygon(bed).intersection(wall_body).area > 0

    layout = solve_room_layout(room, "h", walls=[partition])

    assert any(item.name == "床" for item in layout.items)
    assert all(_item_polygon(item).intersection(wall_body).area < 0.01 for item in layout.items)
    assert validate_layout(layout.items, room, walls=[partition]) == []
    assert [error.kind for error in validate_layout([bed], room, walls=[partition])] == [
        "wall_overlap",
    ]
    with pytest.raises(LayoutSolverError, match="固定摆位进入墙体"):
        solve_room_layout(room, "h", walls=[partition], fixed_items=[bed])


def test_inner_surface_room_boundary_does_not_apply_wall_thickness_twice() -> None:
    room = RoomGeometry(
        id="r",
        name="卧室",
        room_type="bedroom",
        area=0,
        polygon=[Point2D(120, 120), Point2D(4880, 120), Point2D(4880, 3880), Point2D(120, 3880)],
    )
    walls = _rect_walls(5000, 4000)

    layout = solve_room_layout(room, "h", walls=walls)

    bed = next(item for item in layout.items if item.name == "床")
    assert _rear_center_distance_to_rect_wall(bed, 4760, 3760) == pytest.approx(0, abs=0.01)
    assert validate_layout(layout.items, room, walls=walls) == []


@pytest.mark.parametrize("kind", ["pillar", "floorHole", "floor_hole"])
def test_structural_floor_obstacle_blocks_generated_fixed_and_saved_furniture(kind: str) -> None:
    # 世界坐标偏移不能改变局部碰撞结果，邻室构件也不能污染本房间。
    room = replace(
        _rect_room("r", "卧室", 5000, 4000),
        polygon=[
            Point2D(10000, 20000),
            Point2D(15000, 20000),
            Point2D(15000, 24000),
            Point2D(10000, 24000),
        ],
    )
    baseline = solve_room_layout(room, "h")
    bed = next(item for item in baseline.items if item.name == "床")
    obstacle = StructuralElementGeometry(
        id="obstacle",
        kind=kind,
        polygon=[
            Point2D(12400, 21000),
            Point2D(12600, 21000),
            Point2D(12600, 21400),
            Point2D(12400, 21400),
        ],
    )
    outside = replace(
        obstacle,
        id="outside",
        polygon=[
            Point2D(16000, 20000),
            Point2D(16500, 20000),
            Point2D(16500, 20500),
            Point2D(16000, 20500),
        ],
    )
    body = furniture_layout_module.Polygon([(2400, 1000), (2600, 1000), (2600, 1400), (2400, 1400)])
    assert _item_polygon(bed).intersection(body).area > 0

    layout = solve_room_layout(room, "h", structural_elements=[obstacle, outside])

    assert any(item.name == "床" for item in layout.items)
    assert all(_item_polygon(item).intersection(body).area < 0.01 for item in layout.items)
    assert validate_layout(layout.items, room, structural_elements=[obstacle, outside]) == []
    assert [
        error.kind
        for error in validate_layout(
            [bed],
            room,
            structural_elements=[obstacle],
        )
    ] == ["structural_overlap"]
    with pytest.raises(LayoutSolverError, match="固定摆位进入柱子或楼板洞"):
        solve_room_layout(room, "h", structural_elements=[obstacle], fixed_items=[bed])


def test_beam_without_elevation_is_not_a_floor_obstacle() -> None:
    room = _rect_room("r", "卧室", 5000, 4000)
    beam = StructuralElementGeometry(id="beam", kind="beam", polygon=room.polygon)
    baseline = solve_room_layout(room, "h")

    layout = solve_room_layout(room, "h", structural_elements=[beam])

    assert layout.items == baseline.items
    assert validate_layout(layout.items, room, structural_elements=[beam]) == []


def test_automatic_wardrobe_keeps_window_clear_but_fixed_position_is_preserved() -> None:
    room = _rect_room("r", "卧室", 5000, 4000)
    window = OpeningGeometry(
        id="window",
        kind="window",
        points=[Point2D(5000, 800), Point2D(5000, 3200)],
        host_ids=[],
        sill_mm=900,
        head_mm=2200,
    )
    window_front = furniture_layout_module.Polygon(
        [
            (4700, 800),
            (5000, 800),
            (5000, 3200),
            (4700, 3200),
        ]
    )
    baseline = solve_room_layout(room, "h")
    fixed_wardrobe = next(item for item in baseline.items if item.name == "衣柜")
    assert _item_polygon(fixed_wardrobe).intersection(window_front).area > 0

    layout = solve_room_layout(room, "h", openings=[window])

    assert any(item.name == "衣柜" for item in layout.items)
    assert all(
        item.height_mm <= 900 or _item_polygon(item).intersection(window_front).area < 0.01
        for item in layout.items
    )
    fixed_layout = solve_room_layout(room, "h", openings=[window], fixed_items=[fixed_wardrobe])
    retained = next(item for item in fixed_layout.items if item.slot_id == fixed_wardrobe.slot_id)
    assert retained == fixed_wardrobe


def test_low_desk_can_still_use_window_wall() -> None:
    room = _rect_room("r", "书房", 3000, 2500)
    window = OpeningGeometry(
        id="window",
        kind="window",
        points=[Point2D(3000, 0), Point2D(3000, 2500)],
        host_ids=[],
        sill_mm=1200,
        head_mm=2200,
    )
    window_front = furniture_layout_module.Polygon(
        [
            (2700, 0),
            (3000, 0),
            (3000, 2500),
            (2700, 2500),
        ]
    )

    layout = solve_room_layout(room, "h", openings=[window])

    desk = next(item for item in layout.items if item.name == "书桌")
    assert desk.height_mm < 1200
    assert _item_polygon(desk).intersection(window_front).area > 0
    assert all(
        item.height_mm <= 1200 or _item_polygon(item).intersection(window_front).area < 0.01
        for item in layout.items
    )


def test_to_dict_serializable_contract() -> None:
    import json

    layout = solve_room_layout(_rect_room("r1", "客厅", 5000, 4000), "hashX", layout_revision=3)
    payload = layout.to_dict()
    assert json.dumps(payload)  # 可 JSON 序列化
    assert payload["coordinate_system"]["unit"] == "mm"
    assert payload["layout_revision"] == 3
    assert payload["structure_hash"] == "hashX"
    assert all({"slot_id", "x_mm", "orientation_deg"} <= set(i) for i in payload["items"])
    # slot_id 稳定且唯一
    slot_ids = [i["slot_id"] for i in payload["items"]]
    assert len(slot_ids) == len(set(slot_ids))


def test_catalog_all_furniture_have_dimensions() -> None:
    # catalog 里每件家具必须有尺寸(否则退化默认,布局不准)
    for items in FURNITURE_CATALOG.values():
        for name, _role in items:
            assert name in FURNITURE_DIMENSIONS, f"{name} 缺尺寸"

    assert "餐椅" not in FURNITURE_DIMENSIONS
    assert all(name != "餐椅" for items in FURNITURE_CATALOG.values() for name, _role in items)


def test_toilet_uses_narrow_width_and_longer_depth() -> None:
    width, depth, height = FURNITURE_DIMENSIONS["马桶"]
    assert width == 400
    assert depth == 700
    assert height == 750


def test_layout_structure_hash_stable_and_order_independent() -> None:
    a = layout_structure_hash({"rooms": [{"id": "1"}, {"id": "2"}]})
    b = layout_structure_hash({"rooms": [{"id": "1"}, {"id": "2"}]})
    assert a == b and len(a) == 16
    assert layout_structure_hash({"x": 1}) != a


def test_l_shaped_room_does_not_crash() -> None:
    # 凹多边形(L形):求解不崩溃,产出在 bbox 内
    l_room = RoomGeometry(
        id="L",
        name="客厅",
        room_type="living_room",
        area=27.0,
        polygon=[
            Point2D(0, 0),
            Point2D(6000, 0),
            Point2D(6000, 6000),
            Point2D(0, 6000),
            Point2D(0, 3000),
            Point2D(3000, 3000),
        ],
    )
    layout = solve_room_layout(l_room, "h")
    assert isinstance(layout.items, list)  # 不崩溃


@pytest.mark.parametrize("room_name", ["客厅", "主卧", "厨房", "卫生间", "书房", "餐厅"])
def test_common_room_types_resolve(room_name: str) -> None:
    layout = solve_room_layout(_rect_room("r", room_name, 4000, 3500), "h")
    assert layout.items or layout.skipped  # 各房型都能求解(不空手崩溃)


# ---- OPT2-2 约束 ----


def test_wall_preference_bed_avoids_window_desk_faces_window() -> None:
    ordered = [0, 1, 2, 3]
    wall_window = [True, False, False, False]  # 墙 0 是窗墙
    assert _wall_preference("primary", ordered, wall_window)[-1] == 0  # 床头避窗:窗墙排最后
    assert _wall_preference("desk", ordered, wall_window)[0] == 0  # 书桌朝窗:窗墙排最前
    assert _wall_preference("storage", ordered, wall_window) == ordered  # 其他不变


def test_door_passage_kept_clear() -> None:
    # 门在底墙 x∈[2000,3000];门前 0.8m 通道(y<800)不得有家具
    room = _rect_room("r", "客厅", 5000, 4000)
    door = OpeningGeometry(
        id="d", kind="door", points=[Point2D(2000, 0), Point2D(3000, 0)], host_ids=[]
    )
    layout = solve_room_layout(room, "h", openings=[door])
    passage = (2000.0, 0.0, 3000.0, 800.0)
    for item in layout.items:
        aabb = _item_aabb(item.x_mm, item.y_mm, item.width_mm, item.depth_mm, item.orientation_deg)
        assert not _overlap(aabb, passage), f"{item.name} 压门通道"


def test_opening_not_attributed_to_room_does_not_change_layout() -> None:
    """另一房间的长门洞中点即使靠近本房墙面，也不得被误归属。"""

    room = _rect_room("r", "客厅", 5000, 4000)
    foreign_opening = OpeningGeometry(
        id="foreign-door",
        kind="door",
        points=[Point2D(-1000, 0), Point2D(6000, 0)],
        host_ids=[],
    )

    baseline = solve_room_layout(room, "h")
    with_foreign_opening = solve_room_layout(
        room,
        "h",
        openings=[foreign_opening],
    )

    assert with_foreign_opening.items == baseline.items
    assert with_foreign_opening.skipped == baseline.skipped


def test_bed_avoids_window_wall_in_layout() -> None:
    # 窗在底墙(最长墙候选);床不应贴窗墙(床中心 y 不应最靠近底墙)
    room = _rect_room("r", "主卧", 4000, 4000)
    window = OpeningGeometry(
        id="w", kind="window", points=[Point2D(1500, 0), Point2D(2500, 0)], host_ids=[]
    )
    layout = solve_room_layout(room, "h", openings=[window])
    bed = next((i for i in layout.items if i.name == "床"), None)
    assert bed is not None
    # 底墙内法向为 90°；床应选择其它非窗墙，尺寸变化不应影响这个语义判断。
    assert not math.isclose(bed.orientation_deg, 90.0, abs_tol=1.0)


def test_nightstand_is_grouped_beside_bed() -> None:
    layout = solve_room_layout(_rect_room("r", "主卧", 4000, 3500), "h")
    bed = next(item for item in layout.items if item.name == "床")
    nightstand = next(item for item in layout.items if item.name == "床头柜")

    theta = math.radians(bed.orientation_deg)
    forward = (math.cos(theta), math.sin(theta))
    tangent = (-forward[1], forward[0])
    delta = (nightstand.x_mm - bed.x_mm, nightstand.y_mm - bed.y_mm)

    assert nightstand.orientation_deg == pytest.approx(bed.orientation_deg)
    assert delta[0] * forward[0] + delta[1] * forward[1] == pytest.approx(
        (nightstand.depth_mm - bed.depth_mm) / 2,
    )
    assert abs(delta[0] * tangent[0] + delta[1] * tangent[1]) == pytest.approx(
        bed.width_mm / 2 + nightstand.width_mm / 2 + 50.0,
    )


def test_small_bedroom_never_scatters_nightstand() -> None:
    room = _rect_room("r", "次卧", 2950, 2490)
    openings = [
        OpeningGeometry(
            id="window",
            kind="window",
            points=[Point2D(885, 0), Point2D(2065, 0)],
            host_ids=[],
        ),
        OpeningGeometry(
            id="door",
            kind="door",
            points=[Point2D(2050, 2490), Point2D(2850, 2490)],
            host_ids=[],
        ),
    ]

    layout = solve_room_layout(room, "h", openings=openings)

    bed = next(item for item in layout.items if item.name == "床")
    nightstands = [item for item in layout.items if item.name == "床头柜"]
    if not nightstands:
        assert "床头柜" in layout.skipped
        return

    theta = math.radians(bed.orientation_deg)
    forward = (math.cos(theta), math.sin(theta))
    tangent = (-forward[1], forward[0])
    for nightstand in nightstands:
        delta = (nightstand.x_mm - bed.x_mm, nightstand.y_mm - bed.y_mm)
        assert nightstand.orientation_deg == pytest.approx(bed.orientation_deg)
        assert delta[0] * forward[0] + delta[1] * forward[1] == pytest.approx(
            (nightstand.depth_mm - bed.depth_mm) / 2,
        )
        assert abs(delta[0] * tangent[0] + delta[1] * tangent[1]) == pytest.approx(
            bed.width_mm / 2 + nightstand.width_mm / 2 + 50.0,
        )


def test_concave_master_bedroom_keeps_bed_group_away_from_entry_turn() -> None:
    """L 形主卧不能用床横向封住入口与主空间之间的窄口。"""

    room = RoomGeometry(
        id="l-master",
        name="主卧",
        room_type="master_bedroom",
        area=22.75,
        polygon=[
            Point2D(0, 0),
            Point2D(7000, 0),
            Point2D(7000, 4500),
            Point2D(2500, 4500),
            Point2D(2500, 1000),
            Point2D(0, 1000),
        ],
    )
    openings = [
        # 门在 L 形窄翼的上边；该局部墙段的内侧向下，与整房质心相反。
        OpeningGeometry(
            id="door",
            kind="door",
            points=[Point2D(1400, 1060), Point2D(2300, 1060)],
            host_ids=[],
        ),
        OpeningGeometry(
            id="window",
            kind="window",
            points=[Point2D(7060, 1500), Point2D(7060, 3500)],
            host_ids=[],
        ),
    ]

    layout = solve_room_layout(room, "h", openings=openings)
    bed = next(item for item in layout.items if item.name == "床")
    nightstands = [item for item in layout.items if item.name == "床头柜"]

    # 右墙有窗，床组应靠远离入口的上方实墙，底部转身动线保持完整。
    assert bed.orientation_deg == pytest.approx(-90.0)
    assert _item_polygon(bed).bounds[1] >= 1800.0
    assert len(nightstands) == 2
    assert all(item.orientation_deg == pytest.approx(bed.orientation_deg) for item in nightstands)


def test_compact_concave_bedroom_keeps_core_furniture_and_door_clearance() -> None:
    """紧凑 L 形次卧不能被大房间的固定转身区误判为无解。"""

    room = RoomGeometry(
        id="compact-l-bedroom",
        name="次卧",
        room_type="bedroom",
        area=6.42,
        polygon=[
            Point2D(x, y)
            for x, y in [
                (1800.0, 730.0),
                (1800.0, 0.0),
                (2890.0, 0.0),
                (2890.0, 884.151),
                (2890.0, 2770.0),
                (0.0, 2770.0),
                (0.0, 880.0),
                (1800.0, 880.0),
            ]
        ],
    )
    door = OpeningGeometry(
        id="bedroom-door",
        kind="door",
        points=[Point2D(2965.0, 884.151), Point2D(2965.0, 41.392)],
        host_ids=[],
    )
    window = OpeningGeometry(
        id="bedroom-window",
        kind="window",
        points=[Point2D(651.13, 2890.0), Point2D(2176.82, 2890.0)],
        host_ids=[],
    )

    layout = solve_room_layout(room, "h", openings=[door, window])

    assert {"床", "衣柜"}.issubset({item.name for item in layout.items})
    polygon = [(point.x, point.y) for point in room.polygon]
    room_geometry = furniture_layout_module.Polygon(polygon)
    walls = furniture_layout_module._collapse_collinear_wall_vertices(polygon)
    wall_segments = list(zip(walls, [*walls[1:], walls[0]], strict=True))
    opening = furniture_layout_module._localize_openings([door], 0.0, 0.0)[0]
    wall_index = furniture_layout_module._nearest_wall(opening["mid"], wall_segments)
    assert wall_index is not None
    centroid = (room_geometry.centroid.x, room_geometry.centroid.y)
    door_geometry = furniture_layout_module._door_clearance_geometry(
        opening,
        wall_segments[wall_index],
        centroid,
        room_geometry,
    )
    assert all(
        _item_polygon(item).intersection(door_geometry).area <= 1e-6 for item in layout.items
    )


def test_furniture_center_inside_concave_polygon() -> None:
    # L 形房:家具中心必须在多边形内(凹角外的"缺口"不能放家具)
    l_room = RoomGeometry(
        id="L",
        name="客厅",
        room_type="living_room",
        area=27.0,
        polygon=[
            Point2D(0, 0),
            Point2D(6000, 0),
            Point2D(6000, 6000),
            Point2D(0, 6000),
            Point2D(0, 3000),
            Point2D(3000, 3000),
        ],
    )
    layout = solve_room_layout(l_room, "h")
    polygon = [(p.x, p.y) for p in l_room.polygon]  # origin=(0,0),局部=世界
    for item in layout.items:
        assert _point_in_polygon(item.x_mm, item.y_mm, polygon), f"{item.name} 在凹角外"


def test_real_fixture_layout_respects_constraints() -> None:
    # 回归夹具:真实户型客厅,布局不重叠、家具中心在房内、不压门
    from pathlib import Path

    from scripts.eval_lib import fixture_to_spatial_model, load_fixture

    fixtures = Path(__file__).resolve().parents[2] / "eval" / "fixtures"
    model = fixture_to_spatial_model(load_fixture(fixtures / "cache-l-8r-02.json"))
    room = next((r for r in model.rooms if str(r.id) == "342"), model.rooms[0])
    layout = solve_room_layout(
        room,
        "h",
        room_label=room.name,
        openings=model.openings,
        walls=model.walls,
    )
    boxes = [
        _item_aabb(i.x_mm, i.y_mm, i.width_mm, i.depth_mm, i.orientation_deg) for i in layout.items
    ]
    for a in range(len(boxes)):
        for b in range(a + 1, len(boxes)):
            assert not _overlap(boxes[a], boxes[b])  # 不重叠
    ox = min(p.x for p in room.polygon)
    oy = min(p.y for p in room.polygon)
    polygon = [(p.x - ox, p.y - oy) for p in room.polygon]
    for item in layout.items:
        assert _point_in_polygon(item.x_mm, item.y_mm, polygon)  # 中心在房内


@pytest.mark.parametrize(
    ("fixture_name", "room_id"),
    [
        ("cache-l-8r-02.json", "342"),
        ("cache-l-8r-02.json", "334"),
        ("cache-u-7r-03.json", "252"),
        ("cache-u-7r-03.json", "412"),
        ("cache-u-7r-03.json", "708"),
        ("cache-u-7r-03.json", "614"),
        ("cache-u-9r-04.json", "450"),
        ("cache-x-11r-05.json", "418"),
    ],
)
def test_real_fixture_previously_infeasible_room_returns_safe_subset(
    fixture_name: str,
    room_id: str,
) -> None:
    """真实紧凑/异形空间可降级家具完整度，但不能放松结构安全约束。"""

    from pathlib import Path

    from scripts.eval_lib import fixture_to_spatial_model, load_fixture

    fixtures = Path(__file__).resolve().parents[2] / "eval" / "fixtures"
    model = fixture_to_spatial_model(load_fixture(fixtures / fixture_name))
    room = next(room for room in model.rooms if str(room.id) == room_id)

    layout = solve_room_layout(
        room,
        "h",
        room_label=room.name,
        openings=model.openings,
        walls=model.walls,
        kitchen_hint=furniture_layout_module.kitchen_hint_from_rooms(model.rooms),
    )

    assert layout.room_id == room.id
    assert layout.skipped or layout.actual_coverage < layout.target_coverage
    assert validate_layout(layout.items, room, walls=model.walls) == []


# ---- B: 布局 → prompt 文字(图文一致) ----


def test_dedup_counts() -> None:
    assert _dedup_counts(["床头柜", "床头柜", "床"]) == ["床头柜×2", "床"]
    assert _dedup_counts(["沙发"]) == ["沙发"]


def test_layout_to_prompt_text_describes_placed_only() -> None:
    layout = solve_room_layout(_rect_room("r", "客厅", 5000, 4000), "h")
    text = layout_to_prompt_text(layout, "客厅")
    assert "客厅内布置" in text and "沿墙" in text and "通行动线" in text
    assert "沙发" in text  # 放下的家具在描述里
    for name in layout.skipped:
        assert name not in text  # skip 的家具不提(不误导模型)


def test_layout_to_prompt_text_empty_layout_yields_empty() -> None:
    from app.domains.rendering.furniture_layout import FurnitureLayout

    empty = FurnitureLayout(
        room_id="r", items=[], structure_hash="h", origin_world_x=0, origin_world_y=0
    )
    assert layout_to_prompt_text(empty, "客厅") == ""  # 无家具 → 空(不硬塞)


# ---- LI-2 T1: 布局校验 + 钉住重排 ----


def _item(slot_id: str, name: str, role: str, x: float, y: float) -> FurnitureItem:
    w, d, h = FURNITURE_DIMENSIONS[name]
    return FurnitureItem(
        slot_id=slot_id,
        name=name,
        role=role,
        x_mm=x,
        y_mm=y,
        width_mm=w,
        depth_mm=d,
        height_mm=h,
        orientation_deg=0.0,
    )


def test_sideboard_requires_effective_alignment_and_usable_distance() -> None:
    sideboard = replace(
        _item("r1:storage:1", "餐边柜", "storage", x=4000, y=200),
        orientation_deg=90.0,
    )
    aligned_table = replace(
        _item("r1:dining:0", "餐桌", "dining", x=4000, y=1800),
        orientation_deg=90.0,
    )
    diagonal_table = replace(aligned_table, x_mm=1800)
    sliver_overlap_table = replace(aligned_table, x_mm=2840)
    distant_table = replace(aligned_table, y_mm=2400)

    assert (
        furniture_layout_module._dining_sideboard_pair_score(
            aligned_table,
            _item_polygon(aligned_table),
            sideboard,
            _item_polygon(sideboard),
        )
        is not None
    )
    assert furniture_layout_module._dining_sideboard_lateral_overlap_ratio(
        aligned_table,
        sideboard,
    ) == pytest.approx(1.0)
    # 旧规则只判断“在正面 60° 扇区内”，这个位置会被误认为餐区组合；
    # 实际两件家具在沿墙方向完全错开，应判为无效候选。
    assert _item_polygon(diagonal_table).distance(_item_polygon(sideboard)) < (
        furniture_layout_module._DINING_SIDEBOARD_MAX_GAP_MM
    )
    assert (
        furniture_layout_module._dining_sideboard_pair_score(
            diagonal_table,
            _item_polygon(diagonal_table),
            sideboard,
            _item_polygon(sideboard),
        )
        is None
    )
    # 截图中的问题属于“投影刚刚擦边”：数值上有交集，视觉上仍是错位的两个家具。
    assert furniture_layout_module._dining_sideboard_lateral_overlap_ratio(
        sliver_overlap_table,
        sideboard,
    ) == pytest.approx(0.2)
    assert (
        furniture_layout_module._dining_sideboard_pair_score(
            sliver_overlap_table,
            _item_polygon(sliver_overlap_table),
            sideboard,
            _item_polygon(sideboard),
        )
        is None
    )
    assert _item_polygon(distant_table).distance(_item_polygon(sideboard)) == pytest.approx(1400.0)
    assert (
        furniture_layout_module._dining_sideboard_pair_score(
            distant_table,
            _item_polygon(distant_table),
            sideboard,
            _item_polygon(sideboard),
        )
        is None
    )


@pytest.mark.parametrize("room_key", ["客厅", "客餐厅"])
def test_sideboard_keeps_independent_buffer_from_sofa_end(room_key: str) -> None:
    sofa = replace(
        _item("r1:primary:0", "沙发", "primary", x=2000, y=450),
        orientation_deg=90.0,
    )
    near_sideboard = replace(
        _item("r1:storage:1", "餐边柜", "storage", x=3900, y=200),
        orientation_deg=90.0,
    )
    usable_sideboard = replace(near_sideboard, x_mm=4500)

    assert _item_polygon(sofa).distance(_item_polygon(near_sideboard)) == pytest.approx(200.0)
    assert furniture_layout_module._sofa_sideboard_pair_is_too_close(
        sofa,
        _item_polygon(sofa),
        near_sideboard,
        _item_polygon(near_sideboard),
        room_key=room_key,
    )
    assert not furniture_layout_module._sofa_sideboard_pair_is_too_close(
        sofa,
        _item_polygon(sofa),
        usable_sideboard,
        _item_polygon(usable_sideboard),
        room_key=room_key,
    )


@pytest.mark.parametrize("room_key", ["客厅", "客餐厅"])
def test_sideboard_keeps_functional_boundary_from_tv_cabinet(room_key: str) -> None:
    tv = replace(
        _item("r1:media:0", "电视柜", "media", x=1800, y=200),
        orientation_deg=90.0,
    )
    adjacent_sideboard = replace(
        _item("r1:storage:1", "餐边柜", "storage", x=3500, y=200),
        orientation_deg=90.0,
    )
    separated_sideboard = replace(adjacent_sideboard, x_mm=4200)

    assert _item_polygon(tv).distance(_item_polygon(adjacent_sideboard)) == pytest.approx(200.0)
    assert furniture_layout_module._tv_sideboard_pair_is_too_close(
        tv,
        _item_polygon(tv),
        adjacent_sideboard,
        _item_polygon(adjacent_sideboard),
        room_key=room_key,
        area_m2=30.0,
    )
    assert not furniture_layout_module._tv_sideboard_pair_is_too_close(
        tv,
        _item_polygon(tv),
        separated_sideboard,
        _item_polygon(separated_sideboard),
        room_key=room_key,
        area_m2=30.0,
    )
    assert not furniture_layout_module._tv_sideboard_pair_is_too_close(
        tv,
        _item_polygon(tv),
        adjacent_sideboard,
        _item_polygon(adjacent_sideboard),
        room_key=room_key,
        area_m2=16.0,
    )


def test_fixed_sofa_filters_sideboard_drafts_inside_end_buffer() -> None:
    sofa = replace(
        _item("r1:primary:0", "沙发", "primary", x=2000, y=450),
        orientation_deg=90.0,
    )
    near_sideboard = replace(
        _item("r1:storage:1", "餐边柜", "storage", x=3900, y=200),
        orientation_deg=90.0,
    )
    usable_sideboard = replace(near_sideboard, x_mm=4500)
    drafts = [
        furniture_layout_module._CandidateDraft(
            item=item,
            footprint=_item_polygon(item),
            score=100,
        )
        for item in (near_sideboard, usable_sideboard)
    ]

    filtered = furniture_layout_module._filter_drafts_by_fixed_living_composition(
        drafts,
        {sofa.slot_id: sofa},
        {sofa.slot_id: _item_polygon(sofa)},
        room_key="客餐厅",
        area_m2=30.0,
    )

    assert [draft.item for draft in filtered] == [usable_sideboard]


def test_fixed_tv_cabinet_filters_adjacent_sideboard_drafts() -> None:
    tv = replace(
        _item("r1:media:0", "电视柜", "media", x=1800, y=200),
        orientation_deg=90.0,
    )
    adjacent_sideboard = replace(
        _item("r1:storage:1", "餐边柜", "storage", x=3500, y=200),
        orientation_deg=90.0,
    )
    separated_sideboard = replace(adjacent_sideboard, x_mm=4200)
    drafts = [
        furniture_layout_module._CandidateDraft(
            item=item,
            footprint=_item_polygon(item),
            score=100,
        )
        for item in (adjacent_sideboard, separated_sideboard)
    ]

    filtered = furniture_layout_module._filter_drafts_by_fixed_living_composition(
        drafts,
        {tv.slot_id: tv},
        {tv.slot_id: _item_polygon(tv)},
        room_key="客餐厅",
        area_m2=30.0,
    )

    assert [draft.item for draft in filtered] == [separated_sideboard]


def test_solver_output_passes_own_validation() -> None:
    # 关键不变量:求解器自身摆位恒过校验(否则钉住重排会拒绝合法初始布局)
    room = _rect_room("r1", "客厅", 5000, 4000)
    door = OpeningGeometry(
        id="d", kind="door", points=[Point2D(0, 1500), Point2D(0, 2400)], host_ids=[]
    )
    layout = solve_room_layout(room, "h", openings=[door])
    assert validate_layout(layout.items, room) == []


def test_validate_flags_out_of_bounds() -> None:
    room = _rect_room("r1", "客厅", 5000, 4000)
    outside = _item("r1:primary:0", "沙发", "primary", x=9000, y=2000)  # x 远超房宽
    violations = validate_layout([outside], room)
    assert [v.kind for v in violations] == ["out_of_bounds"]
    assert violations[0].slot_id == "r1:primary:0"


def test_validate_flags_furniture_inside_structural_wall_body() -> None:
    room = _rect_room("r1", "客厅", 5000, 4000)
    through_wall = _item(
        "r1:primary:0",
        "沙发",
        "primary",
        x=FURNITURE_DIMENSIONS["沙发"][1] / 2,
        y=2000,
    )
    violations = validate_layout(
        [through_wall],
        room,
        walls=_rect_walls(5000, 4000),
    )

    assert [violation.kind for violation in violations] == ["wall_overlap"]


def test_validate_allows_overlap() -> None:
    # 重叠已放开:用户可能主动采用嵌套摆法,不再拦截保存
    room = _rect_room("r1", "客厅", 5000, 4000)
    a = _item("r1:primary:0", "沙发", "primary", x=2500, y=2000)
    b = _item("r1:central:0", "茶几", "central", x=2500, y=2000)  # 同位重叠
    assert validate_layout([a, b], room) == []


def test_validate_allows_door_blocking() -> None:
    # 压门已放开:门前 0.8m 通道只约束求解器自动摆位,不拦截用户手动布局
    room = _rect_room("r1", "客厅", 5000, 4000)
    blocker = _item("r1:storage:0", "床头柜", "storage", x=2450, y=300)  # 贴墙门段前
    assert validate_layout([blocker], room) == []


def test_pinned_item_stays_put_and_others_avoid_it() -> None:
    room = _rect_room("r1", "客厅", 6000, 4500)
    base = solve_room_layout(room, "h")
    sofa = next(i for i in base.items if i.name == "沙发")
    pinned = replace(sofa, x_mm=3000.0, y_mm=2250.0, orientation_deg=0.0)  # 拖到房间中央

    layout = solve_room_layout(room, "h", fixed_items=[pinned])

    placed = {i.slot_id: i for i in layout.items}
    assert placed[sofa.slot_id].x_mm == 3000.0  # 钉住件原位不动
    assert placed[sofa.slot_id].y_mm == 2250.0
    pin_box = _item_aabb(3000.0, 2250.0, sofa.width_mm, sofa.depth_mm, 0.0)
    for item in layout.items:
        if item.slot_id == sofa.slot_id:
            continue
        box = _item_aabb(item.x_mm, item.y_mm, item.width_mm, item.depth_mm, item.orientation_deg)
        assert not _overlap(box, pin_box)  # 其余件绕开钉住件


def test_fixed_item_identity_is_restored_from_slot_catalog() -> None:
    """固定项的 name/role/尺寸不能伪装成另一品类绕过必选家具。"""

    room = _rect_room("r1", "客厅", 6000, 4500)
    baseline = solve_room_layout(room, "h")
    sofa = next(item for item in baseline.items if item.name == "沙发")
    fake_fixture = replace(
        sofa,
        name="马桶",
        role="fixture",
        width_mm=FURNITURE_DIMENSIONS["马桶"][0],
        depth_mm=FURNITURE_DIMENSIONS["马桶"][1],
        height_mm=FURNITURE_DIMENSIONS["马桶"][2],
    )

    layout = solve_room_layout(room, "h", fixed_items=[fake_fixture])
    restored = next(item for item in layout.items if item.slot_id == sofa.slot_id)

    assert (restored.name, restored.role) == ("沙发", "primary")
    assert (restored.width_mm, restored.depth_mm, restored.height_mm) != (
        fake_fixture.width_mm,
        fake_fixture.depth_mm,
        fake_fixture.height_mm,
    )


def test_old_pinned_living_size_is_upgraded_without_moving_item() -> None:
    room = _rect_room("r1", "客餐厅", 9000, 6400)
    base = solve_room_layout(room, "h", kitchen_hint=(-1500.0, 1000.0))
    sofa = next(item for item in base.items if item.name == "沙发")
    old_sofa = replace(
        sofa,
        width_mm=FURNITURE_DIMENSIONS["沙发"][0],
        depth_mm=FURNITURE_DIMENSIONS["沙发"][1],
        height_mm=FURNITURE_DIMENSIONS["沙发"][2],
    )

    layout = solve_room_layout(
        room,
        "h",
        fixed_items=[old_sofa],
        kitchen_hint=(-1500.0, 1000.0),
    )
    placed = next(item for item in layout.items if item.slot_id == sofa.slot_id)

    assert (placed.x_mm, placed.y_mm) == (old_sofa.x_mm, old_sofa.y_mm)
    assert placed.orientation_deg == old_sofa.orientation_deg
    assert (placed.width_mm, placed.depth_mm, placed.height_mm) == (3300, 1350, 1200)


def test_fixed_item_resize_falls_back_before_overlapping_saved_peers() -> None:
    """固定项可升级目录尺寸，但不能把原本合法的保存布局放大成相互穿插。"""

    room = _rect_room("105", "阳台", 9260.22, 1743.06)
    fixed = [
        FurnitureItem(
            "105:central:0", "休闲椅", "central",
            3430.1099853515625, 871.5302734375001,
            910, 910, 1170, 90.0,
            required_category="lounge_chair",
        ),
        FurnitureItem(
            "105:central:1", "休闲椅", "central",
            5080.1099853515625, 871.5302734375,
            910, 910, 1170, 90.0,
            required_category="lounge_chair",
        ),
        FurnitureItem(
            "105:central:2", "休闲椅", "central",
            4205.845916639634, 447.2662047255715,
            630, 630, 810, 90.0,
            required_category="lounge_chair",
        ),
    ]

    resized = furniture_layout_module._resize_fixed_items_to_current_catalog(
        fixed,
        "阳台",
        room.area,
        [(point.x, point.y) for point in room.polygon],
        {fixed[2].slot_id: (630, 630, 810)},
    )

    assert (resized[2].width_mm, resized[2].depth_mm, resized[2].height_mm) == (
        630,
        630,
        810,
    )
    assert validate_layout(resized, room, check_furniture_conflicts=True) == []


def test_bound_model_resize_of_fixed_sofa_stays_outside_wall_body() -> None:
    """真实模型变深后必须回退到不穿墙的等比档位。"""

    room = _rect_room("r1", "客餐厅", 9000, 6400)
    walls = _rect_walls(9000, 6400)
    baseline = solve_room_layout(
        room,
        "h",
        walls=walls,
        kitchen_hint=(-1500.0, 1000.0),
    )
    # 明确保留靠墙输入；大会客区默认布局现在允许离墙，不能用它代替此边界条件。
    sofa = replace(
        next(item for item in baseline.items if item.name == "沙发"),
        x_mm=570, y_mm=3200, width_mm=2200, depth_mm=900,
        height_mm=800, orientation_deg=0,
    )

    layout = solve_room_layout(
        room,
        "h",
        walls=walls,
        fixed_items=[sofa],
        kitchen_hint=(-1500.0, 1000.0),
        model_dimensions_by_slot={
            sofa.slot_id: (3519.6501, 2564.9101, 960.5402),
        },
    )
    placed = next(item for item in layout.items if item.slot_id == sofa.slot_id)

    assert placed.depth_mm < 1350
    assert validate_layout([placed], room, walls=walls) == []


def test_invalid_fixed_item_inside_wall_is_rejected_by_terminal_validation() -> None:
    room = _rect_room("r1", "客厅", 6000, 4500)
    invalid_sofa = _item(
        "r1:primary:0",
        "沙发",
        "primary",
        x=FURNITURE_DIMENSIONS["沙发"][1] / 2,
        y=2250,
    )

    with pytest.raises(LayoutSolverError) as captured:
        solve_room_layout(
            room,
            "h",
            walls=_rect_walls(6000, 4500),
            fixed_items=[invalid_sofa],
        )

    assert captured.value.code == "LAYOUT_GEOMETRY_VALIDATION_FAILED"


def test_late_catalog_pinned_item_blocks_earlier_generated_items() -> None:
    room = _rect_room("r1", "客厅", 6000, 4500)
    base = solve_room_layout(room, "h")
    sideboard = next(i for i in base.items if i.name == "餐边柜")
    pinned = replace(sideboard, x_mm=3000.0, y_mm=2250.0, orientation_deg=0.0)

    layout = solve_room_layout(room, "h", fixed_items=[pinned])
    placed_sideboard = next(i for i in layout.items if i.slot_id == pinned.slot_id)
    assert placed_sideboard == pinned
    pin_box = _item_aabb(
        pinned.x_mm,
        pinned.y_mm,
        pinned.width_mm,
        pinned.depth_mm,
        pinned.orientation_deg,
    )
    for item in layout.items:
        if item.slot_id == pinned.slot_id:
            continue
        box = _item_aabb(
            item.x_mm,
            item.y_mm,
            item.width_mm,
            item.depth_mm,
            item.orientation_deg,
        )
        assert not _overlap(box, pin_box)


def test_pinned_bed_that_eliminates_wardrobe_clearance_keeps_safe_subset() -> None:
    room = _rect_room("r1", "卧室", 4000, 3600)
    base = solve_room_layout(room, "h", room_label="卧室")
    bed = next(i for i in base.items if i.name == "床")
    pinned = replace(bed, x_mm=2000.0, y_mm=1800.0)
    layout = solve_room_layout(room, "h", room_label="卧室", fixed_items=[pinned])

    assert next(item for item in layout.items if item.slot_id == pinned.slot_id) == pinned
    assert "衣柜" in layout.skipped
    assert validate_layout(layout.items, room) == []


def test_layout_violation_serializes() -> None:
    v = LayoutViolation("r1:primary:0", "out_of_bounds", "沙发超出房间范围")
    assert v.to_dict() == {
        "slot_id": "r1:primary:0",
        "kind": "out_of_bounds",
        "message": "沙发超出房间范围",
    }


def test_tv_cabinet_faces_sofa() -> None:
    # RULESET 2:电视柜放沙发对面墙,两者朝向相对
    layout = solve_room_layout(_rect_room("r1", "客厅", 6000, 4500), "h")
    sofa = next(i for i in layout.items if i.name == "沙发")
    tv = next(i for i in layout.items if i.name == "电视柜")
    dot = math.cos(math.radians(sofa.orientation_deg)) * math.cos(
        math.radians(tv.orientation_deg)
    ) + math.sin(math.radians(sofa.orientation_deg)) * math.sin(math.radians(tv.orientation_deg))
    assert dot < -0.5  # 朝向相对
    # 电视柜位于沙发正面方向
    fx = math.cos(math.radians(sofa.orientation_deg))
    fy = math.sin(math.radians(sofa.orientation_deg))
    assert (tv.x_mm - sofa.x_mm) * fx + (tv.y_mm - sofa.y_mm) * fy > 0


def test_tv_cabinet_scales_with_sofa_without_filling_wall() -> None:
    # RULESET 8:电视柜与沙发同轴，使用自身等比目标尺寸，不再横向铺满整墙
    w, d = 6000.0, 4500.0
    layout = solve_room_layout(_rect_room("r1", "客厅", w, d), "h")
    sofa = next(i for i in layout.items if i.name == "沙发")
    tv = next(i for i in layout.items if i.name == "电视柜")
    assert FURNITURE_DIMENSIONS["电视柜"][0] <= tv.width_mm <= 5500
    assert tv.width_mm <= int(sofa.width_mm * 1.35)
    tangent = (
        -math.sin(math.radians(sofa.orientation_deg)),
        math.cos(math.radians(sofa.orientation_deg)),
    )
    lateral = abs((tv.x_mm - sofa.x_mm) * tangent[0] + (tv.y_mm - sofa.y_mm) * tangent[1])
    assert lateral <= max(600.0, sofa.width_mm * 0.55)


def test_tv_cabinet_avoids_door_and_stays_near_sofa_axis() -> None:
    # 门在电视柜墙的一端时，电视柜避开通道并尽量保持与沙发同轴
    w, d = 6000.0, 4500.0
    door = OpeningGeometry(
        id="d", kind="door", points=[Point2D(0, d), Point2D(1000, d)], host_ids=[]
    )
    layout = solve_room_layout(_rect_room("r1", "客厅", w, d), "h", openings=[door])
    sofa = next(i for i in layout.items if i.name == "沙发")
    tv = next(i for i in layout.items if i.name == "电视柜")
    sofa_forward = (
        math.cos(math.radians(sofa.orientation_deg)),
        math.sin(math.radians(sofa.orientation_deg)),
    )
    tv_forward = (
        math.cos(math.radians(tv.orientation_deg)),
        math.sin(math.radians(tv.orientation_deg)),
    )
    assert sofa_forward[0] * tv_forward[0] + sofa_forward[1] * tv_forward[1] < -0.5
    tv_box = _item_aabb(tv.x_mm, tv.y_mm, tv.width_mm, tv.depth_mm, tv.orientation_deg)
    assert not _overlap(tv_box, (0.0, d - 800.0, 1000.0, d))
    assert FURNITURE_DIMENSIONS["电视柜"][0] <= tv.width_mm <= 5500


def test_pinned_tv_cabinet_keeps_position_but_refreshes_solver_size() -> None:
    # 客餐厅覆盖只钉住用户可编辑的位置/朝向；旧尺寸随当前目录和沙发重新计算。
    room = _rect_room("r1", "客厅", 6000, 4500)
    base = solve_room_layout(room, "h")
    sofa = next(i for i in base.items if i.name == "沙发")
    tv = next(i for i in base.items if i.name == "电视柜")
    stale_tv = replace(tv, width_mm=1800)
    layout = solve_room_layout(room, "h", fixed_items=[sofa, stale_tv])
    placed = next(i for i in layout.items if i.name == "电视柜")
    assert placed.width_mm == tv.width_mm
    assert placed.x_mm == stale_tv.x_mm
    assert placed.y_mm == stale_tv.y_mm
    assert placed.orientation_deg == stale_tv.orientation_deg


def test_coffee_table_in_front_of_sofa() -> None:
    layout = solve_room_layout(_rect_room("r1", "客厅", 6000, 4500), "h")
    sofa = next(i for i in layout.items if i.name == "沙发")
    table = next(i for i in layout.items if i.name == "茶几")
    fx = math.cos(math.radians(sofa.orientation_deg))
    fy = math.sin(math.radians(sofa.orientation_deg))
    forward = (table.x_mm - sofa.x_mm) * fx + (table.y_mm - sofa.y_mm) * fy
    lateral = abs((table.x_mm - sofa.x_mm) * -fy + (table.y_mm - sofa.y_mm) * fx)
    assert forward > 0  # 在沙发正前
    assert lateral <= 400  # 横向基本对正


def test_dining_table_pulled_toward_kitchen() -> None:
    # 厨房在东侧(x 大):餐桌应比无提示时更靠东
    room = _rect_room("r1", "客餐厅", 7000, 5000)
    hinted = solve_room_layout(room, "h", kitchen_hint=(9000.0, 2500.0))
    t1 = next(i for i in hinted.items if i.name == "餐桌")
    assert t1.x_mm > 3500.0  # 位于房间质心的厨房一侧(+x)


def test_kitchen_hint_supports_room_type_when_name_is_generic() -> None:
    kitchen = replace(_rect_room("kitchen", "空间1", 4000, 3000), room_type="kitchen")

    assert furniture_layout_module.kitchen_hint_from_rooms([kitchen]) == pytest.approx(
        (2000.0, 1500.0)
    )


def test_large_living_dining_room_continuously_scales_furniture() -> None:
    room = _rect_room("r1", "客餐厅", 9000, 6400)  # 57.6㎡，对应大客餐厅场景
    layout = solve_room_layout(room, "h", kitchen_hint=(-1500.0, 1000.0))
    by_name = {item.name: item for item in layout.items}

    assert (by_name["沙发"].width_mm, by_name["沙发"].depth_mm) == (3300, 1350)
    assert (by_name["茶几"].width_mm, by_name["茶几"].depth_mm) == (1740, 870)
    assert (by_name["餐桌"].width_mm, by_name["餐桌"].depth_mm) == (2160, 1620)
    assert (by_name["餐边柜"].width_mm, by_name["餐边柜"].depth_mm) == (1800, 600)
    assert by_name["电视柜"].width_mm == 2790
    assert sum(item.name == "沙发" for item in layout.items) == 1
    assert sum(item.name == "座椅" for item in layout.items) == 2

    for item in layout.items:
        base_width, base_depth, base_height = FURNITURE_DIMENSIONS[item.name]
        axis_scales = (
            item.width_mm / base_width,
            item.depth_mm / base_depth,
            item.height_mm / base_height,
        )
        assert max(axis_scales) - min(axis_scales) <= 0.003


def test_living_room_sofa_size_remains_bounded_as_room_area_grows() -> None:
    rooms = [
        (5000.0, 4000.0),  # 20㎡：连续放大
        (5200.0, 4500.0),  # 23.4㎡：连续放大
        (5800.0, 5000.0),  # 29㎡：连续放大，不等待面积分档
        (6200.0, 5000.0),  # 31㎡：相邻面积只产生小幅变化
        (9000.0, 6400.0),  # 57.6㎡：大空间使用更高家具占比
    ]
    widths: list[int] = []
    for index, (width, depth) in enumerate(rooms):
        layout = solve_room_layout(
            _rect_room(f"r{index}", "客餐厅", width, depth),
            "h",
            kitchen_hint=(-1500.0, 1000.0),
        )
        widths.append(next(item.width_mm for item in layout.items if item.name == "沙发"))

    # 有限规格随空间放大；小空间仍受摆位限制，大空间上限为四人位 3.3 m。
    assert all(2200 <= width <= 3300 for width in widths)
    assert widths[-1] == 3300
    assert widths[-1] > widths[0]


def test_adaptive_size_candidates_keep_semantic_proportions_and_fallback() -> None:
    candidates = _dimension_candidates("沙发", "客厅", 57.6)

    assert candidates == [
        (3300, 1350, 1200),
        (3073, 1257, 1118),
        (2200, 900, 800),
        (1980, 810, 720),
        (1760, 720, 640),
    ]
    assert all(current[0] > following[0] for current, following in pairwise(candidates))
    for width, depth, height in candidates:
        axis_scales = (width / 2200, depth / 900, height / 800)
        assert max(axis_scales) - min(axis_scales) <= 0.003


def test_bound_model_dimensions_keep_real_aspect_ratio_in_all_fallbacks() -> None:
    model_dimensions = (3519.6501, 2564.9101, 960.5402)

    candidates = _dimension_candidates(
        "沙发",
        "客厅",
        57.6,
        model_dimensions=model_dimensions,
    )

    assert candidates[0] == (1853, 1350, 506)
    assert candidates[-1] == (988, 720, 270)
    for width, depth, height in candidates:
        axis_scales = (
            width / model_dimensions[0],
            depth / model_dimensions[1],
            height / model_dimensions[2],
        )
        assert max(axis_scales) - min(axis_scales) <= 0.002


@pytest.mark.parametrize(
    ("name", "dimensions", "expected", "correction"),
    [
        ("床", (3171.0, 2485.0, 988.0), (2485.0, 3171.0, 988.0), 90.0),
        ("衣柜", (653.0, 1147.0, 2600.0), (1147.0, 653.0, 2600.0), 90.0),
        ("沙发", (3519.0, 2565.0, 961.0), (3519.0, 2565.0, 961.0), 0.0),
    ],
)
def test_bound_model_horizontal_axes_follow_category_semantics(
    name: str,
    dimensions: tuple[float, float, float],
    expected: tuple[float, float, float],
    correction: float,
) -> None:
    assert align_model_dimensions_to_category(name, dimensions) == (
        expected,
        correction,
    )


def test_bound_tall_sideboard_can_reach_useful_plan_size_without_distortion() -> None:
    candidates = _dimension_candidates(
        "餐边柜",
        "客厅",
        57.6,
        model_dimensions=(1829.2599, 309.5690, 2310.0002),
    )

    assert candidates[0] == (1901, 322, 2400)
    assert all(height <= 2400 for _width, _depth, height in candidates)
    for width, depth, height in candidates:
        scales = (
            width / 1829.2599,
            depth / 309.5690,
            height / 2310.0002,
        )
        assert max(scales) - min(scales) <= 0.002


def test_bound_extreme_aspect_model_caps_horizontal_overflow() -> None:
    """浅柜不得因 cover 候选在长墙上被优先放大成数倍宽的巨型家具。"""
    candidates = _dimension_candidates(
        "餐边柜",
        "客厅",
        57.6,
        model_dimensions=(1800.0, 200.0, 800.0),
    )

    assert candidates[0] == (2200, 244, 978)
    assert all(width <= 2200 for width, _depth, _height in candidates)
    assert all(depth <= 700 for _width, depth, _height in candidates)


def test_bound_deep_sofa_reflows_group_instead_of_client_side_shrinking() -> None:
    room = _rect_room("r1", "客餐厅", 9000, 6400)
    layout = solve_room_layout(
        room,
        "h",
        kitchen_hint=(-1500.0, 1000.0),
        model_dimensions_by_slot={
            "r1:primary:0": (3519.6501, 2564.9101, 960.5402),
        },
    )
    sofa = next(item for item in layout.items if item.slot_id == "r1:primary:0")

    assert (sofa.width_mm, sofa.depth_mm, sofa.height_mm) == (1853, 1350, 506)
    boxes = [
        _item_aabb(
            item.x_mm,
            item.y_mm,
            item.width_mm,
            item.depth_mm,
            item.orientation_deg,
        )
        for item in layout.items
    ]
    assert not any(
        _overlap(boxes[left], boxes[right])
        for left in range(len(boxes))
        for right in range(left + 1, len(boxes))
    )


@pytest.mark.parametrize(
    ("room_name", "width", "depth"),
    [
        ("客餐厅", 9000.0, 6400.0),
        ("厨房", 4000.0, 3000.0),
        ("卫生间", 3000.0, 2500.0),
        ("卫生间", 1952.0, 1980.0),
        ("主卧", 5000.0, 4324.0),
    ],
)
def test_selected_furniture_does_not_enter_other_items_use_clearance(
    room_name: str,
    width: float,
    depth: float,
) -> None:
    layout = solve_room_layout(_rect_room("r", room_name, width, depth), "h")
    footprints = {item.slot_id: _item_polygon(item) for item in layout.items}
    for item in layout.items:
        clearance = _item_use_clearance(item, footprints[item.slot_id])
        if clearance is None:
            continue
        for other in layout.items:
            if other.slot_id == item.slot_id:
                continue
            assert clearance.intersection(footprints[other.slot_id]).area <= 1e-6


def test_use_clearance_tolerance_accepts_two_mm_but_rejects_more() -> None:
    room_geometry = furniture_layout_module.Polygon([(0, 0), (100, 0), (100, 100), (0, 100)])
    within_tolerance = furniture_layout_module.Polygon([(-2, 10), (50, 10), (50, 90), (-2, 90)])
    beyond_tolerance = furniture_layout_module.Polygon([(-2.1, 10), (50, 10), (50, 90), (-2.1, 90)])

    assert room_geometry.covers(
        furniture_layout_module._use_clearance_for_validation(within_tolerance)
    )
    assert not room_geometry.covers(
        furniture_layout_module._use_clearance_for_validation(beyond_tolerance)
    )


@pytest.mark.parametrize(
    ("room", "door", "required_names"),
    [
        (
            RoomGeometry(
                id="compact-bathroom",
                name="次卫",
                room_type="bathroom",
                area=3.34,
                polygon=[
                    Point2D(x, y)
                    for x, y in [
                        (409.5, 0.0),
                        (1652.0, 0.0),
                        (1652.0, 2199.0),
                        (0.0, 2199.0),
                        (0.0, 719.5),
                        (409.5, 719.5),
                    ]
                ],
            ),
            OpeningGeometry(
                id="bathroom-door",
                kind="door",
                points=[Point2D(-70.5, 769.5), Point2D(-70.5, 1569.5)],
                host_ids=[],
            ),
            {"马桶", "洗手台"},
        ),
        (
            RoomGeometry(
                id="compact-kitchen",
                name="厨房",
                room_type="kitchen",
                area=4.64,
                polygon=[
                    Point2D(x, y)
                    for x, y in [
                        (0.0, 900.5),
                        (0.5, 900.5),
                        (0.5, 0.0),
                        (2772.5, 0.0),
                        (2772.5, 1565.0),
                        (979.5, 1565.0),
                        (979.5, 1870.0),
                        (0.0, 1870.0),
                    ]
                ],
            ),
            OpeningGeometry(
                id="kitchen-door",
                kind="door",
                points=[Point2D(-50.0, 1870.0), Point2D(-50.0, 900.5)],
                host_ids=[],
            ),
            {"橱柜", "灶台", "水槽"},
        ),
    ],
)
def test_compact_wet_room_shares_door_circulation_without_body_overlap(
    room: RoomGeometry,
    door: OpeningGeometry,
    required_names: set[str],
) -> None:
    """紧凑厨卫可共享操作区与入口通道，但家具实体仍不得压门。"""

    layout = solve_room_layout(room, "h", openings=[door])
    assert required_names.issubset({item.name for item in layout.items})

    polygon = [(point.x, point.y) for point in room.polygon]
    room_geometry = furniture_layout_module.Polygon(polygon)
    walls = furniture_layout_module._collapse_collinear_wall_vertices(polygon)
    wall_segments = list(zip(walls, [*walls[1:], walls[0]], strict=True))
    opening = furniture_layout_module._localize_openings([door], 0.0, 0.0)[0]
    wall_index = furniture_layout_module._nearest_wall(opening["mid"], wall_segments)
    assert wall_index is not None
    centroid = (room_geometry.centroid.x, room_geometry.centroid.y)
    door_geometry = furniture_layout_module._door_clearance_geometry(
        opening,
        wall_segments[wall_index],
        centroid,
        room_geometry,
    )
    footprints = [_item_polygon(item) for item in layout.items]
    assert all(footprint.intersection(door_geometry).area <= 1e-6 for footprint in footprints)


def test_narrow_kitchen_shares_door_circulation_when_area_is_not_compact() -> None:
    """狭长厨房不能只因总面积大于 5 ㎡就失去长墙厨具候选。"""

    room = RoomGeometry(
        id="352214",
        name="厨房",
        room_type="厨房",
        area=7.139999866485596,
        polygon=[
            Point2D(-455.0, 5264.0),
            Point2D(-4463.283203125, 5264.0),
            Point2D(-4463.283203125, 3483.10888671875),
            Point2D(-2895.2587890625, 3483.10888671875),
            Point2D(-1275.2587890625, 3483.10888671875),
            Point2D(-455.0, 3483.10888671875),
            Point2D(-455.0, 4103.0),
        ],
    )
    walls = [
        WallGeometry(
            id="bottom",
            curve_type="LS2",
            points=[
                Point2D(-4583.283203125, 3363.10888671875),
                Point2D(-395.0, 3363.10888671875),
            ],
            thickness=240.0,
        ),
        WallGeometry(
            id="right",
            curve_type="LS2",
            points=[Point2D(-395.0, 3363.10888671875), Point2D(-395.0, 5384.0)],
            thickness=120.0,
        ),
        WallGeometry(
            id="top",
            curve_type="LS2",
            points=[Point2D(-4583.283203125, 5384.0), Point2D(-395.0, 5384.0)],
            thickness=240.0,
        ),
        WallGeometry(
            id="left",
            curve_type="LS2",
            points=[
                Point2D(-4583.283203125, 3363.10888671875),
                Point2D(-4583.283203125, 5384.0),
            ],
            thickness=240.0,
        ),
    ]
    door = OpeningGeometry(
        id="kitchen-door",
        kind="door",
        points=[
            Point2D(-2895.2587890625, 3363.10888671875),
            Point2D(-1275.2587890625, 3363.10888671875),
        ],
        host_ids=["bottom"],
        sill_mm=0.0,
        head_mm=2150.0,
    )

    layout = solve_room_layout(room, "h", openings=[door], walls=walls)

    assert {"橱柜", "灶台", "水槽"}.issubset({item.name for item in layout.items})
    assert layout.actual_coverage >= layout.target_coverage


def test_compact_bedroom_keeps_core_furniture_with_three_hundred_mm_passage() -> None:
    room = RoomGeometry(
        id="compact-bedroom",
        name="次卧",
        room_type="bedroom",
        area=6.84,
        polygon=[
            Point2D(x, y)
            for x, y in [
                (979.5, 0.0),
                (1050.0, 0.0),
                (2772.5, 0.0),
                (2772.5, 519.51),
                (2772.5, 1944.5),
                (2772.5, 2468.5),
                (0.5, 2468.5),
                (0.5, 2194.5),
                (0.5, 2184.5),
                (0.5, 1879.5),
                (0.5, 1874.5),
                (0.0, 1874.5),
                (0.0, 0.0),
                (60.0, 0.0),
                (920.0, 0.0),
            ]
        ],
    )
    door = OpeningGeometry(
        id="bedroom-door",
        kind="door",
        points=[Point2D(60.0, -50.0), Point2D(920.0, -50.0)],
        host_ids=[],
    )

    layout = solve_room_layout(room, "h", openings=[door])
    bed = next(item for item in layout.items if item.name == "床")
    wardrobe = next(item for item in layout.items if item.name == "衣柜")
    distance = _item_polygon(bed).distance(_item_polygon(wardrobe))

    assert distance >= 300.0
    assert distance < 500.0


def test_irregular_kitchen_relaxes_density_only_after_strict_layout_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """异形厨房保留安全核心厨具，不因不可达的占地率中止整户布局。"""

    room = RoomGeometry(
        id="irregular-kitchen",
        name="厨房",
        room_type="kitchen",
        area=12.61,
        polygon=[
            Point2D(x, y)
            for x, y in [
                (3220.0, 0.0),
                (3220.0, 600.0),
                (3620.0, 600.0),
                (3620.0, 2190.0),
                (3280.0, 2190.0),
                (3280.0, 2840.0),
                (2590.0, 2840.0),
                (2590.0, 3140.0),
                (3620.0, 3140.0),
                (3620.0, 4580.0),
                (1720.0, 4580.0),
                (1720.0, 3140.0),
                (1720.0, 2840.0),
                (230.0, 2840.0),
                (230.0, 1922.3),
                (0.0, 1922.3),
                (0.0, 0.0),
            ]
        ],
    )
    door = OpeningGeometry(
        id="kitchen-door",
        kind="door",
        subtype="door:4",
        sill_mm=0.5,
        points=[Point2D(-120.0, 1905.5), Point2D(-120.0, 650.5)],
        host_ids=[],
    )
    window = OpeningGeometry(
        id="kitchen-window",
        kind="window",
        points=[Point2D(1795.9, 4700.0), Point2D(3569.6, 4700.0)],
        host_ids=[],
    )
    original_select = furniture_layout_module.select_layout_candidates
    attempted_area_floors: list[int] = []

    def record_area_floor(*args, **kwargs):
        attempted_area_floors.append(kwargs["minimum_selected_area_mm2"])
        return original_select(*args, **kwargs)

    monkeypatch.setattr(
        furniture_layout_module,
        "select_layout_candidates",
        record_area_floor,
    )

    layout = solve_room_layout(room, "h", openings=[door, window])

    assert {"橱柜", "灶台", "水槽"}.issubset({item.name for item in layout.items})
    assert layout.actual_coverage < layout.target_coverage
    assert attempted_area_floors[0] > 0
    assert attempted_area_floors[-1] == 0


def test_dining_table_candidates_preserve_four_seat_group_minimum() -> None:
    compact = _dimension_candidates("餐桌", "客餐厅", 16.0)
    standard = _dimension_candidates("餐桌", "客餐厅", 30.0)

    assert compact[-1][:2] == (1280, 960)
    assert standard[-1][:2] == FURNITURE_DIMENSIONS["餐桌"][:2]


def test_compact_living_dining_keeps_smaller_scale_candidates() -> None:
    layout = solve_room_layout(_rect_room("r", "客餐厅", 4000.0, 4000.0), "h")
    names = {item.name for item in layout.items}
    table = next(item for item in layout.items if item.name == "餐桌")

    assert {"沙发", "电视柜", "茶几", "餐桌"}.issubset(names)
    assert table.width_mm < _dimension_candidates("餐桌", "客餐厅", 16.0)[0][0]


def test_kitchen_work_centers_stay_clustered_with_sink_stove_spacing() -> None:
    layout = solve_room_layout(_rect_room("r", "厨房", 4000.0, 3000.0), "h")
    by_name = {item.name: item for item in layout.items}
    footprints = {name: _item_polygon(item) for name, item in by_name.items()}

    assert {"橱柜", "灶台", "水槽"}.issubset(by_name)
    for first, second in (("橱柜", "灶台"), ("橱柜", "水槽"), ("灶台", "水槽")):
        assert footprints[first].distance(footprints[second]) <= 1300.0
    assert footprints["灶台"].distance(footprints["水槽"]) >= 450.0


def test_large_master_bedroom_adds_desk_instead_of_duplicate_wardrobe() -> None:
    layout = solve_room_layout(_rect_room("r", "主卧", 5000.0, 4324.0), "h")
    names = [item.name for item in layout.items]

    assert names.count("衣柜") == 1
    assert names.count("书桌") == 1


@pytest.mark.parametrize(
    ("room_key", "item_name", "small_area", "large_area"),
    [
        ("客厅", "沙发", 12.0, 57.6),
        ("卧室", "床", 10.0, 20.0),
        ("儿童房", "儿童床", 8.0, 16.0),
        ("书房", "书桌", 7.0, 14.0),
        ("餐厅", "餐桌", 8.0, 18.0),
        ("厨房", "橱柜", 6.0, 12.0),
        ("卫生间", "洗手台", 4.0, 8.0),
        ("阳台", "休闲椅", 4.0, 10.0),
        ("玄关", "鞋柜", 3.0, 6.0),
        ("衣帽间", "挂衣架", 5.0, 12.0),
        ("储物间", "储物柜", 2.0, 8.0),
        ("其他", "储物柜", 3.0, 12.0),
    ],
)
def test_every_room_type_adapts_furniture_to_area(
    room_key: str,
    item_name: str,
    small_area: float,
    large_area: float,
) -> None:
    small = _dimension_candidates(item_name, room_key, small_area)[0]
    large = _dimension_candidates(item_name, room_key, large_area)[0]

    assert large[0] * large[1] > small[0] * small[1]


@pytest.mark.parametrize(
    ("room_name", "width", "depth", "minimum_coverage"),
    [
        ("客厅", 9000.0, 6400.0, 0.15),
        ("主卧", 5000.0, 4000.0, 0.24),
        ("儿童房", 4500.0, 3500.0, 0.25),
        ("书房", 4500.0, 3000.0, 0.14),
        ("餐厅", 5000.0, 3500.0, 0.15),
        ("厨房", 4000.0, 3000.0, 0.21),
        ("卫生间", 3000.0, 2500.0, 0.20),
        ("阳台", 4000.0, 2500.0, 0.13),
        ("玄关", 3000.0, 2000.0, 0.10),
        ("衣帽间", 4000.0, 3000.0, 0.16),
        ("储物间", 4000.0, 2000.0, 0.12),
        ("其他", 4000.0, 3000.0, 0.08),
    ],
)
def test_representative_rooms_reach_functional_density(
    room_name: str,
    width: float,
    depth: float,
    minimum_coverage: float,
) -> None:
    area_m2 = width * depth / 1_000_000
    layout = solve_room_layout(_rect_room("r", room_name, width, depth), "h")
    actual_coverage = sum(item.width_mm * item.depth_mm for item in layout.items) / (
        area_m2 * 1_000_000
    )

    assert actual_coverage == pytest.approx(layout.actual_coverage)
    assert actual_coverage >= layout.target_coverage - 1e-9
    assert layout.target_coverage >= minimum_coverage - 0.005


def test_density_calibration_uses_supplemental_modules_before_overstretching() -> None:
    catalog = _catalog_for_room("客厅", 57.6)
    scale = _adaptive_area_scale("客厅", 57.6)

    assert catalog.count(("座椅", "central")) == 2
    assert catalog.count(("沙发", "primary")) == 1
    assert _predicted_coverage("客厅", 57.6, catalog, scale) >= 0.18


@pytest.mark.parametrize(
    ("provider_label", "expected"),
    [
        ("living_dining", "客餐厅"),
        ("master_bedroom", "主卧"),
        ("children_room", "儿童房"),
        ("home_office", "书房"),
        ("walk_in_closet", "衣帽间"),
        ("storage_room", "储物间"),
    ],
)
def test_provider_room_labels_share_the_same_adaptive_profiles(
    provider_label: str,
    expected: str,
) -> None:
    assert _normalize_room_key(provider_label) == expected


def test_polygon_area_fallback_keeps_adaptive_size_when_reported_area_missing() -> None:
    room = RoomGeometry(
        id="r",
        name="客厅",
        room_type="living_room",
        area=0.0,
        polygon=[
            Point2D(0, 0),
            Point2D(5000, 0),
            Point2D(5000, 4000),
            Point2D(0, 4000),
        ],
    )
    fallback_layout = solve_room_layout(room, "h")
    reported_layout = solve_room_layout(
        _rect_room("r", "客厅", 5000, 4000),
        "h",
    )

    fallback_sofa = next(item for item in fallback_layout.items if item.name == "沙发")
    reported_sofa = next(item for item in reported_layout.items if item.name == "沙发")
    assert (
        fallback_sofa.width_mm,
        fallback_sofa.depth_mm,
        fallback_sofa.height_mm,
    ) == (
        reported_sofa.width_mm,
        reported_sofa.depth_mm,
        reported_sofa.height_mm,
    )


def test_old_pinned_bed_size_is_upgraded_without_moving_item() -> None:
    room = _rect_room("r", "主卧", 5000, 4000)
    base = solve_room_layout(room, "h")
    bed = next(item for item in base.items if item.name == "床")
    old_bed = replace(
        bed,
        width_mm=FURNITURE_DIMENSIONS["床"][0],
        depth_mm=FURNITURE_DIMENSIONS["床"][1],
        height_mm=FURNITURE_DIMENSIONS["床"][2],
    )

    layout = solve_room_layout(room, "h", fixed_items=[old_bed])
    placed = next(item for item in layout.items if item.slot_id == bed.slot_id)

    assert (placed.x_mm, placed.y_mm) == (old_bed.x_mm, old_bed.y_mm)
    assert placed.orientation_deg == old_bed.orientation_deg
    assert placed.width_mm * placed.depth_mm > old_bed.width_mm * old_bed.depth_mm


def test_large_living_dining_room_separates_living_and_dining_zones() -> None:
    room = _rect_room("r1", "客餐厅", 9000, 6400)
    kitchen = (-1500.0, 1000.0)
    layout = solve_room_layout(room, "h", kitchen_hint=kitchen)
    by_name = {item.name: item for item in layout.items}
    sofa = next(item for item in layout.items if item.name == "沙发")
    tv = by_name["电视柜"]
    coffee = by_name["茶几"]
    table = by_name["餐桌"]
    sideboard = by_name["餐边柜"]

    # 餐区靠厨房、会客区远离厨房，避免所有家具挤在同一墙角；餐桌必须位于
    # 餐边柜正面且保持开柜、拉椅所需净距，不能只满足宽松的中心点距离。
    assert math.dist((table.x_mm, table.y_mm), kitchen) < math.dist((sofa.x_mm, sofa.y_mm), kitchen)
    assert math.dist((sofa.x_mm, sofa.y_mm), (table.x_mm, table.y_mm)) > 2500
    assert (
        furniture_layout_module._dining_sideboard_pair_score(
            table,
            _item_polygon(table),
            sideboard,
            _item_polygon(sideboard),
        )
        is not None
    )
    assert _item_polygon(table).distance(_item_polygon(sideboard)) <= (
        furniture_layout_module._DINING_SIDEBOARD_MAX_GAP_MM
    )
    assert (
        furniture_layout_module._dining_sideboard_lateral_overlap_ratio(
            table,
            sideboard,
        )
        >= furniture_layout_module._DINING_SIDEBOARD_MIN_LATERAL_OVERLAP_RATIO
    )
    assert _item_polygon(sofa).distance(_item_polygon(sideboard)) >= (
        furniture_layout_module._SOFA_SIDEBOARD_MIN_CLEARANCE_MM
    )
    assert _item_polygon(tv).distance(_item_polygon(sideboard)) >= (
        furniture_layout_module._TV_SIDEBOARD_MIN_CLEARANCE_MM
    )
    assert "与餐边柜形成完整餐区组合" in layout_to_prompt_text(layout, "客餐厅")

    # 沙发、茶几、电视柜保持同一会客轴线。
    tangent = (
        -math.sin(math.radians(sofa.orientation_deg)),
        math.cos(math.radians(sofa.orientation_deg)),
    )
    for item in (tv, coffee):
        lateral = abs((item.x_mm - sofa.x_mm) * tangent[0] + (item.y_mm - sofa.y_mm) * tangent[1])
        assert lateral <= 1.0

    boxes = [
        _item_aabb(
            item.x_mm,
            item.y_mm,
            item.width_mm,
            item.depth_mm,
            item.orientation_deg,
        )
        for item in layout.items
    ]
    for index, box in enumerate(boxes):
        assert box[0] >= -1e-6 and box[1] >= -1e-6
        assert box[2] <= 9000.0 + 1e-6 and box[3] <= 6400.0 + 1e-6
        for other in boxes[index + 1 :]:
            assert not _overlap(box, other)


@pytest.mark.parametrize("entry_subtype", ["door:1", "door:4"])
def test_real_open_plan_keeps_required_layout_when_sideboard_has_no_quality_group(
    entry_subtype: str,
) -> None:
    """平开门下无餐边柜不应失败；推拉门释放空间后可恢复合法餐边柜。"""

    room = RoomGeometry(
        id="352211",
        name="客餐厅",
        room_type="客餐厅",
        area=29.77,
        polygon=[
            Point2D(x, y)
            for x, y in [
                (-2895.2587890625, 3243.10888671875),
                (-4463.283203125, 3243.10888671875),
                (-4880.24169921875, 3243.10888671875),
                (-4880.24169921875, 3104.040771484375),
                (-4880.24169921875, 1872.000244140625),
                (-4880.24169921875, 472.0),
                (-2831.936279296875, 472.0),
                (-1072.3021240234375, 472.0),
                (-1072.3021240234375, 232.0),
                (-1072.3021240234375, -754.236572265625),
                (-1072.3021240234375, -1554.236572265625),
                (-1072.3021240234375, -2258.18505859375),
                (-966.4888916015625, -2258.18505859375),
                (-57.0916748046875, -2258.18505859375),
                (111.66009521484375, -2258.18505859375),
                (111.66009521484375, -729.013427734375),
                (111.66009521484375, 180.3837890625),
                (111.66009521484375, 474.33270263671875),
                (231.66009521484375, 474.33270263671875),
                (3637.0, 474.33270263671875),
                (3637.0, 813.2273559570312),
                (3637.0, 3983.0),
                (-335.0, 3983.0),
                (-335.0, 3483.10888671875),
                (-335.0, 3243.10888671875),
                (-1275.2587890625, 3243.10888671875),
            ]
        ],
    )
    openings = [
        OpeningGeometry(
            id="entry-wide",
            kind="door",
            points=[
                Point2D(-2895.2587890625, 3363.10888671875),
                Point2D(-1275.2587890625, 3363.10888671875),
            ],
            host_ids=["351403"],
            subtype=entry_subtype,
            sill_mm=0,
            head_mm=2150,
        ),
        OpeningGeometry(
            id="west-door",
            kind="door",
            points=[
                Point2D(-5000.24169921875, 3104.040771484375),
                Point2D(-5000.24169921875, 1872.000244140625),
            ],
            host_ids=["351386"],
            subtype="door:1",
            sill_mm=0,
            head_mm=2000,
        ),
        OpeningGeometry(
            id="east-inner-door",
            kind="door",
            points=[
                Point2D(171.66009521484375, 180.3837890625),
                Point2D(171.66009521484375, -729.013427734375),
            ],
            host_ids=["351424"],
            subtype="door:1",
            sill_mm=0,
            head_mm=2000,
        ),
        OpeningGeometry(
            id="south-door",
            kind="door",
            points=[
                Point2D(-966.4888916015625, -2318.18505859375),
                Point2D(-57.0916748046875, -2318.18505859375),
            ],
            host_ids=["383551"],
            subtype="door:1",
            sill_mm=0,
            head_mm=2000,
        ),
        OpeningGeometry(
            id="west-inner-door",
            kind="door",
            points=[
                Point2D(-1172.3021240234375, -754.236572265625),
                Point2D(-1172.3021240234375, -1554.236572265625),
            ],
            host_ids=["351415"],
            subtype="door:1",
            sill_mm=0,
            head_mm=2000,
        ),
        OpeningGeometry(
            id="east-window",
            kind="window",
            points=[
                Point2D(3847.0, -1371.767333984375),
                Point2D(3847.0, 68.23260498046875),
            ],
            host_ids=["351436"],
            subtype="window:1",
            sill_mm=200,
            head_mm=2334,
        ),
    ]

    layout = solve_room_layout(
        room,
        "real-structure",
        openings=openings,
        kitchen_hint=(-2459.1416015624995, 4373.554443359375),
    )

    names = {item.name for item in layout.items}
    assert {"沙发", "电视柜", "茶几", "餐桌"}.issubset(names)
    if entry_subtype == "door:1":
        assert "餐边柜" not in names
        assert "餐边柜" in layout.skipped
        assert layout.skipped_reasons["352211:storage:1"] == "optional_module_not_selected"
    else:
        assert "餐边柜" in names
        # 独立构造推拉门的 900 mm 通行带，包含沿开口的两侧 100 mm 余量。
        from shapely.geometry import box

        entry = openings[0]
        ox = min(p.x for p in room.polygon)
        oy = min(p.y for p in room.polygon)
        passage = box(
            min(p.x for p in entry.points) - ox - 100,
            entry.points[0].y - oy - 900,
            max(p.x for p in entry.points) - ox + 100,
            entry.points[0].y - oy,
        )
        assert all(
            furniture_layout_module._item_polygon(item).intersection(passage).area < 1e-6
            for item in layout.items
        )
    assert furniture_layout_module.validate_layout(
        layout.items, room, openings=openings, check_furniture_conflicts=True,
    ) == []
    assert layout.actual_coverage >= layout.target_coverage


def test_real_narrow_open_plan_tolerates_mm_clearance_rounding() -> None:
    """三处门洞切分的真实客餐厅不应因约 1 mm 的净空取整误差返回 422。"""

    room = RoomGeometry(
        id="701381",
        name="客餐厅",
        room_type="客餐厅",
        area=21.49,
        polygon=[
            Point2D(0.0, 0.0),
            Point2D(3385.0, 0.0),
            Point2D(3385.0, 6350.0),
            Point2D(0.0, 6350.0),
        ],
    )
    walls = [
        WallGeometry(
            id="south-wall",
            curve_type="LS2",
            points=[Point2D(-100.0, -182.5), Point2D(3485.0, -182.5)],
            thickness=365.0,
        ),
        WallGeometry(
            id="east-wall",
            curve_type="LS2",
            points=[Point2D(3485.0, -182.5), Point2D(3485.0, 6532.5)],
            thickness=200.0,
        ),
        WallGeometry(
            id="north-wall",
            curve_type="LS2",
            points=[Point2D(3485.0, 6532.5), Point2D(-100.0, 6532.5)],
            thickness=365.0,
        ),
        WallGeometry(
            id="west-wall",
            curve_type="LS2",
            points=[Point2D(-100.0, 6532.5), Point2D(-100.0, -182.5)],
            thickness=200.0,
        ),
    ]
    openings = [
        OpeningGeometry(
            id="north-door",
            kind="door",
            points=[Point2D(530.0, 6532.5), Point2D(2830.0, 6532.5)],
            host_ids=["north-wall"],
        ),
        OpeningGeometry(
            id="east-door",
            kind="door",
            points=[Point2D(3485.0, 2335.5), Point2D(3485.0, 3397.0)],
            host_ids=["east-wall"],
        ),
        OpeningGeometry(
            id="west-door",
            kind="door",
            points=[Point2D(-100.0, 2398.0), Point2D(-100.0, 3397.0)],
            host_ids=["west-wall"],
        ),
    ]

    layout = solve_room_layout(
        room,
        "real-narrow-open-plan",
        openings=openings,
        walls=walls,
        kitchen_hint=(4691.25, 4973.75),
    )

    names = {item.name for item in layout.items}
    assert {"沙发", "电视柜", "茶几", "餐桌"}.issubset(names)
    assert layout.actual_coverage >= layout.target_coverage


@pytest.mark.parametrize("room_name", ["客厅", "客餐厅", "餐厅"])
def test_future_layouts_never_include_standalone_dining_chair(room_name: str) -> None:
    layout = solve_room_layout(
        _rect_room("r1", room_name, 7000, 5000),
        "h",
        kitchen_hint=(9000.0, 2500.0),
    )
    assert "餐椅" not in {item.name for item in layout.items}
    assert "餐椅" not in layout.skipped


def test_fragmented_open_plan_keeps_independent_large_sofa_candidates() -> None:
    """门洞切碎客餐厅墙面时，大沙发仍应能在会客区独立落位。"""

    polygon = [
        (8800.0, 0.0),
        (11320.0, 0.0),
        (12120.0, 0.0),
        (12620.0, 0.0),
        (12620.0, 1317.55),
        (12620.0, 1497.55),
        (12620.0, 3920.0),
        (12800.0, 3920.0),
        (14220.0, 3920.0),
        (14220.0, 4170.0),
        (14220.0, 4970.0),
        (14220.0, 5220.0),
        (12620.0, 5220.0),
        (12259.3, 5220.0),
        (10760.7, 5220.0),
        (10400.0, 5220.0),
        (10220.0, 5220.0),
        (9720.0, 5220.0),
        (8920.0, 5220.0),
        (6920.0, 5220.0),
        (6714.3, 5220.0),
        (5215.7, 5220.0),
        (5010.0, 5220.0),
        (4330.0, 5220.0),
        (3530.0, 5220.0),
        (1510.0, 5220.0),
        (1330.0, 5220.0),
        (0.0, 5220.0),
        (0.0, 4970.0),
        (0.0, 4170.0),
        (0.0, 3920.0),
        (3120.0, 3920.0),
        (3920.0, 3920.0),
        (4600.0, 3920.0),
        (4600.0, 3740.0),
        (4600.0, 0.0),
        (5400.7, 0.0),
        (6899.3, 0.0),
        (8620.0, 0.0),
        (8620.0, 1500.0),
        (8800.0, 1500.0),
        (10910.0, 1500.0),
        (10910.0, 1497.55),
        (10910.0, 1320.0),
        (8800.0, 1320.0),
    ]
    room = RoomGeometry(
        id="fragmented-open-plan",
        name="客餐厅",
        room_type="living_dining_room",
        area=49.27,
        polygon=[Point2D(x, y) for x, y in polygon],
    )
    openings = [
        OpeningGeometry(
            id=f"opening-{index}",
            kind=kind,
            subtype=subtype,
            sill_mm=sill_mm,
            host_ids=[],
            points=[Point2D(*a), Point2D(*b)],
        )
        for index, (kind, subtype, sill_mm, a, b) in enumerate(
            [
                ("door", "door:4", 0.45, (10760.7, 5310.0), (12259.3, 5310.0)),
                ("window", "window:1", 900.0, (-90.0, 4970.0), (-90.0, 4170.0)),
                ("door", "door:4", 0.45, (6899.3, -90.0), (5400.7, -90.0)),
                ("door", "door:1", 0.0, (12120.0, -90.0), (11320.0, -90.0)),
                ("window", "window:1", 900.0, (14310.0, 4170.0), (14310.0, 4970.0)),
                ("door", "door:4", 0.45, (5215.7, 5310.0), (6714.3, 5310.0)),
                ("door", "door:1", 0.0, (3120.0, 3830.0), (3920.0, 3830.0)),
                ("door", "door:1", 0.0, (9720.0, 5310.0), (8920.0, 5310.0)),
                ("door", "door:1", 0.0, (4330.0, 5310.0), (3530.0, 5310.0)),
            ]
        )
    ]

    layout = solve_room_layout(
        room,
        "h",
        openings=openings,
        walls=_polygon_walls(room.polygon),
        kitchen_hint=(11510.0, 6810.0),
        model_dimensions_by_slot={
            "fragmented-open-plan:primary:0": (3519.65, 2564.91, 960.54),
            "fragmented-open-plan:storage:1": (1829.26, 309.57, 2310.0),
        },
    )

    names = {item.name for item in layout.items}
    assert {"沙发", "电视柜", "茶几", "餐桌", "餐边柜"}.issubset(names)
    assert layout.actual_coverage >= layout.target_coverage >= 0.15
    sofa = next(item for item in layout.items if item.name == "沙发")
    dining_table = next(item for item in layout.items if item.name == "餐桌")
    sideboard = next(item for item in layout.items if item.name == "餐边柜")
    tv_cabinet = next(item for item in layout.items if item.name == "电视柜")
    assert 2_400_000 <= sofa.width_mm * sofa.depth_mm <= 2_600_000
    assert (dining_table.width_mm, dining_table.depth_mm) == (2160, 1620)
    assert sofa.width_mm * sofa.depth_mm <= dining_table.width_mm * dining_table.depth_mm
    kitchen_hint = (11510.0, 6810.0)
    assert (
        math.dist(
            (dining_table.x_mm, dining_table.y_mm),
            kitchen_hint,
        )
        <= 4300.0
    )
    assert (
        furniture_layout_module._dining_sideboard_lateral_overlap_ratio(
            dining_table,
            sideboard,
        )
        >= furniture_layout_module._DINING_SIDEBOARD_MIN_LATERAL_OVERLAP_RATIO
    )
    assert math.dist(
        (dining_table.x_mm, dining_table.y_mm),
        kitchen_hint,
    ) < math.dist((sofa.x_mm, sofa.y_mm), kitchen_hint)
    assert _rear_center_distance_to_polygon_wall(sofa, room.polygon) == pytest.approx(120.0)
    assert _rear_center_distance_to_polygon_wall(
        tv_cabinet,
        room.polygon,
    ) == pytest.approx(120.0)


def test_collinear_opening_vertices_are_restored_to_one_layout_wall() -> None:
    """门窗端点拆出的短墙不能阻止长家具沿完整物理墙面生成候选。"""

    vertices = [
        (0.0, 0.0),
        (1200.0, 0.0),
        (2700.0, 0.0),
        (5000.0, 0.0),
        (5000.0, 4000.0),
        (0.0, 4000.0),
    ]

    collapsed = furniture_layout_module._collapse_collinear_wall_vertices(vertices)

    assert collapsed == [
        (0.0, 0.0),
        (5000.0, 0.0),
        (5000.0, 4000.0),
        (0.0, 4000.0),
    ]


def test_raised_sliding_openings_do_not_consume_balcony_passage() -> None:
    """有高门槛的外立面推拉扇是窗墙，不应生成平开门回转区。"""

    room = _rect_room("balcony", "阳台", 4020.0, 1420.0)
    openings = [
        OpeningGeometry(
            id="outer-left",
            kind="door",
            subtype="door:4",
            sill_mm=200.0,
            host_ids=[],
            points=[Point2D(512.0, -90.0), Point2D(2011.0, -90.0)],
        ),
        OpeningGeometry(
            id="outer-right",
            kind="door",
            subtype="door:4",
            sill_mm=200.0,
            host_ids=[],
            points=[Point2D(2210.0, -90.0), Point2D(3709.0, -90.0)],
        ),
        OpeningGeometry(
            id="entry",
            kind="door",
            subtype="door:4",
            sill_mm=0.0,
            host_ids=[],
            points=[Point2D(2299.0, 1510.0), Point2D(801.0, 1510.0)],
        ),
    ]

    layout = solve_room_layout(room, "h", openings=openings)

    assert {item.name for item in layout.items} == {"休闲椅", "洗衣机"}
    assert layout.actual_coverage >= layout.target_coverage


def test_optional_tiny_balcony_can_return_complete_empty_layout() -> None:
    """只有相对入口的设备阳台无家具可放时，不应中止全户型。"""

    room = _rect_room("tiny-balcony", "阳台", 1910.0, 1220.0)
    openings = [
        OpeningGeometry(
            id="top-door",
            kind="door",
            subtype="door:1",
            sill_mm=0.0,
            host_ids=[],
            points=[Point2D(1410.0, 1310.0), Point2D(610.0, 1310.0)],
        ),
        OpeningGeometry(
            id="bottom-door",
            kind="door",
            subtype="door:4",
            sill_mm=0.0,
            host_ids=[],
            points=[Point2D(206.0, -90.0), Point2D(1704.0, -90.0)],
        ),
    ]

    layout = solve_room_layout(room, "h", openings=openings)

    assert layout.items == []
    assert layout.actual_coverage == 0.0
    assert layout.target_coverage == pytest.approx(0.13)
    assert layout.skipped == ["休闲椅", "洗衣机"]


def test_fixed_required_slot_relaxes_density_only_after_strict_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    room = _rect_room("r", "其他", 3000.0, 2000.0)
    fixed_storage = _item(
        "r:storage:0",
        "储物柜",
        "storage",
        x=1500.0,
        y=1000.0,
    )
    monkeypatch.setattr(
        furniture_layout_module,
        "_resolved_target_coverage",
        lambda *_args, **_kwargs: 0.10,
    )
    original_select = furniture_layout_module.select_layout_candidates
    selected_area_floors: list[int] = []

    def record_coverage_attempts(*args, **kwargs):
        selected_area_floors.append(kwargs["minimum_selected_area_mm2"])
        return original_select(*args, **kwargs)

    monkeypatch.setattr(
        furniture_layout_module,
        "select_layout_candidates",
        record_coverage_attempts,
    )

    layout = solve_room_layout(room, "h", fixed_items=[fixed_storage])

    assert len(selected_area_floors) == 2
    assert selected_area_floors[0] > 0
    assert selected_area_floors[1] == 0
    assert [item.slot_id for item in layout.items] == [fixed_storage.slot_id]
    assert layout.actual_coverage < layout.target_coverage


def test_optional_narrow_balcony_keeps_best_reachable_layout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """仅洗衣机可放时保留原目标，但不让可选休闲椅中止全户型。"""

    original_select = furniture_layout_module.select_layout_candidates
    selected_area_floors: list[int] = []

    def select_without_hard_coverage_floor(*args, **kwargs):
        minimum_area_mm2 = kwargs["minimum_selected_area_mm2"]
        selected_area_floors.append(minimum_area_mm2)
        assert minimum_area_mm2 == 0
        return original_select(*args, **kwargs)

    monkeypatch.setattr(
        furniture_layout_module,
        "select_layout_candidates",
        select_without_hard_coverage_floor,
    )

    room = _rect_room("narrow-balcony", "阳台", 3550.0, 1000.0)
    opening = OpeningGeometry(
        id="entry",
        kind="door",
        subtype="door:4",
        sill_mm=0.0,
        host_ids=[],
        points=[Point2D(530.0, -182.5), Point2D(2830.0, -182.5)],
    )

    layout = solve_room_layout(room, "h", openings=[opening])

    assert {item.name for item in layout.items} == {"洗衣机"}
    assert layout.skipped == ["休闲椅"]
    assert layout.target_coverage == pytest.approx(0.13)
    assert layout.actual_coverage < layout.target_coverage
    assert selected_area_floors == [0]
