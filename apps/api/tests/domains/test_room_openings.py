from app.domains.rendering.control_maps import OpeningGeometry, Point2D, RoomGeometry
from app.domains.rendering.room_openings import (
    distance_to_boundary,
    openings_for_room,
    point_in_polygon,
    room_has_opening,
)


def _l_shape_room() -> RoomGeometry:
    # L 形:bbox 覆盖 (0,0)-(6000,6000),右上 (3000..6000, 3000..6000) 是凹口(邻室区域)
    return RoomGeometry(
        id="L",
        name="客厅",
        room_type="living_room",
        area=27.0,
        polygon=[
            Point2D(0, 0),
            Point2D(6000, 0),
            Point2D(6000, 3000),
            Point2D(3000, 3000),
            Point2D(3000, 6000),
            Point2D(0, 6000),
        ],
    )


def _opening(id_: str, kind: str, p0: Point2D, p1: Point2D) -> OpeningGeometry:
    return OpeningGeometry(id=id_, kind=kind, points=[p0, p1], host_ids=[])


def test_opening_on_boundary_is_attributed() -> None:
    room = _l_shape_room()
    window = _opening("w1", "window", Point2D(1000, 0), Point2D(2000, 0))

    assert [opening.id for opening in openings_for_room(room, [window])] == ["w1"]
    assert room_has_opening(room, [window], "window")


def test_offset_by_half_wall_thickness_is_attributed() -> None:
    # 开口位于墙中心线:距房间轮廓半墙厚(120mm),必须归属(真实数据形态)
    room = _l_shape_room()
    door = _opening("d1", "door", Point2D(1000, -120), Point2D(1900, -120))

    assert room_has_opening(room, [door], "door")


def test_bbox_notch_opening_is_rejected() -> None:
    # 旧 bbox 判定的假阳性:凹口内(邻室)的窗,端点均落在房间 bbox 内,但不贴本房间边界
    room = _l_shape_room()
    neighbor_window = _opening("w9", "window", Point2D(4500, 4500), Point2D(5500, 4500))

    assert openings_for_room(room, [neighbor_window]) == []
    assert not room_has_opening(room, [neighbor_window], "window")


def test_shared_wall_door_attributed_to_both_rooms() -> None:
    # 共墙上的门天然双属:卧室门同时是走廊门
    room_a = RoomGeometry(
        id="a", name="卧室", room_type="bedroom", area=9.0,
        polygon=[Point2D(0, 0), Point2D(3000, 0), Point2D(3000, 3000), Point2D(0, 3000)],
    )
    room_b = RoomGeometry(
        id="b", name="走廊", room_type="hallway", area=6.0,
        polygon=[Point2D(3000, 0), Point2D(5000, 0), Point2D(5000, 3000), Point2D(3000, 3000)],
    )
    door = _opening("d1", "door", Point2D(3000, 1000), Point2D(3000, 1900))

    assert room_has_opening(room_a, [door], "door")
    assert room_has_opening(room_b, [door], "door")


def test_tolerance_boundary() -> None:
    room = _l_shape_room()
    near = _opening("near", "window", Point2D(1000, 250), Point2D(2000, 250))  # 250 ≤ 300
    far = _opening("far", "window", Point2D(1000, 400), Point2D(2000, 400))    # 400 > 300

    ids = {opening.id for opening in openings_for_room(room, [near, far])}

    assert ids == {"near"}


def test_kind_filter_and_degenerate_inputs() -> None:
    room = _l_shape_room()
    window = _opening("w1", "window", Point2D(1000, 0), Point2D(2000, 0))
    assert not room_has_opening(room, [window], "door")  # kind 过滤

    degenerate_room = RoomGeometry(
        id="x", name="", room_type="", area=None,
        polygon=[Point2D(0, 0), Point2D(1000, 0)],  # 不足 3 点
    )
    assert openings_for_room(degenerate_room, [window]) == []

    single_point = OpeningGeometry(id="p", kind="door", points=[Point2D(0, 0)], host_ids=[])
    assert openings_for_room(room, [single_point]) == []  # 不足 2 点的开口


def _square(size: float = 4000.0) -> list[Point2D]:
    return [Point2D(0, 0), Point2D(size, 0), Point2D(size, size), Point2D(0, size)]


def test_point_in_polygon_interior_and_exterior() -> None:
    square = _square()
    assert point_in_polygon(Point2D(2000, 2000), square) is True
    assert point_in_polygon(Point2D(-100, 2000), square) is False
    assert point_in_polygon(Point2D(5000, 2000), square) is False


def test_point_in_polygon_winding_order_independent() -> None:
    ccw = _square()
    cw = list(reversed(_square()))
    assert point_in_polygon(Point2D(2000, 2000), ccw) is True
    assert point_in_polygon(Point2D(2000, 2000), cw) is True


def test_point_in_polygon_boundary_counts_as_inside() -> None:
    square = _square()
    assert point_in_polygon(Point2D(0, 2000), square) is True   # 左边界上
    assert point_in_polygon(Point2D(0, 0), square) is True       # 顶点上


def test_point_in_polygon_concave_notch_is_outside() -> None:
    # L 形凹口(右上 3000..6000 见 _l_shape_room):凹口内的点在多边形外
    room = _l_shape_room()
    assert point_in_polygon(Point2D(4500, 4500), room.polygon) is False  # 凹口内
    assert point_in_polygon(Point2D(1500, 1500), room.polygon) is True   # 实体臂内


def test_point_in_polygon_degenerate_returns_false() -> None:
    assert point_in_polygon(Point2D(0, 0), [Point2D(0, 0), Point2D(1000, 0)]) is False


def test_distance_to_boundary_matches_nearest_edge() -> None:
    square = _square()
    # (1000,2000) 距左边界 1000
    assert distance_to_boundary(Point2D(1000, 2000), square) == 1000.0
