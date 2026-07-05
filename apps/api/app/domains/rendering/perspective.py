import math
from dataclasses import dataclass

from app.domains.rendering.control_maps import (
    RasterCanvas,
    RoomGeometry,
    SpatialModel,
    select_target_room,
)
from app.domains.rendering.room_openings import openings_for_room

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
    if right == (0.0, 0.0, 0.0):
        # view direction parallel to `up`: fall back to an alternate up axis so
        # the basis stays well-defined instead of collapsing every point to centre.
        right = _normalize(_cross(forward, (0.0, 0.0, 1.0)))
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


Edge = tuple[Vec3, Vec3]


def _opening_height_range(kind: str, ceiling_height: float) -> tuple[float, float]:
    if kind == "window":
        return 0.9, min(2.2, ceiling_height)
    return 0.0, min(2.1, ceiling_height)  # door / opening / default


def build_room_edges(
    model: SpatialModel, room_type: str, ceiling_height: float = 2.8,
    room_id: str | None = None,
) -> list[Edge]:
    """Crude 3D wireframe of the target room: floor + ceiling loops, vertical posts,
    and rectangles for openings (doors/windows) that lie on the room boundary.
    2D mm coords map to 3D meters: (x/1000, height, y/1000)."""
    room = select_target_room(model.rooms, room_id, room_type)
    if room is None or len(room.polygon) < 3:
        return []
    floor = [(p.x / 1000, 0.0, p.y / 1000) for p in room.polygon]
    ceiling = [(p.x / 1000, ceiling_height, p.y / 1000) for p in room.polygon]
    edges: list[Edge] = []
    n = len(floor)
    for i in range(n):
        edges.append((floor[i], floor[(i + 1) % n]))
        edges.append((ceiling[i], ceiling[(i + 1) % n]))
        edges.append((floor[i], ceiling[i]))

    # 门窗归属走共享贴边判定(room_openings),与 prompt 计数同口径——图文一致。
    # points[0]/points[-1] are the opening's segment endpoints; for some
    # mock-mesh inputs these are the whole wall's endpoints, so the rect may
    # span the full wall — placement on the right wall is correct, width is
    # approximate.
    for opening in openings_for_room(room, model.openings):
        a, b = opening.points[0], opening.points[-1]
        low, high = _opening_height_range(opening.kind, ceiling_height)
        rect = [
            (a.x / 1000, low, a.y / 1000),
            (b.x / 1000, low, b.y / 1000),
            (b.x / 1000, high, b.y / 1000),
            (a.x / 1000, high, a.y / 1000),
        ]
        for i in range(4):
            edges.append((rect[i], rect[(i + 1) % 4]))
    return edges


def camera_for_room(
    room: RoomGeometry, width: int, height: int,
    eye_height: float = 1.5, fov_deg: float = 72.0,
) -> Camera:
    """Place an eye-level camera in a corner aimed at the room centroid.

    Aiming at the centroid (rather than the far wall) keeps the room centred in
    frame; the wide FOV captures more of the shell from inside. A single view
    still only shows ~2-3 walls — openings on the other walls won't appear.
    """
    xs = [p.x / 1000 for p in room.polygon]
    zs = [p.y / 1000 for p in room.polygon]
    min_x, max_x = min(xs), max(xs)
    min_z, max_z = min(zs), max(zs)
    eye = (
        min_x + (max_x - min_x) * 0.12,
        eye_height,
        min_z + (max_z - min_z) * 0.12,
    )
    target = ((min_x + max_x) / 2, eye_height * 0.8, (min_z + max_z) / 2)
    return Camera(
        eye=eye, target=target, up=(0.0, 1.0, 0.0),
        fov_horizontal_rad=math.radians(fov_deg), width=width, height=height,
    )


def render_room_wireframe(
    model: SpatialModel, room_type: str, width: int = 1280, height: int = 1280,
    ceiling_height: float = 2.8, room_id: str | None = None,
) -> bytes | None:
    """Render the target room's 3D wireframe to a black-on-white line PNG.
    Returns None when the target room cannot be found."""
    room = select_target_room(model.rooms, room_id, room_type)
    if room is None:
        return None
    canvas = RasterCanvas(width, height, (255, 255, 255))
    camera = camera_for_room(room, width, height, eye_height=1.5)
    for start, end in build_room_edges(model, room_type, ceiling_height, room_id=room_id):
        p_start = project_point(start, camera)
        p_end = project_point(end, camera)
        if p_start is not None and p_end is not None:
            canvas.draw_line(p_start, p_end, (0, 0, 0), thickness=3)
    return canvas.to_png()
