import math

from app.domains.rendering.control_maps import OpeningGeometry, Point2D, RoomGeometry, SpatialModel
from app.domains.rendering.perspective import (
    Camera,
    build_room_edges,
    camera_for_room,
    project_point,
    render_room_wireframe,
)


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


def test_render_room_wireframe_produces_png_with_lines() -> None:
    png = render_room_wireframe(_square_room_model(), "living_room", width=512, height=512)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"          # PNG signature
    assert len(png) > 100


def test_render_room_wireframe_no_rooms_is_blank_png() -> None:
    empty = SpatialModel(rooms=[], walls=[], openings=[], structural_elements=[])
    png = render_room_wireframe(empty, "anything", width=256, height=256)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"           # valid (blank) PNG when no rooms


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
