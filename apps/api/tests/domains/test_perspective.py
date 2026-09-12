import math

import pytest

from app.domains.rendering.control_maps import OpeningGeometry, Point2D, RoomGeometry, SpatialModel
from app.domains.rendering.furniture_layout import FurnitureItem, FurnitureLayout
from app.domains.rendering.perspective import (
    Camera,
    CameraObstacle,
    CameraPlacementError,
    build_room_edges,
    camera_for_room,
    camera_obstacles_for_layout,
    furniture_screen_spots,
    preview_placeholder_camera_xy,
    project_point,
    render_room_wireframe,
    validate_user_camera,
    validate_user_camera_xy,
)
from app.domains.rendering.room_openings import distance_to_boundary, point_in_polygon


def _eye_mm(cam: Camera) -> Point2D:
    return Point2D(cam.eye[0] * 1000, cam.eye[2] * 1000)


def _target_mm(cam: Camera) -> Point2D:
    return Point2D(cam.target[0] * 1000, cam.target[2] * 1000)


def _camera() -> Camera:
    return Camera(
        eye=(0.0, 0.0, 0.0),
        target=(0.0, 0.0, 1.0),
        up=(0.0, 1.0, 0.0),
        fov_horizontal_rad=math.radians(60),
        width=200,
        height=200,
    )


def test_point_straight_ahead_projects_to_center() -> None:
    px, py = project_point((0.0, 0.0, 5.0), _camera())
    assert abs(px - 100) <= 1
    assert abs(py - 100) <= 1


def test_point_behind_camera_returns_none() -> None:
    assert project_point((0.0, 0.0, -5.0), _camera()) is None


def test_higher_world_point_projects_higher_in_image() -> None:
    # +y in world should map to a smaller py (closer to top of image)
    _, py_low = project_point((0.0, 0.0, 5.0), _camera())
    _, py_high = project_point((0.0, 1.0, 5.0), _camera())
    assert py_high < py_low


def test_horizontal_offsets_are_symmetric_about_center() -> None:
    px_a, _ = project_point((0.5, 0.0, 5.0), _camera())
    px_b, _ = project_point((-0.5, 0.0, 5.0), _camera())
    assert (px_a - 100) == -(px_b - 100)
    assert px_a != px_b


def test_furniture_spots_use_the_frozen_full_camera_contract() -> None:
    room = _square_room_model().rooms[0]
    item = FurnitureItem(
        slot_id="living:central:0",
        name="茶几",
        role="central",
        x_mm=3000.0,
        y_mm=1700.0,
        width_mm=1200,
        depth_mm=600,
        height_mm=450,
        orientation_deg=0.0,
    )
    camera_xy = ((500.0, 1500.0), (3500.0, 1500.0))
    camera = Camera(
        eye=(0.5, 1.8, 1.5),
        target=(3.5, 0.9, 1.5),
        up=(0.0, 1.0, 0.0),
        fov_horizontal_rad=math.radians(52.0),
        width=400,
        height=300,
    )
    expected = project_point((3.0, 0.4, 1.7), camera)
    assert expected is not None

    spots = furniture_screen_spots(
        room,
        [item],
        400,
        300,
        camera_xy=camera_xy,
        camera_eye_height_m=1.8,
        camera_target_height_m=0.9,
        camera_fov_horizontal_deg=52.0,
    )

    assert len(spots) == 1
    assert spots[0].norm_x == expected[0] / 400
    assert spots[0].norm_y == expected[1] / 300


def _square_room_model(openings=None) -> SpatialModel:
    room = RoomGeometry(
        id="r1", name="客厅", room_type="living_room", area=12.0,
        polygon=[Point2D(0, 0), Point2D(4000, 0), Point2D(4000, 3000), Point2D(0, 3000)],
    )
    return SpatialModel(rooms=[room], walls=[], openings=openings or [], structural_elements=[])


def test_build_room_edges_shell_has_floor_ceiling_posts() -> None:
    edges = build_room_edges(_square_room_model(), "living_room", ceiling_height=2.8)
    # 4 floor + 4 ceiling + 4 vertical posts
    assert len(edges) == 12
    floor_y = {round(a[1], 3) for a, b in edges} | {round(b[1], 3) for a, b in edges}
    assert 0.0 in floor_y and 2.8 in floor_y


def test_build_room_edges_includes_opening_rect() -> None:
    window = OpeningGeometry(
        id="w1", kind="window",
        points=[Point2D(4000, 1000), Point2D(4000, 2000)], host_ids=[],
    )
    edges = build_room_edges(_square_room_model([window]), "living_room", ceiling_height=2.8)
    assert len(edges) == 16  # shell 12 + window rect 4


def test_build_room_edges_uses_opening_snapshot_vertical_range() -> None:
    floor_window = OpeningGeometry(
        id="w-floor",
        kind="window",
        points=[Point2D(4000, 1000), Point2D(4000, 2000)],
        host_ids=[],
        raw_type="FloorWindow",
        subtype="FloorWindow",
        sill_mm=0.0,
        head_mm=2300.0,
    )

    edges = build_room_edges(
        _square_room_model([floor_window]),
        "living_room",
        ceiling_height=2.8,
    )
    opening_edges = edges[-4:]
    opening_heights = {
        round(point[1], 3)
        for edge in opening_edges
        for point in edge
    }

    assert opening_heights == {0.0, 2.3}


def test_build_room_edges_no_rooms_returns_empty() -> None:
    empty = SpatialModel(rooms=[], walls=[], openings=[], structural_elements=[])
    assert build_room_edges(empty, "anything", ceiling_height=2.8) == []


def test_build_room_edges_unknown_room_type_falls_back_to_first_room() -> None:
    # a user-renamed scene won't match the room's room_type/name; still draw a shell
    edges = build_room_edges(_square_room_model(), "no_such_room_xyz", ceiling_height=2.8)
    assert len(edges) == 12


def test_camera_for_room_eye_inside_bbox_at_eye_height() -> None:
    room = _square_room_model().rooms[0]
    cam = camera_for_room(room, width=1280, height=1280)
    assert abs(cam.eye[1] - 1.5) < 1e-6           # eye height 1.5m
    assert 0.0 <= cam.eye[0] <= 4.0               # within room x (meters)
    assert 0.0 <= cam.eye[2] <= 3.0               # within room z (meters)
    assert cam.width == 1280 and cam.height == 1280


def _l_shape_notch_bottom_left() -> RoomGeometry:
    # 凹口在左下 (x<3000, y<3000);旧相机 bbox 角落 12% = (720,720) 恰落在凹口内(墙外)
    return RoomGeometry(
        id="L", name="客厅", room_type="living_room", area=27.0,
        polygon=[
            Point2D(3000, 0), Point2D(6000, 0), Point2D(6000, 6000),
            Point2D(0, 6000), Point2D(0, 3000), Point2D(3000, 3000),
        ],
    )


def test_camera_eye_and_target_inside_l_shaped_room() -> None:
    room = _l_shape_notch_bottom_left()
    # 旧实现的 eye 落点(720,720)确实在墙外——回归的对照
    assert point_in_polygon(Point2D(720, 720), room.polygon) is False

    cam = camera_for_room(room, width=1280, height=1280)

    assert point_in_polygon(_eye_mm(cam), room.polygon) is True
    assert point_in_polygon(_target_mm(cam), room.polygon) is True
    # eye 保持墙间距下限(clearance = min(300, deepest*0.8);大房间取 300)
    assert distance_to_boundary(_eye_mm(cam), room.polygon) >= 300.0


def test_camera_target_inside_u_shaped_room() -> None:
    # U 形开口朝上:bbox 质心(3000,3000)落在开口缺槽内(墙外)——旧 target 出界
    room = RoomGeometry(
        id="U", name="客厅", room_type="living_room", area=28.0,
        polygon=[
            Point2D(0, 0), Point2D(6000, 0), Point2D(6000, 6000), Point2D(4000, 6000),
            Point2D(4000, 2000), Point2D(2000, 2000), Point2D(2000, 6000), Point2D(0, 6000),
        ],
    )
    assert point_in_polygon(Point2D(3000, 3000), room.polygon) is False

    cam = camera_for_room(room, width=1280, height=1280)

    assert point_in_polygon(_target_mm(cam), room.polygon) is True
    assert point_in_polygon(_eye_mm(cam), room.polygon) is True


def test_camera_square_room_eye_distinct_from_target() -> None:
    room = _square_room_model().rooms[0]
    cam = camera_for_room(room, width=1280, height=1280)
    assert point_in_polygon(_eye_mm(cam), room.polygon) is True
    assert math.dist(
        (cam.eye[0], cam.eye[2]), (cam.target[0], cam.target[2])
    ) > 0.5  # eye≠target,forward 有定义


def test_camera_small_room_eye_still_inside() -> None:
    # ~0.64 m² 小房间:clearance 降档后仍有内点
    room = RoomGeometry(
        id="s", name="储物", room_type="storage", area=0.64,
        polygon=[Point2D(0, 0), Point2D(800, 0), Point2D(800, 800), Point2D(0, 800)],
    )
    cam = camera_for_room(room, width=1280, height=1280)
    assert point_in_polygon(_eye_mm(cam), room.polygon) is True


def test_camera_for_room_is_deterministic() -> None:
    room = _l_shape_notch_bottom_left()
    first = camera_for_room(room, width=1280, height=1280)
    second = camera_for_room(room, width=1280, height=1280)
    assert first.eye == second.eye
    assert first.target == second.target


def test_camera_override_maps_world_mm_exactly() -> None:
    # 用户机位(小程序 3D 预览选定):平面坐标精确采用,高度/FOV 仍为冻结配方值
    room = _square_room_model().rooms[0]
    cam = camera_for_room(
        room, width=1280, height=1280,
        override_xy=((1000.0, 500.0), (3000.0, 2500.0)),
    )
    assert cam.eye == (1.0, 1.5, 0.5)
    assert cam.target[0] == 3.0 and cam.target[2] == 2.5
    assert abs(cam.target[1] - 1.2) < 1e-9  # eye_height*0.8,浮点近似
    # FOV 现按 eye→target 距离自适应(此处 d≈2828mm 落中间档),不再固定 60°
    assert math.radians(60) < cam.fov_horizontal_rad < math.radians(86)


def test_adaptive_fov_widens_for_small_rooms() -> None:
    from app.domains.rendering.perspective import _adaptive_fov_deg

    assert _adaptive_fov_deg(1000, 60) == 86.0  # 相机贴脸(小房间)→ 最广
    assert _adaptive_fov_deg(4000, 60) == 60.0  # 退得开(大房间)→ base
    mid = _adaptive_fov_deg(2550, 60)  # 中间距离 → 插值
    assert 60.0 < mid < 86.0


def test_camera_override_outside_room_falls_back_to_heuristic() -> None:
    room = _square_room_model().rooms[0]
    fallback = camera_for_room(room, width=1280, height=1280)
    cam = camera_for_room(
        room, width=1280, height=1280,
        override_xy=((-500.0, -500.0), (2000.0, 1500.0)),  # eye 在房外
    )
    assert cam == fallback


def test_camera_override_degenerate_separation_falls_back() -> None:
    room = _square_room_model().rooms[0]
    fallback = camera_for_room(room, width=1280, height=1280)
    cam = camera_for_room(
        room, width=1280, height=1280,
        override_xy=((2000.0, 1500.0), (2100.0, 1500.0)),  # 间距 100mm < 300mm
    )
    assert cam == fallback


def test_camera_override_rejects_sightline_crossing_concave_notch() -> None:
    room = RoomGeometry(
        id="notch",
        name="次卧",
        room_type="bedroom",
        area=9.0,
        polygon=[
            Point2D(0, 0),
            Point2D(2380, 0),
            Point2D(2380, 1100),
            Point2D(2460, 1100),
            Point2D(2460, 0),
            Point2D(5000, 0),
            Point2D(5000, 2000),
            Point2D(0, 2000),
        ],
    )

    reason = validate_user_camera_xy(
        ((500.0, 1000.0), (4500.0, 1000.0)),
        room.polygon,
    )

    assert reason == "机位视线穿过目标房间边界"


def test_camera_for_room_avoids_high_furniture_obstacle() -> None:
    room = RoomGeometry(
        id="bedroom",
        name="次卧",
        room_type="bedroom",
        area=24.0,
        polygon=[
            Point2D(0, 0),
            Point2D(6000, 0),
            Point2D(6000, 4000),
            Point2D(0, 4000),
        ],
    )
    wardrobe = CameraObstacle(
        polygon=[
            Point2D(3200, 800),
            Point2D(3800, 800),
            Point2D(3800, 3200),
            Point2D(3200, 3200),
        ],
        bottom_mm=0,
        top_mm=2200,
    )

    cam = camera_for_room(room, 1280, 1280, obstacles=[wardrobe])
    camera_xy = (
        (_eye_mm(cam).x, _eye_mm(cam).y),
        (_target_mm(cam).x, _target_mm(cam).y),
    )

    assert validate_user_camera_xy(camera_xy, room.polygon, [wardrobe]) is None


def test_preview_placeholder_camera_falls_back_when_room_is_packed() -> None:
    """卫生间等密铺房间没有可出图安全机位时，预览仍须给出占位机位。"""
    room = RoomGeometry(
        id="241",
        name="卫生间",
        room_type="bathroom",
        area=4.0,
        polygon=[
            Point2D(0, 0),
            Point2D(2000, 0),
            Point2D(2000, 2000),
            Point2D(0, 2000),
        ],
    )
    fixture = CameraObstacle(
        polygon=[
            Point2D(50, 50),
            Point2D(1950, 50),
            Point2D(1950, 1950),
            Point2D(50, 1950),
        ],
        bottom_mm=0,
        top_mm=2200,
    )

    try:
        camera_for_room(room, 960, 1280, obstacles=[fixture])
        raise AssertionError("packed bathroom should have no safe render camera")
    except CameraPlacementError:
        pass

    camera_xy, validated = preview_placeholder_camera_xy(
        room,
        width=960,
        height=1280,
        obstacles=[fixture],
    )
    assert validated is False
    (eye_x, eye_y), (target_x, target_y) = camera_xy
    assert point_in_polygon(Point2D(eye_x, eye_y), room.polygon)
    assert point_in_polygon(Point2D(target_x, target_y), room.polygon)


def test_camera_override_rejects_high_furniture_in_sightline() -> None:
    room = RoomGeometry(
        id="bedroom",
        name="次卧",
        room_type="bedroom",
        area=24.0,
        polygon=[
            Point2D(0, 0),
            Point2D(6000, 0),
            Point2D(6000, 4000),
            Point2D(0, 4000),
        ],
    )
    wardrobe = CameraObstacle(
        polygon=[
            Point2D(3200, 800),
            Point2D(3800, 800),
            Point2D(3800, 3200),
            Point2D(3200, 3200),
        ],
        bottom_mm=0,
        top_mm=2200,
    )

    reason = validate_user_camera_xy(
        ((1000.0, 2000.0), (5000.0, 2000.0)),
        room.polygon,
        [wardrobe],
    )

    assert reason == "机位视线被高家具或结构件遮挡"


def test_layout_camera_obstacle_uses_resolved_base_elevation() -> None:
    item = FurnitureItem(
        slot_id="room:fixture:0",
        name="wall shelf",
        role="storage",
        x_mm=1000,
        y_mm=1000,
        width_mm=800,
        depth_mm=300,
        height_mm=500,
        orientation_deg=0,
        base_elevation_mm=900,
    )
    layout = FurnitureLayout(
        room_id="room",
        items=[item],
        structure_hash="structure",
        origin_world_x=0,
        origin_world_y=0,
    )

    obstacle = camera_obstacles_for_layout(layout)[0]

    assert obstacle.bottom_mm == 900
    assert obstacle.top_mm == 1400


@pytest.mark.parametrize(
    ("target_height_mm", "expected"),
    [(1000, None), (1600, "机位视线被高家具或结构件遮挡")],
)
def test_sightline_can_pass_below_wall_mounted_furniture(
    target_height_mm: float, expected: str | None,
) -> None:
    layout = FurnitureLayout(
        room_id="room", structure_hash="structure", origin_world_x=0, origin_world_y=0,
        items=[FurnitureItem(
            slot_id="room:storage:0", name="吊柜", role="storage",
            x_mm=2200, y_mm=1500, width_mm=800, depth_mm=600, height_mm=500,
            orientation_deg=0, base_elevation_mm=1600,
        )],
    )

    reason = validate_user_camera(
        ((500, 1500), (3500, 1500)), _square_room_model().rooms[0].polygon,
        eye_height_mm=1800, target_height_mm=target_height_mm, fov_horizontal_deg=68,
        obstacles=camera_obstacles_for_layout(layout),
    )

    assert reason == expected


def test_render_wireframe_l_shaped_room_has_black_lines() -> None:
    room = _l_shape_notch_bottom_left()
    model = SpatialModel(rooms=[room], walls=[], openings=[], structural_elements=[])
    png = render_room_wireframe(model, "living_room", width=256, height=256)
    assert png is not None
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(png) > 200  # 非空白画布(内点相机能投影出墙线)


def test_render_room_wireframe_produces_png_with_lines() -> None:
    png = render_room_wireframe(_square_room_model(), "living_room", width=512, height=512)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"          # PNG signature
    assert len(png) > 100


def test_render_room_wireframe_no_rooms_returns_none() -> None:
    empty = SpatialModel(rooms=[], walls=[], openings=[], structural_elements=[])
    result = render_room_wireframe(empty, "anything", width=256, height=256)
    assert result is None


def test_project_point_basis_stays_defined_when_view_parallel_to_up() -> None:
    cam = Camera(
        eye=(0.0, 0.0, 0.0), target=(0.0, 5.0, 0.0), up=(0.0, 1.0, 0.0),
        fov_horizontal_rad=math.radians(60), width=200, height=200,
    )
    a = project_point((1.0, 5.0, 0.0), cam)
    b = project_point((-1.0, 5.0, 0.0), cam)
    assert a is not None and b is not None
    assert a != b  # basis did not collapse every point to centre


def test_build_room_edges_selects_room_by_id() -> None:
    small = RoomGeometry(
        id="A", name="x", room_type="x", area=None,
        polygon=[Point2D(0, 0), Point2D(2000, 0), Point2D(2000, 2000), Point2D(0, 2000)],
    )
    big = RoomGeometry(
        id="B", name="y", room_type="y", area=None,
        polygon=[Point2D(0, 0), Point2D(6000, 0), Point2D(6000, 4000), Point2D(0, 4000)],
    )
    model = SpatialModel(rooms=[small, big], walls=[], openings=[], structural_elements=[])
    edges_a = build_room_edges(model, "irrelevant", room_id="A")
    edges_b = build_room_edges(model, "irrelevant", room_id="B")
    max_x_a = max(max(e[0][0], e[1][0]) for e in edges_a)
    max_x_b = max(max(e[0][0], e[1][0]) for e in edges_b)
    assert round(max_x_a, 1) == 2.0   # room A is 2m wide
    assert round(max_x_b, 1) == 6.0   # room B is 6m wide
