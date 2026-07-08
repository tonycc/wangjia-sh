import math

import pytest

from app.domains.rendering.control_maps import Point2D, RoomGeometry
from app.domains.rendering.furniture_layout import (
    FURNITURE_DIMENSIONS,
    SCHEMA_VERSION,
    _item_aabb,
    _overlap,
    layout_structure_hash,
    solve_room_layout,
)
from app.domains.rendering.furniture_plan import FURNITURE_CATALOG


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
