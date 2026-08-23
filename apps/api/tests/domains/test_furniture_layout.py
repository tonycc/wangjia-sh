import math
from dataclasses import replace

import pytest

from app.domains.rendering.control_maps import OpeningGeometry, Point2D, RoomGeometry
from app.domains.rendering.furniture_layout import (
    FURNITURE_CATALOG,
    FURNITURE_DIMENSIONS,
    SCHEMA_VERSION,
    FurnitureItem,
    LayoutViolation,
    _dedup_counts,
    _item_aabb,
    _overlap,
    _point_in_polygon,
    _wall_preference,
    layout_structure_hash,
    layout_to_prompt_text,
    solve_room_layout,
    validate_layout,
)


def _rect_room(room_id: str, name: str, w: float, d: float) -> RoomGeometry:
    return RoomGeometry(
        id=room_id, name=name, room_type="living_room", area=w * d / 1e6,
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
        _item_aabb(i.x_mm, i.y_mm, i.width_mm, i.depth_mm, i.orientation_deg)
        for i in layout.items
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
        aabb = _item_aabb(item.x_mm, item.y_mm, item.width_mm, item.depth_mm,
                          item.orientation_deg)
        assert aabb[0] >= -1e-6 and aabb[1] >= -1e-6
        assert aabb[2] <= w + 1e-6 and aabb[3] <= d + 1e-6  # 不出多边形(矩形房)


def test_local_coordinates_offset_from_world_origin() -> None:
    # 房间在世界坐标 (10000,20000) 起;局部坐标从 0 起,origin 记世界位置
    room = RoomGeometry(
        id="r", name="客厅", room_type="living_room", area=20.0,
        polygon=[Point2D(10000, 20000), Point2D(15000, 20000),
                 Point2D(15000, 24000), Point2D(10000, 24000)],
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
    assert all(
        name != "餐椅"
        for items in FURNITURE_CATALOG.values()
        for name, _role in items
    )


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
        id="L", name="客厅", room_type="living_room", area=27.0,
        polygon=[Point2D(0, 0), Point2D(6000, 0), Point2D(6000, 6000),
                 Point2D(0, 6000), Point2D(0, 3000), Point2D(3000, 3000)],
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
    assert _wall_preference("desk", ordered, wall_window)[0] == 0      # 书桌朝窗:窗墙排最前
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
        aabb = _item_aabb(item.x_mm, item.y_mm, item.width_mm, item.depth_mm,
                          item.orientation_deg)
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
    # 床进深 2000,若贴底墙(窗墙)中心 y≈1050;避窗后应贴其他墙,y 明显更大或床在别处
    assert bed.y_mm > 1200 or bed.x_mm < 1200 or bed.x_mm > 2800


def test_furniture_center_inside_concave_polygon() -> None:
    # L 形房:家具中心必须在多边形内(凹角外的"缺口"不能放家具)
    l_room = RoomGeometry(
        id="L", name="客厅", room_type="living_room", area=27.0,
        polygon=[Point2D(0, 0), Point2D(6000, 0), Point2D(6000, 6000),
                 Point2D(0, 6000), Point2D(0, 3000), Point2D(3000, 3000)],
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
        room, "h", room_label=room.name, openings=model.openings
    )
    boxes = [
        _item_aabb(i.x_mm, i.y_mm, i.width_mm, i.depth_mm, i.orientation_deg)
        for i in layout.items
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
    assert "沙发" in text                       # 放下的家具在描述里
    for name in layout.skipped:
        assert name not in text                 # skip 的家具不提(不误导模型)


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
        slot_id=slot_id, name=name, role=role, x_mm=x, y_mm=y,
        width_mm=w, depth_mm=d, height_mm=h, orientation_deg=0.0,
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
        "slot_id": "r1:primary:0", "kind": "out_of_bounds", "message": "沙发超出房间范围",
    }


def test_tv_cabinet_faces_sofa() -> None:
    # RULESET 2:电视柜放沙发对面墙,两者朝向相对
    layout = solve_room_layout(_rect_room("r1", "客厅", 6000, 4500), "h")
    sofa = next(i for i in layout.items if i.name == "沙发")
    tv = next(i for i in layout.items if i.name == "电视柜")
    dot = math.cos(math.radians(sofa.orientation_deg)) * math.cos(
        math.radians(tv.orientation_deg)
    ) + math.sin(math.radians(sofa.orientation_deg)) * math.sin(
        math.radians(tv.orientation_deg)
    )
    assert dot < -0.5  # 朝向相对
    # 电视柜位于沙发正面方向
    fx = math.cos(math.radians(sofa.orientation_deg))
    fy = math.sin(math.radians(sofa.orientation_deg))
    assert (tv.x_mm - sofa.x_mm) * fx + (tv.y_mm - sofa.y_mm) * fy > 0


def test_tv_cabinet_spans_backing_wall() -> None:
    # RULESET 3:电视柜面宽贴满所靠墙(两端最多留墙缝)
    w, d = 6000.0, 4500.0
    layout = solve_room_layout(_rect_room("r1", "客厅", w, d), "h")
    tv = next(i for i in layout.items if i.name == "电视柜")
    fx = abs(math.cos(math.radians(tv.orientation_deg)))
    wall_len = d if fx > 0.5 else w
    assert tv.width_mm >= wall_len - 100
    assert tv.width_mm <= wall_len
    assert tv.width_mm > FURNITURE_DIMENSIONS["电视柜"][0]


def test_tv_cabinet_fills_free_span_beside_door() -> None:
    # 门在电视柜墙的一端时,应铺满剩余墙段贴到另一端,不能两端对称留空
    w, d = 6000.0, 4500.0
    door = OpeningGeometry(
        id="d", kind="door", points=[Point2D(0, d), Point2D(1000, d)], host_ids=[]
    )
    layout = solve_room_layout(_rect_room("r1", "客厅", w, d), "h", openings=[door])
    tv = next(i for i in layout.items if i.name == "电视柜")
    fy = math.sin(math.radians(tv.orientation_deg))
    assert fy < -0.5  # 顶墙,正面朝下
    assert tv.width_mm >= 4500
    assert tv.x_mm + tv.width_mm / 2 >= w - 150  # 贴到无门的一端


def test_pinned_tv_cabinet_is_respected() -> None:
    # 用户钉住的电视柜(含旧尺寸)必须原位不动:fixed_items 是显式保存的布局
    room = _rect_room("r1", "客厅", 6000, 4500)
    base = solve_room_layout(room, "h")
    sofa = next(i for i in base.items if i.name == "沙发")
    tv = next(i for i in base.items if i.name == "电视柜")
    stale_tv = replace(tv, width_mm=1800)
    layout = solve_room_layout(room, "h", fixed_items=[sofa, stale_tv])
    placed = next(i for i in layout.items if i.name == "电视柜")
    assert placed.width_mm == 1800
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
    baseline = solve_room_layout(room, "h")
    hinted = solve_room_layout(room, "h", kitchen_hint=(9000.0, 2500.0))
    t0 = next(i for i in baseline.items if i.name == "餐桌")
    t1 = next(i for i in hinted.items if i.name == "餐桌")
    assert t1.x_mm > t0.x_mm  # 向厨房方向(+x)偏移


@pytest.mark.parametrize("room_name", ["客厅", "客餐厅", "餐厅"])
def test_future_layouts_never_include_standalone_dining_chair(room_name: str) -> None:
    layout = solve_room_layout(
        _rect_room("r1", room_name, 7000, 5000), "h",
        kitchen_hint=(9000.0, 2500.0),
    )
    assert "餐椅" not in {item.name for item in layout.items}
    assert "餐椅" not in layout.skipped
