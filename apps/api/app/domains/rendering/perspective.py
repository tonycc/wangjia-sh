import math
from dataclasses import dataclass

from app.domains.rendering.control_maps import Point2D, RasterCanvas, RoomGeometry, SpatialModel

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


def _normalize_room_type(value: str) -> str:
    return value.replace("_", "").replace(" ", "").casefold()


def _select_room(rooms: list[RoomGeometry], room_type: str) -> RoomGeometry | None:
    if not rooms:
        return None
    target = _normalize_room_type(room_type)
    if not target:
        return rooms[0]
    for room in rooms:
        if _normalize_room_type(room.room_type) == target:
            return room
    for room in rooms:
        if _normalize_room_type(room.name) == target:
            return room
    # No exact match (e.g. a user-renamed scene vs the mock room's "未命名"):
    # fall back to the first room so we still draw a wireframe, matching
    # RenderPromptBuilder._select_room's behaviour. (Multi-room data should match
    # by room_type/name; index-based matching is a future refinement.)
    return rooms[0]


def _dist_point_to_segment(p: Point2D, a: Point2D, b: Point2D) -> float:
    abx, aby = b.x - a.x, b.y - a.y
    apx, apy = p.x - a.x, p.y - a.y
    denom = abx * abx + aby * aby
    t = 0.0 if denom == 0 else max(0.0, min(1.0, (apx * abx + apy * aby) / denom))
    cx, cy = a.x + t * abx, a.y + t * aby
    return math.hypot(p.x - cx, p.y - cy)


def _point_near_polygon(point: Point2D, polygon: list[Point2D], tol: float) -> bool:
    n = len(polygon)
    return any(
        _dist_point_to_segment(point, polygon[i], polygon[(i + 1) % n]) <= tol
        for i in range(n)
    )


def _opening_height_range(kind: str, ceiling_height: float) -> tuple[float, float]:
    if kind == "window":
        return 0.9, min(2.2, ceiling_height)
    return 0.0, min(2.1, ceiling_height)  # door / opening / default


def build_room_edges(
    model: SpatialModel, room_type: str, ceiling_height: float = 2.8
) -> list[Edge]:
    """Crude 3D wireframe of the target room: floor + ceiling loops, vertical posts,
    and rectangles for openings (doors/windows) that lie on the room boundary.
    2D mm coords map to 3D meters: (x/1000, height, y/1000)."""
    room = _select_room(model.rooms, room_type)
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

    for opening in model.openings:
        if len(opening.points) < 2:
            continue
        # points[0]/points[-1] are the opening's segment endpoints; for some
        # mock-mesh inputs these are the whole wall's endpoints, so the rect may
        # span the full wall — placement on the right wall is correct, width is
        # approximate.
        a, b = opening.points[0], opening.points[-1]
        if not (
            _point_near_polygon(a, room.polygon, 300.0)
            and _point_near_polygon(b, room.polygon, 300.0)
        ):
            continue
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
    ceiling_height: float = 2.8,
) -> bytes:
    """Render the target room's 3D wireframe to a black-on-white line PNG."""
    room = _select_room(model.rooms, room_type)
    canvas = RasterCanvas(width, height, (255, 255, 255))
    if room is None:
        return canvas.to_png()
    camera = camera_for_room(room, width, height, eye_height=1.5)
    for start, end in build_room_edges(model, room_type, ceiling_height):
        p_start = project_point(start, camera)
        p_end = project_point(end, camera)
        if p_start is not None and p_end is not None:
            canvas.draw_line(p_start, p_end, (0, 0, 0), thickness=3)
    return canvas.to_png()
