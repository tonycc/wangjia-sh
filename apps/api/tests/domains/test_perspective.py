import math

from app.domains.rendering.perspective import Camera, project_point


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
