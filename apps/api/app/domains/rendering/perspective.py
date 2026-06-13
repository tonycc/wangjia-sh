import math
from dataclasses import dataclass

Vec3 = tuple[float, float, float]


def _sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _normalize(a: Vec3) -> Vec3:
    length = math.sqrt(_dot(a, a))
    if length == 0.0:
        return (0.0, 0.0, 0.0)
    return (a[0] / length, a[1] / length, a[2] / length)


@dataclass(frozen=True)
class Camera:
    eye: Vec3
    target: Vec3
    up: Vec3
    fov_horizontal_rad: float
    width: int
    height: int


def project_point(point: Vec3, camera: Camera) -> tuple[int, int] | None:
    """Project a 3D world point to 2D pixel coords. None if behind the camera."""
    forward = _normalize(_sub(camera.target, camera.eye))
    right = _normalize(_cross(forward, camera.up))
    true_up = _cross(right, forward)

    d = _sub(point, camera.eye)
    xc = _dot(d, right)
    yc = _dot(d, true_up)
    zc = _dot(d, forward)
    if zc <= 1e-6:
        return None

    tan_half = math.tan(camera.fov_horizontal_rad / 2.0)
    aspect = camera.width / camera.height

    ndc_x = (xc / zc) / tan_half
    ndc_y = (yc / zc) * aspect / tan_half

    px = round((ndc_x + 1.0) / 2.0 * camera.width)
    py = round((1.0 - ndc_y) / 2.0 * camera.height)
    return px, py
