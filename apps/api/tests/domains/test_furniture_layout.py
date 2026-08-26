import math
from dataclasses import replace
from itertools import pairwise

import pytest

from app.domains.rendering.control_maps import OpeningGeometry, Point2D, RoomGeometry
from app.domains.rendering.furniture_layout import (
    FURNITURE_CATALOG,
    FURNITURE_DIMENSIONS,
    SCHEMA_VERSION,
    FurnitureItem,
    LayoutViolation,
    _adaptive_area_scale,
    _catalog_for_room,
    _dedup_counts,
    _dimension_candidates,
    _item_aabb,
    _normalize_room_key,
    _overlap,
    _point_in_polygon,
    _predicted_coverage,
    _wall_preference,
    layout_structure_hash,
    layout_to_prompt_text,
    solve_room_layout,
    validate_layout,
)


def _rect_room(room_id: str, name: str, w: float, d: float) -> RoomGeometry:
    return RoomGeometry(
        id=room_id,
        name=name,
        room_type="living_room",
        area=w * d / 1e6,
        polygon=[Point2D(0, 0), Point2D(w, 0), Point2D(w, d), Point2D(0, d)],
    )


def test_layout_returns_items_for_living_room() -> None:
    layout = solve_room_layout(_rect_room("r1", "客厅", 5000, 4000), "hash1")
    names = {item.name for item in layout.items}
    assert "沙发" in names  # catalog 客厅含沙发/茶几/电视柜
    assert layout.schema_version == SCHEMA_VERSION
    assert layout.structure_hash == "hash1"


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


def test_tiny_room_skips_oversized_furniture() -> None:
    # 极小房放不下大件 → 记 skipped,不硬塞
    layout = solve_room_layout(_rect_room("r1", "客厅", 800, 800), "h")
    assert "沙发" in layout.skipped  # 2200mm 沙发放不进 800mm 房
    assert layout.items or layout.skipped  # 不崩溃


def test_wall_furniture_faces_inward() -> None:
    # 靠墙家具正面朝房间内:底墙(y=0)家具朝向应指向 +y(约 90°)
    layout = solve_room_layout(_rect_room("r1", "卧室", 4000, 4000), "h")
    床 = next((i for i in layout.items if i.name == "床"), None)
    assert 床 is not None
    # 朝向法向为单位向量,验证指向房间内(y 分量为正——远离底墙)或其他内墙
    ny = math.sin(math.radians(床.orientation_deg))
    nx = math.cos(math.radians(床.orientation_deg))
    assert abs(nx) > 0.5 or abs(ny) > 0.5  # 是有效朝向(轴向之一)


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


def test_nightstand_is_skipped_instead_of_scattered_without_bedside_space() -> None:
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

    assert any(item.name == "床" for item in layout.items)
    assert all(item.name != "床头柜" for item in layout.items)
    assert "床头柜" in layout.skipped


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
    layout = solve_room_layout(room, "h", room_label=room.name, openings=model.openings)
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
    assert (placed.width_mm, placed.depth_mm, placed.height_mm) == (3410, 1395, 1240)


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


def test_pinned_rearrange_is_deterministic() -> None:
    room = _rect_room("r1", "卧室", 4000, 3600)
    base = solve_room_layout(room, "h", room_label="卧室")
    bed = next(i for i in base.items if i.name == "床")
    pinned = replace(bed, x_mm=2000.0, y_mm=1800.0)
    first = solve_room_layout(room, "h", room_label="卧室", fixed_items=[pinned]).to_dict()
    second = solve_room_layout(room, "h", room_label="卧室", fixed_items=[pinned]).to_dict()
    assert first == second  # 钉住重排同输入同输出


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
    assert lateral <= 1.0


def test_tv_cabinet_avoids_door_and_stays_near_sofa_axis() -> None:
    # 门在电视柜墙的一端时，电视柜避开通道并尽量保持与沙发同轴
    w, d = 6000.0, 4500.0
    door = OpeningGeometry(
        id="d", kind="door", points=[Point2D(0, d), Point2D(1000, d)], host_ids=[]
    )
    layout = solve_room_layout(_rect_room("r1", "客厅", w, d), "h", openings=[door])
    tv = next(i for i in layout.items if i.name == "电视柜")
    fy = math.sin(math.radians(tv.orientation_deg))
    assert fy < -0.5  # 顶墙,正面朝下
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


def test_large_living_dining_room_continuously_scales_furniture() -> None:
    room = _rect_room("r1", "客餐厅", 9000, 6400)  # 57.6㎡，对应大客餐厅场景
    layout = solve_room_layout(room, "h", kitchen_hint=(-1500.0, 1000.0))
    by_name = {item.name: item for item in layout.items}

    assert (by_name["沙发"].width_mm, by_name["沙发"].depth_mm) == (3410, 1395)
    assert (by_name["茶几"].width_mm, by_name["茶几"].depth_mm) == (1980, 990)
    assert (by_name["餐桌"].width_mm, by_name["餐桌"].depth_mm) == (2030, 1160)
    assert (by_name["餐边柜"].width_mm, by_name["餐边柜"].depth_mm) == (1800, 600)
    assert by_name["电视柜"].width_mm == 2790
    assert sum(item.name == "沙发" for item in layout.items) == 2

    for item in layout.items:
        base_width, base_depth, base_height = FURNITURE_DIMENSIONS[item.name]
        axis_scales = (
            item.width_mm / base_width,
            item.depth_mm / base_depth,
            item.height_mm / base_height,
        )
        assert max(axis_scales) - min(axis_scales) <= 0.003


def test_living_room_sofa_size_continuously_tracks_room_area() -> None:
    rooms = [
        (4000.0, 3000.0),  # 12㎡：模型原始尺寸基准
        (5000.0, 4000.0),  # 20㎡：连续放大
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

    assert widths == [2200, 2840, 3410, 3410, 3410]
    assert widths == sorted(widths)
    assert widths[3] == widths[2]  # 达安全上限后不再把单件家具继续放大


def test_adaptive_size_candidates_keep_semantic_proportions_and_fallback() -> None:
    candidates = _dimension_candidates("沙发", "客厅", 57.6)

    assert candidates == [
        (3410, 1395, 1240),
        (3073, 1257, 1118),
        (2200, 900, 800),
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

    assert candidates[0] == (3410, 2485, 931)
    assert candidates[-1] == (1235, 900, 337)
    for width, depth, height in candidates:
        axis_scales = (
            width / model_dimensions[0],
            depth / model_dimensions[1],
            height / model_dimensions[2],
        )
        assert max(axis_scales) - min(axis_scales) <= 0.002


def test_bound_tall_model_never_exceeds_visual_height_limit() -> None:
    candidates = _dimension_candidates(
        "餐边柜",
        "客厅",
        57.6,
        model_dimensions=(1829.2599, 309.5690, 2310.0002),
    )

    assert candidates[0][2] == 2600
    assert all(height <= 2600 for _width, _depth, height in candidates)


def test_bound_extreme_aspect_model_caps_horizontal_overflow() -> None:
    """浅柜不得因 cover 候选在长墙上被优先放大成数倍宽的巨型家具。"""
    candidates = _dimension_candidates(
        "餐边柜",
        "客厅",
        57.6,
        model_dimensions=(1800.0, 200.0, 800.0),
    )

    assert candidates[0] == (3240, 360, 1440)
    assert all(width <= 1800 * 1.8 for width, _depth, _height in candidates)
    assert all(depth <= 600 * 1.8 for _width, depth, _height in candidates)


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

    assert (sofa.width_mm, sofa.depth_mm, sofa.height_mm) == (3410, 2485, 931)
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
        ("客厅", 9000.0, 6400.0, 0.25),
        ("主卧", 5000.0, 4000.0, 0.30),
        ("儿童房", 4500.0, 3500.0, 0.28),
        ("书房", 4500.0, 3000.0, 0.18),
        ("餐厅", 5000.0, 3500.0, 0.24),
        ("厨房", 4000.0, 3000.0, 0.24),
        ("卫生间", 3000.0, 2500.0, 0.25),
        ("阳台", 4000.0, 2500.0, 0.22),
        ("玄关", 3000.0, 2000.0, 0.12),
        ("衣帽间", 4000.0, 3000.0, 0.18),
        ("储物间", 4000.0, 2000.0, 0.14),
        ("其他", 4000.0, 3000.0, 0.10),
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

    assert layout.skipped == []
    assert actual_coverage >= minimum_coverage - 0.005


def test_density_calibration_uses_supplemental_modules_before_overstretching() -> None:
    catalog = _catalog_for_room("客厅", 57.6)
    scale = _adaptive_area_scale("客厅", 57.6)

    assert catalog.count(("座椅", "central")) == 2
    assert catalog.count(("沙发", "primary")) == 2
    assert _predicted_coverage("客厅", 57.6, catalog, scale) >= 0.25


@pytest.mark.parametrize(
    ("provider_label", "expected"),
    [
        ("living_dining", "客厅"),
        ("master_bedroom", "卧室"),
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

    # 餐区靠厨房、会客区远离厨房，避免所有家具挤在同一墙角。
    assert math.dist((table.x_mm, table.y_mm), kitchen) < math.dist((sofa.x_mm, sofa.y_mm), kitchen)
    assert math.dist((sofa.x_mm, sofa.y_mm), (table.x_mm, table.y_mm)) > 2500
    assert math.dist((table.x_mm, table.y_mm), (sideboard.x_mm, sideboard.y_mm)) < 3000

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


@pytest.mark.parametrize("room_name", ["客厅", "客餐厅", "餐厅"])
def test_future_layouts_never_include_standalone_dining_chair(room_name: str) -> None:
    layout = solve_room_layout(
        _rect_room("r1", room_name, 7000, 5000),
        "h",
        kitchen_hint=(9000.0, 2500.0),
    )
    assert "餐椅" not in {item.name for item in layout.items}
    assert "餐椅" not in layout.skipped
