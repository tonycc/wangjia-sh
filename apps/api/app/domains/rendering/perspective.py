from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.domains.rendering.control_maps import (
    Point2D,
    RasterCanvas,
    RoomGeometry,
    SpatialModel,
    opening_height_range_m,
    select_target_room,
)
from app.domains.rendering.placement_rules import vertical_interval_mm
from app.domains.rendering.room_openings import (
    distance_to_boundary,
    openings_for_room,
    point_in_polygon,
)

if TYPE_CHECKING:
    from app.domains.rendering.furniture_layout import FurnitureLayout

# 相机内点采样(OPT1-12):bbox 上固定网格,取到边界最深的内点。固定分辨率保证
# 同房间恒同相机——正式 L1 基线可复现的前提(随代码版本冻结,不进 settings)。
_INTERIOR_GRID = 32
_MIN_WALL_CLEARANCE_MM = 300.0

logger = logging.getLogger(__name__)

# 小程序选定机位覆盖:((eye_x,eye_y),(target_x,target_y)),世界毫米平面坐标。
# 高度与 FOV 不随覆盖变(1.5m 平视、60° 水平≈30mm 等效,人眼自然不夸张),只覆盖平面构图。
CameraXY = tuple[tuple[float, float], tuple[float, float]]
_MIN_OVERRIDE_SEPARATION_MM = 300.0  # eye/target 过近则 forward 退化
_SIGHTLINE_SAMPLE_STEP_MM = 50.0
_EYE_OBSTACLE_CLEARANCE_MM = 180.0
_SIGHTLINE_OBSTACLE_CLEARANCE_MM = 120.0
_CAMERA_EYE_HEIGHT_MM = 1500.0
_CAMERA_TARGET_HEIGHT_MM = 1200.0
USER_CAMERA_EYE_HEIGHT_RANGE_MM = (1200.0, 2300.0)
USER_CAMERA_TARGET_HEIGHT_RANGE_MM = (300.0, 1800.0)
USER_CAMERA_FOV_RANGE_DEG = (50.0, 74.0)
CAMERA_CONTRACT_VERSION = "camera-contract-v2"
SUPPORTED_CAMERA_CONTRACT_VERSIONS = frozenset({CAMERA_CONTRACT_VERSION})


@dataclass(frozen=True)
class CameraObstacle:
    polygon: list[Point2D]
    bottom_mm: float
    top_mm: float
    allow_target_inside: bool = False


class CameraPlacementError(ValueError):
    pass


def _point_segment_distance(point: Point2D, a: Point2D, b: Point2D) -> float:
    dx, dy = b.x - a.x, b.y - a.y
    length_sq = dx * dx + dy * dy
    if length_sq < 1e-9:
        return math.dist((point.x, point.y), (a.x, a.y))
    ratio = max(
        0.0,
        min(1.0, ((point.x - a.x) * dx + (point.y - a.y) * dy) / length_sq),
    )
    return math.dist(
        (point.x, point.y),
        (a.x + ratio * dx, a.y + ratio * dy),
    )


def _point_polygon_clearance(point: Point2D, polygon: list[Point2D]) -> float:
    if point_in_polygon(point, polygon):
        return 0.0
    return min(
        _point_segment_distance(point, polygon[index], polygon[(index + 1) % len(polygon)])
        for index in range(len(polygon))
    )


def _sample_segment(eye: Point2D, target: Point2D) -> list[tuple[float, Point2D]]:
    distance = math.dist((eye.x, eye.y), (target.x, target.y))
    sample_count = max(1, math.ceil(distance / _SIGHTLINE_SAMPLE_STEP_MM))
    return [
        (
            index / sample_count,
            Point2D(
                eye.x + (target.x - eye.x) * index / sample_count,
                eye.y + (target.y - eye.y) * index / sample_count,
            ),
        )
        for index in range(sample_count + 1)
    ]


def camera_obstacles_for_layout(layout: FurnitureLayout) -> list[CameraObstacle]:
    obstacles: list[CameraObstacle] = []
    for item in layout.items:
        if item.required_category == "rug" and 0 < item.height_mm <= 30:
            continue
        theta = math.radians(item.orientation_deg)
        normal = (math.cos(theta), math.sin(theta))
        tangent = (-normal[1], normal[0])
        half_depth = item.depth_mm / 2
        half_width = item.width_mm / 2
        center_x = layout.origin_world_x + item.x_mm
        center_y = layout.origin_world_y + item.y_mm
        polygon = [
            Point2D(
                center_x + normal[0] * depth_sign * half_depth
                + tangent[0] * width_sign * half_width,
                center_y + normal[1] * depth_sign * half_depth
                + tangent[1] * width_sign * half_width,
            )
            for depth_sign, width_sign in ((-1, -1), (1, -1), (1, 1), (-1, 1))
        ]
        bottom_mm, top_mm = vertical_interval_mm(item)
        if item.sofa_geometry is not None:
            polygon = [Point2D(
                center_x + tangent[0] * u + normal[0] * v,
                center_y + tangent[1] * u + normal[1] * v,
            ) for u, v in item.sofa_geometry.local_points()]
        obstacles.append(
            CameraObstacle(
                polygon=polygon,
                bottom_mm=bottom_mm,
                top_mm=top_mm,
                allow_target_inside=True,
            )
        )
    return obstacles


def _wall_camera_obstacles(model: SpatialModel, room: RoomGeometry) -> list[CameraObstacle]:
    """将真实墙厚和门窗切洞转为障碍；采样曲线按相邻点逐段处理。"""
    if len(room.polygon) < 3:
        return []
    min_x = min(point.x for point in room.polygon) - _EYE_OBSTACLE_CLEARANCE_MM
    max_x = max(point.x for point in room.polygon) + _EYE_OBSTACLE_CLEARANCE_MM
    min_y = min(point.y for point in room.polygon) - _EYE_OBSTACLE_CLEARANCE_MM
    max_y = max(point.y for point in room.polygon) + _EYE_OBSTACLE_CLEARANCE_MM
    wall_height = 2800.0
    obstacles: list[CameraObstacle] = []
    for wall in model.walls:
        thickness = wall.thickness if wall.thickness and wall.thickness > 0 else 240.0
        half = thickness / 2
        for start, end in zip(wall.points, wall.points[1:], strict=False):
            length = math.hypot(end.x - start.x, end.y - start.y)
            if length < 1e-3 or (
                max(start.x, end.x) + thickness < min_x
                or min(start.x, end.x) - thickness > max_x
                or max(start.y, end.y) + thickness < min_y
                or min(start.y, end.y) - thickness > max_y
            ):
                continue
            ux, uy = (end.x - start.x) / length, (end.y - start.y) / length
            holes: list[tuple[float, float, float, float]] = []
            for opening in model.openings:
                if len(opening.points) < 2 or (
                    opening.host_ids and wall.id not in opening.host_ids
                ):
                    continue
                midpoint = Point2D(
                    (opening.points[0].x + opening.points[-1].x) / 2,
                    (opening.points[0].y + opening.points[-1].y) / 2,
                )
                if abs(
                    -(midpoint.x - start.x) * uy + (midpoint.y - start.y) * ux
                ) > max(thickness, 200.0):
                    continue
                along = [
                    (point.x - start.x) * ux + (point.y - start.y) * uy
                    for point in opening.points
                ]
                left, right = max(0.0, min(along)), min(length, max(along))
                if right - left < 1.0:
                    continue
                # 开口跨采样段时也切掉端头搭接，不能在门洞中补回一道短墙。
                if left <= 1e-3:
                    left = -half
                if right >= length - 1e-3:
                    right = length + half
                low, high = opening_height_range_m(opening, wall_height / 1000)
                holes.append((left, right, low * 1000, high * 1000))
            # 与小程序实体墙一致，端头延伸半厚以覆盖转角接缝。
            cuts = sorted({-half, length + half,
                           *(value for hole in holes for value in hole[:2])})
            for left, right in zip(cuts, cuts[1:], strict=False):
                if right - left < 1.0:
                    continue
                middle = (left + right) / 2
                # 竖向开口取并集后求实体补集，保留窗下墙和门窗上方的墙。
                bands: list[tuple[float, float]] = []
                cursor = 0.0
                for low, high in sorted(
                    (low, high) for a, b, low, high in holes if a <= middle <= b
                ):
                    if low > cursor:
                        bands.append((cursor, low))
                    cursor = max(cursor, high)
                if cursor < wall_height:
                    bands.append((cursor, wall_height))
                polygon = [
                    Point2D(start.x + ux * along - uy * side,
                            start.y + uy * along + ux * side)
                    for along, side in ((left, -half), (right, -half),
                                        (right, half), (left, half))
                ]
                obstacles.extend(
                    CameraObstacle(polygon=polygon, bottom_mm=low, top_mm=high)
                    for low, high in bands if high - low >= 1.0
                )
    return obstacles


def structural_camera_obstacles(
    model: SpatialModel,
    room: RoomGeometry,
) -> list[CameraObstacle]:
    obstacles = _wall_camera_obstacles(model, room)
    for element in model.structural_elements:
        if not element.polygon:
            continue
        kind = element.kind.lower()
        if "beam" in kind:
            # SpatialModel 当前不保留梁的竖向区间；梁默认位于相机视线上方。
            continue
        center = Point2D(
            sum(point.x for point in element.polygon) / len(element.polygon),
            sum(point.y for point in element.polygon) / len(element.polygon),
        )
        if not (
            point_in_polygon(center, room.polygon)
            or any(point_in_polygon(point, room.polygon) for point in element.polygon)
            or any(point_in_polygon(point, element.polygon) for point in room.polygon)
        ):
            continue
        obstacles.append(
            CameraObstacle(
                polygon=element.polygon,
                bottom_mm=0.0,
                # 楼板洞只限制眼位落点，不作为 1.2~1.5m 视线上的实体遮挡。
                top_mm=1.0 if "floorhole" in kind else 2800.0,
            )
        )
    return obstacles


def validate_user_camera_xy(
    camera_xy: CameraXY,
    room_polygon: list[Point2D] | None,
    obstacles: list[CameraObstacle] | None = None,
) -> str | None:
    """兼容存量平面机位的校验；高度/FOV使用历史固定值。"""
    return validate_user_camera(
        camera_xy,
        room_polygon,
        eye_height_mm=_CAMERA_EYE_HEIGHT_MM,
        target_height_mm=_CAMERA_TARGET_HEIGHT_MM,
        fov_horizontal_deg=60.0,
        obstacles=obstacles,
    )


def validate_user_camera(
    camera_xy: CameraXY,
    room_polygon: list[Point2D] | None,
    *,
    eye_height_mm: float,
    target_height_mm: float,
    fov_horizontal_deg: float,
    obstacles: list[CameraObstacle] | None = None,
) -> str | None:
    """统一的「用户机位合法性」校验：非法原因字符串；合法 → None。

    唯一事实源，四处共用，避免多套口径漂移：
    - 建单冻结闸(scenes/freezing):非法 → 422,绝不把非法机位静默换成默认再冻结;
    - SceneSpec Builder:内部一致性防御;
    - preflight.check_camera:worker 路径与建单同码同阈值;
    - perspective._camera_from_override:渲染器内部回退判定。

    规则(与 §6.2「相机位于合法区域」同口径):
    1. eye/target 四点坐标有限(NaN/inf 拒绝);
    2. room_polygon 非 None 时 eye 与 target 均须在房间多边形内(含边界,射线法);
    3. eye→target 间距 ≥ _MIN_OVERRIDE_SEPARATION_MM(过近 forward 退化)。
    """
    numeric_parameters = (
        ("eye_height_mm", eye_height_mm),
        ("target_height_mm", target_height_mm),
        ("fov_horizontal_deg", fov_horizontal_deg),
    )
    for label, value in numeric_parameters:
        if not math.isfinite(value):
            return f"相机参数非有限: {label}={value!r}"
    eye_min, eye_max = USER_CAMERA_EYE_HEIGHT_RANGE_MM
    if not eye_min <= eye_height_mm <= eye_max:
        return f"相机眼高 {eye_height_mm:g}mm 不在 {eye_min:g}–{eye_max:g}mm"
    target_min, target_max = USER_CAMERA_TARGET_HEIGHT_RANGE_MM
    if not target_min <= target_height_mm <= target_max:
        return (
            f"相机注视高度 {target_height_mm:g}mm "
            f"不在 {target_min:g}–{target_max:g}mm"
        )
    if target_height_mm > eye_height_mm:
        return "相机注视高度不得高于眼高"
    fov_min, fov_max = USER_CAMERA_FOV_RANGE_DEG
    if not fov_min <= fov_horizontal_deg <= fov_max:
        return (
            f"相机水平 FOV {fov_horizontal_deg:g}° "
            f"不在 {fov_min:g}–{fov_max:g}°"
        )

    (eye_x, eye_y), (target_x, target_y) = camera_xy
    for label, x, y in (("eye", eye_x, eye_y), ("target", target_x, target_y)):
        if not (math.isfinite(x) and math.isfinite(y)):
            return f"机位坐标非有限: {label}=({x!r}, {y!r})"
    if room_polygon is not None:
        for label, x, y in (("eye", eye_x, eye_y), ("target", target_x, target_y)):
            if not point_in_polygon(Point2D(x, y), room_polygon):
                return f"机位在目标房间外: {label}=({x!r}, {y!r})"
        eye = Point2D(eye_x, eye_y)
        target = Point2D(target_x, target_y)
        if any(
            not point_in_polygon(point, room_polygon)
            for _, point in _sample_segment(eye, target)
        ):
            return "机位视线穿过目标房间边界"
    d = math.dist((eye_x, eye_y), (target_x, target_y))
    if d < _MIN_OVERRIDE_SEPARATION_MM:
        return (
            f"机位 eye/target 间距 {d:.1f}mm < {_MIN_OVERRIDE_SEPARATION_MM:g}mm"
            "(forward 退化)"
        )
    eye = Point2D(eye_x, eye_y)
    target = Point2D(target_x, target_y)
    for obstacle in obstacles or []:
        if len(obstacle.polygon) < 3:
            continue
        if (
            obstacle.bottom_mm < eye_height_mm
            and obstacle.top_mm > 0
            and _point_polygon_clearance(eye, obstacle.polygon)
            < _EYE_OBSTACLE_CLEARANCE_MM
        ):
            return "相机眼位与家具或结构件重叠"
        if not (
            obstacle.bottom_mm < eye_height_mm
            and obstacle.top_mm > target_height_mm
        ):
            continue
        target_inside = (
            obstacle.allow_target_inside
            and _point_polygon_clearance(target, obstacle.polygon) <= 1.0
        )
        for ratio, point in _sample_segment(eye, target)[1:]:
            if ratio > 0.95:
                break
            ray_height = eye_height_mm + (target_height_mm - eye_height_mm) * ratio
            # 墙的开口实体带按实际穿越高度判断；家具保留原有保守构图规则。
            if (
                not obstacle.allow_target_inside
                and not obstacle.bottom_mm <= ray_height <= obstacle.top_mm
            ):
                continue
            if (
                _point_polygon_clearance(point, obstacle.polygon)
                < _SIGHTLINE_OBSTACLE_CLEARANCE_MM
                and not (target_inside and ratio >= 0.7)
            ):
                return "机位视线被高家具或结构件遮挡"
    return None


def parse_camera_params(params: object) -> CameraXY | None:
    """camera_params JSON → ((eye),(target));缺省/格式非法 → None。

    几何合法性(在房内/不重合)不在此判——camera_for_room / SceneSpec Builder 统一校验并回退。
    SCENE-002 冻结与 RenderPipeline 必须共用本函数，避免双解释。
    """
    if not isinstance(params, dict):
        return None
    eye = params.get("eye")
    target = params.get("target")
    if not (
        isinstance(eye, (list, tuple)) and len(eye) == 2
        and isinstance(target, (list, tuple)) and len(target) == 2
    ):
        return None
    try:
        return (
            (float(eye[0]), float(eye[1])),
            (float(target[0]), float(target[1])),
        )
    except (TypeError, ValueError):
        return None

# 自适应水平 FOV:相机离注视点越近(小房间退不开)FOV 越广,补偿"框不住全景";
# 大房间保持 base_fov(60°≈30mm 人眼自然)。仅供仍需自动画幅的通用投影工具。
_FOV_NEAR_DEG = 86.0  # 近距离(小房间)放宽到的广角
_FOV_D_NEAR_MM = 1600.0  # eye→target 距离 ≤ 此值用 _FOV_NEAR_DEG
_FOV_D_FAR_MM = 3500.0  # ≥ 此值用 base_fov(大房间)


def _adaptive_fov_deg(
    d_mm: float,
    base_fov_deg: float,
    near_fov_deg: float = _FOV_NEAR_DEG,
) -> float:
    if d_mm <= _FOV_D_NEAR_MM:
        return near_fov_deg
    if d_mm >= _FOV_D_FAR_MM:
        return base_fov_deg
    t = (d_mm - _FOV_D_NEAR_MM) / (_FOV_D_FAR_MM - _FOV_D_NEAR_MM)
    return near_fov_deg + (base_fov_deg - near_fov_deg) * t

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


def camera_basis(camera: Camera) -> tuple[Vec3, Vec3, Vec3]:
    """(forward, right, true_up) orthonormal basis. Shared by projection and the
    semantic-map rasterizer so both agree on camera space.

    世界嵌入为 (x_东, 高度, y_北)——左手系。screen-right 必须取 up×forward
    (而非右手系惯用的 forward×up),否则整条渲染链输出相对真实户型左右镜像。
    该镜像曾长期潜伏:控制图与可见开口方位共用同一基,内部自洽、肉眼难察,
    2026-07-13 由前端 three(右手系,物理正确)同机位并排比对暴露。
    """
    forward = _normalize(_sub(camera.target, camera.eye))
    right = _normalize(_cross(camera.up, forward))
    if right == (0.0, 0.0, 0.0):
        # view direction parallel to `up`: fall back to an alternate up axis so
        # the basis stays well-defined instead of collapsing every point to centre.
        right = _normalize(_cross((0.0, 0.0, 1.0), forward))
    true_up = _cross(forward, right)
    return forward, right, true_up


def to_camera_space(point: Vec3, camera: Camera, basis: tuple[Vec3, Vec3, Vec3]) -> Vec3:
    """World point → (x_right, y_up, z_forward) in camera space."""
    forward, right, true_up = basis
    d = _sub(point, camera.eye)
    return _dot(d, right), _dot(d, true_up), _dot(d, forward)


def project_camera_space(point: Vec3, camera: Camera) -> tuple[int, int]:
    """Camera-space point (z>0 assumed) → pixel coords."""
    xc, yc, zc = point
    tan_half = math.tan(camera.fov_horizontal_rad / 2.0)
    aspect = camera.width / camera.height
    ndc_x = (xc / zc) / tan_half
    ndc_y = (yc / zc) * aspect / tan_half
    px = round((ndc_x + 1.0) / 2.0 * camera.width)
    py = round((1.0 - ndc_y) / 2.0 * camera.height)
    return px, py


def project_point(point: Vec3, camera: Camera) -> tuple[int, int] | None:
    """Project a 3D world point to 2D pixel coords. None if behind the camera."""
    camera_point = to_camera_space(point, camera, camera_basis(camera))
    if camera_point[2] <= 1e-6:
        return None
    return project_camera_space(camera_point, camera)


Edge = tuple[Vec3, Vec3]


@dataclass(frozen=True)
class FurnitureSpot:
    """家具中心在控制图画面中的位置(第三轮方位锚定,2026-07-13)。

    框位置钳得住、框身份钳不住:B 跳会按客厅模板重排家具身份(沙发挪去贴墙、
    电视柜换墙,轴线关系尽失)。把每件家具的画面位置点名进 prompt 后身份可锚定。
    """

    name: str
    norm_x: float  # 画面归一化横向位置 [0,1]
    depth_m: float  # 相机前向距离(米),近/远排序用
    norm_y: float = 0.5  # 画面归一化纵向位置 [0,1]，原点为左上角


_FURNITURE_SPOT_HEIGHT_M = 0.4  # 投影取家具体量中心近似高度


def furniture_screen_spots(
    room: RoomGeometry,
    items: list,
    width: int,
    height: int,
    *,
    camera_xy: CameraXY | None = None,
    camera_eye_height_m: float | None = None,
    camera_target_height_m: float | None = None,
    camera_fov_horizontal_deg: float | None = None,
) -> list[FurnitureSpot]:
    """家具中心投影到控制图相机(与控制图/可见开口同一相机,图文一致)。

    items 为求解器 FurnitureItem(x_mm/y_mm 是房间局部坐标,相对 polygon bbox min)。
    相机身后或画幅外的家具不计——prompt 只述画面中真实存在的框。
    """
    if (
        camera_xy is not None
        and camera_eye_height_m is not None
        and camera_target_height_m is not None
        and camera_fov_horizontal_deg is not None
    ):
        (eye_x, eye_z), (target_x, target_z) = camera_xy
        camera = Camera(
            eye=(eye_x / 1000, camera_eye_height_m, eye_z / 1000),
            target=(target_x / 1000, camera_target_height_m, target_z / 1000),
            up=(0.0, 1.0, 0.0),
            fov_horizontal_rad=math.radians(camera_fov_horizontal_deg),
            width=width,
            height=height,
        )
    else:
        camera = camera_for_room(room, width, height, override_xy=camera_xy)
    basis = camera_basis(camera)
    origin_x = min(p.x for p in room.polygon)
    origin_y = min(p.y for p in room.polygon)
    spots: list[FurnitureSpot] = []
    for item in items:
        world = (
            (origin_x + item.x_mm) / 1000,
            _FURNITURE_SPOT_HEIGHT_M,
            (origin_y + item.y_mm) / 1000,
        )
        camera_point = to_camera_space(world, camera, basis)
        if camera_point[2] <= 1e-6:
            continue
        px, py = project_camera_space(camera_point, camera)
        if not (0 <= px <= width and 0 <= py <= height):
            continue
        spots.append(
            FurnitureSpot(
                name=item.name,
                norm_x=px / width,
                norm_y=py / height,
                depth_m=camera_point[2],
            )
        )
    return spots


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
    from app.domains.floorplans.room_surfaces import boundary_wall_spans

    if room.ceiling is not None:
        ceiling_height = room.ceiling.height_mm / 1000
    edges: list[Edge] = []
    for i, a in enumerate(room.polygon):
        b = room.polygon[(i + 1) % len(room.polygon)]
        spans = boundary_wall_spans(
            a, b, model.walls if room.ceiling is not None else [],
            default_top_mm=ceiling_height * 1000,
        )
        for index, span in enumerate(spans):
            ax, az = span.start[0] / 1000, span.start[1] / 1000
            bx, bz = span.end[0] / 1000, span.end[1] / 1000
            low, top = span.bottom_mm / 1000, span.top_mm / 1000
            a0, b0 = (ax, low, az), (bx, low, bz)
            a1, b1 = (ax, top, az), (bx, top, bz)
            edges.extend(((a0, b0), (a1, b1)))
            if index == 0:
                edges.append((a0, a1))
            else:
                # 连续墙段仅描出真实高差，不把分段接缝画成贯穿整面墙的竖线。
                previous = spans[index - 1]
                if previous.bottom_mm != span.bottom_mm:
                    edges.append(((ax, previous.bottom_mm / 1000, az), a0))
                if previous.top_mm != span.top_mm:
                    edges.append(((ax, previous.top_mm / 1000, az), a1))

    # 门窗归属走共享贴边判定(room_openings),与 prompt 计数同口径——图文一致。
    # points[0]/points[-1] are always the opening's own segment endpoints.
    for opening in openings_for_room(room, model.openings):
        a, b = opening.points[0], opening.points[-1]
        host_tops = [
            wall.top_mm / 1000 for wall in model.walls
            if wall.id in opening.host_ids and wall.top_mm is not None
        ] if room.ceiling is not None else []
        room_top = room.ceiling.height_mm / 1000 if room.ceiling else ceiling_height
        low, high = opening_height_range_m(opening, max(host_tops, default=room_top))
        rect = [
            (a.x / 1000, low, a.y / 1000),
            (b.x / 1000, low, b.y / 1000),
            (b.x / 1000, high, b.y / 1000),
            (a.x / 1000, high, a.y / 1000),
        ]
        for i in range(4):
            edges.append((rect[i], rect[(i + 1) % 4]))
    return edges


def _interior_grid_points(
    polygon: list[Point2D],
) -> tuple[list[tuple[Point2D, float]], float]:
    """Fixed-grid interior sample: (point, distance-to-boundary) pairs + grid step.

    Deterministic — same room always yields the same points in the same order."""
    xs = [p.x for p in polygon]
    ys = [p.y for p in polygon]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    step_x = (max_x - min_x) / _INTERIOR_GRID
    step_y = (max_y - min_y) / _INTERIOR_GRID
    points: list[tuple[Point2D, float]] = []
    for i in range(_INTERIOR_GRID + 1):
        for j in range(_INTERIOR_GRID + 1):
            candidate = Point2D(min_x + step_x * i, min_y + step_y * j)
            if point_in_polygon(candidate, polygon):
                points.append((candidate, distance_to_boundary(candidate, polygon)))
    return points, max(step_x, step_y)


def _camera_from_override(
    polygon: list[Point2D], override_xy: CameraXY,
    width: int, height: int, eye_height: float, fov_deg: float,
    obstacles: list[CameraObstacle] | None = None,
    near_fov_deg: float = _FOV_NEAR_DEG,
) -> Camera | None:
    """用户机位合法(eye/target 均在房内且间距足够)→ Camera;否则 None 由调用方回退启发式。"""
    (eye_x, eye_y), (target_x, target_y) = override_xy
    if validate_user_camera_xy(override_xy, polygon, obstacles) is not None:
        return None
    d = math.dist((eye_x, eye_y), (target_x, target_y))
    return Camera(
        eye=(eye_x / 1000, eye_height, eye_y / 1000),
        target=(target_x / 1000, eye_height * 0.8, target_y / 1000),
        up=(0.0, 1.0, 0.0),
        fov_horizontal_rad=math.radians(
            _adaptive_fov_deg(d, fov_deg, near_fov_deg)
        ),
        width=width, height=height,
    )


def camera_for_room(
    room: RoomGeometry, width: int, height: int,
    eye_height: float = 1.5, fov_deg: float = 60.0,
    override_xy: CameraXY | None = None,
    obstacles: list[CameraObstacle] | None = None,
    near_fov_deg: float = _FOV_NEAR_DEG,
) -> Camera:
    """Place an eye-level camera at an interior point aimed at the room's deepest
    interior point.

    Both eye and target are guaranteed inside the room polygon (OPT1-12): the old
    bbox-corner eye and bbox-centroid target fall outside L/U-shaped rooms — behind
    a wall — producing a wrong wireframe. Target = deepest interior point (max
    distance to any wall); eye = an interior point with wall clearance, farthest
    from target, so the view still runs corner→centre with the room centred. A
    single view still only shows ~2-3 walls — openings on other walls won't appear.

    override_xy(用户在小程序预览选定的机位)合法时直接采用,只覆盖平面坐标。
    传入 obstacles 时，默认机位与覆盖机位都必须避开家具/结构；无安全组合则抛出
    CameraPlacementError，由冻结链稳定拒绝建单。
    """
    polygon = room.polygon
    if override_xy is not None:
        camera = _camera_from_override(
            polygon,
            override_xy,
            width,
            height,
            eye_height,
            fov_deg,
            obstacles,
            near_fov_deg,
        )
        if camera is not None:
            return camera
        logger.warning("render.camera_override.invalid room=%s 回退启发式机位", room.id)
    interior, step = _interior_grid_points(polygon)

    if interior:
        target_pt, deepest = max(interior, key=lambda item: item[1])
        # 大房间保证 30cm 离墙;小房间 clearance 按最深深度降档,不至候选空集
        clearance = min(_MIN_WALL_CLEARANCE_MM, deepest * 0.8)
        candidates = [pt for pt, dist in interior if dist >= clearance]
        if obstacles:
            eye_candidates = sorted(
                candidates,
                key=lambda point: math.dist(
                    (point.x, point.y),
                    (target_pt.x, target_pt.y),
                ),
                reverse=True,
            )[:32]
            target_candidates = [
                point
                for point, _ in sorted(
                    interior,
                    key=lambda item: item[1],
                    reverse=True,
                )[:12]
            ]
            safe_pairs = [
                (eye_candidate, target_candidate)
                for target_candidate in target_candidates
                for eye_candidate in eye_candidates
                if validate_user_camera_xy(
                    (
                        (eye_candidate.x, eye_candidate.y),
                        (target_candidate.x, target_candidate.y),
                    ),
                    polygon,
                    obstacles,
                )
                is None
            ]
            if not safe_pairs:
                raise CameraPlacementError(
                    f"room {room.id} 没有避开家具和结构件的安全机位"
                )
            eye_pt, target_pt = max(
                safe_pairs,
                key=lambda pair: (
                    math.dist(
                        (pair[0].x, pair[0].y),
                        (pair[1].x, pair[1].y),
                    ),
                    distance_to_boundary(pair[1], polygon),
                ),
            )
        else:
            eye_pt = max(
                candidates,
                key=lambda pt: math.dist((pt.x, pt.y), (target_pt.x, target_pt.y)),
            )
        if math.dist((eye_pt.x, eye_pt.y), (target_pt.x, target_pt.y)) < step:
            # 仅一个达标内点(极小房间):偏移半格,使 eye≠target、forward 有定义
            eye_pt = Point2D(target_pt.x + step, target_pt.y + step)
    else:
        # OPT1-14 校验后不可达;顶点均值 + 偏移作最后防御,保证永有相机
        cx = sum(p.x for p in polygon) / len(polygon)
        cy = sum(p.y for p in polygon) / len(polygon)
        target_pt = Point2D(cx, cy)
        eye_pt = Point2D(cx + 1.0, cy + 1.0)

    eye = (eye_pt.x / 1000, eye_height, eye_pt.y / 1000)
    target = (target_pt.x / 1000, eye_height * 0.8, target_pt.y / 1000)
    d = math.dist((eye_pt.x, eye_pt.y), (target_pt.x, target_pt.y))
    return Camera(
        eye=eye, target=target, up=(0.0, 1.0, 0.0),
        fov_horizontal_rad=math.radians(
            _adaptive_fov_deg(d, fov_deg, near_fov_deg)
        ),
        width=width, height=height,
    )


def preview_placeholder_camera_xy(
    room: RoomGeometry,
    *,
    width: int,
    height: int,
    eye_height_m: float = 1.6,
    fov_deg: float = 65.0,
    obstacles: list[CameraObstacle] | None = None,
) -> tuple[CameraXY, bool]:
    """免费 3D 预览占位机位：优先避开家具/结构；密铺房间退回无障碍启发式。

    预览由客户端自由漫游，占位机位只为满足 SceneSpec 冻结契约。返回
    ``(camera_xy_mm, placement_validated)``；``validated=False`` 时调用方必须
    跳过出图用机位校验，否则卫生间等密铺房间会把预览打成 500。
    """
    if len(room.polygon) < 3:
        raise CameraPlacementError("polygon needs >= 3 points")
    try:
        camera = camera_for_room(
            room,
            width,
            height,
            eye_height=eye_height_m,
            fov_deg=fov_deg,
            obstacles=obstacles,
        )
        validated = True
    except CameraPlacementError:
        camera = camera_for_room(
            room,
            width,
            height,
            eye_height=eye_height_m,
            fov_deg=fov_deg,
            obstacles=None,
        )
        validated = False
    camera_xy: CameraXY = (
        (camera.eye[0] * 1000.0, camera.eye[2] * 1000.0),
        (camera.target[0] * 1000.0, camera.target[2] * 1000.0),
    )
    return camera_xy, validated


def render_room_wireframe(
    model: SpatialModel, room_type: str, width: int = 1280, height: int = 1280,
    ceiling_height: float = 2.8, room_id: str | None = None,
    camera_xy: CameraXY | None = None,
) -> bytes | None:
    """Render the target room's 3D wireframe to a black-on-white line PNG.
    Returns None when the target room cannot be found."""
    room = select_target_room(model.rooms, room_id, room_type)
    if room is None:
        return None
    canvas = RasterCanvas(width, height, (255, 255, 255))
    camera = camera_for_room(room, width, height, eye_height=1.5, override_xy=camera_xy)
    for start, end in build_room_edges(model, room_type, ceiling_height, room_id=room_id):
        p_start = project_point(start, camera)
        p_end = project_point(end, camera)
        if p_start is not None and p_end is not None:
            canvas.draw_line(p_start, p_end, (0, 0, 0), thickness=3)
    return canvas.to_png()


# 匹配集最小投影阈值(方案 S4/四轮):开口投影宽度须 ≥ 画布长边此比例,滤除像素级/侧视窄开口
MIN_OPENING_WIDTH_FRAC = 0.02
_OPENING_NEAR_M = 0.05


@dataclass(frozen=True)
class VisibleOpening:
    id: str
    kind: str
    norm_x: float  # 归一化画幅位置 [0,1]
    norm_y: float
    orientation: str  # left | front | right(相机 forward 相对,屏幕水平三分)
    wall_plane: str | None = None  # left | front | right（开口实际所属墙面）
    bbox: tuple[float, float, float, float] | None = None  # 归一化 x1,y1,x2,y2；B2 Q3 用


def _orientation_from_x(norm_x: float) -> str:
    if norm_x < 1 / 3:
        return "left"
    if norm_x > 2 / 3:
        return "right"
    return "front"


def _opening_wall_plane(a: Vec3, b: Vec3) -> str:
    """按开口墙段在相机平面的走向区分正面墙和左右纵深墙。

    ``orientation`` 只描述开口落在画面左/中/右，不能阻止模型把侧墙窗平移到
    正面墙。墙段沿相机深度方向延伸时属于侧墙，再由其中点的 camera-x 判左右；
    墙段横跨视线时属于正面墙。
    """
    delta_x = b[0] - a[0]
    delta_z = b[2] - a[2]
    if abs(delta_z) > abs(delta_x):
        return "right" if (a[0] + b[0]) / 2 >= 0.0 else "left"
    return "front"


def _clipped_opening_bbox(
    xs: list[int],
    ys: list[int],
    width: int,
    height: int,
) -> tuple[float, float, float, float] | None:
    """开口投影与画幅的交集；边缘局部可见也必须与控制图保持同口径。"""
    x1 = max(0.0, float(min(xs)))
    y1 = max(0.0, float(min(ys)))
    x2 = min(float(width), float(max(xs)))
    y2 = min(float(height), float(max(ys)))
    if x2 <= x1 or y2 <= y1:
        return None
    return x1, y1, x2, y2


def _clip_camera_polygon_near(
    vertices: list[Vec3],
    near: float = _OPENING_NEAR_M,
) -> list[Vec3]:
    """Sutherland-Hodgman 近平面裁剪，与 Semantic 光栅器的可见面口径一致。"""
    if not vertices:
        return []
    result: list[Vec3] = []
    previous = vertices[-1]
    previous_inside = previous[2] >= near
    for current in vertices:
        current_inside = current[2] >= near
        if current_inside != previous_inside:
            denominator = current[2] - previous[2]
            ratio = (
                0.0
                if abs(denominator) < 1e-12
                else (near - previous[2]) / denominator
            )
            result.append(
                (
                    previous[0] + (current[0] - previous[0]) * ratio,
                    previous[1] + (current[1] - previous[1]) * ratio,
                    near,
                )
            )
        if current_inside:
            result.append(current)
        previous = current
        previous_inside = current_inside
    return result


def visible_openings(
    model: SpatialModel,
    room: RoomGeometry,
    width: int,
    height: int,
    *,
    min_width_frac: float = MIN_OPENING_WIDTH_FRAC,
    ceiling_height: float = 2.8,
    camera_xy: CameraXY | None = None,
    camera: Camera | None = None,
) -> list[VisibleOpening]:
    """控制图中机位可见的开口(评测匹配集 + prompt 可见过滤同一口径)。

    确定性:相机(OPT1-12)+ 房间开口 + 阈值全固定。单机位只见约 2~3 面墙——逐开口:
    端点角均可投影、投影矩形与画幅相交且可见宽度 ≥ 阈值 → 计入，记裁剪后
    归一化位置与屏幕方位。不能用原投影中点过滤：开口中心在画外但边缘进入画幅时，
    Semantic 仍会光栅化可见部分，Prompt 也必须承认该开口。
    主链传入控制图使用的完整 camera；camera_xy 仅保留给既有非冻结调用。
    """
    if camera is None:
        camera = camera_for_room(room, width, height, override_xy=camera_xy)
    if (camera.width, camera.height) != (width, height):
        raise ValueError("可见开口画幅与冻结相机不一致")
    basis = camera_basis(camera)
    long_edge = max(width, height)
    result: list[VisibleOpening] = []
    for opening in openings_for_room(room, model.openings):
        a, b = opening.points[0], opening.points[-1]
        host_tops = [
            wall.top_mm / 1000 for wall in model.walls
            if wall.id in opening.host_ids and wall.top_mm is not None
        ] if room.ceiling is not None else []
        room_top = room.ceiling.height_mm / 1000 if room.ceiling else ceiling_height
        low, high = opening_height_range_m(opening, max(host_tops, default=room_top))
        corners_3d = [
            (a.x / 1000, low, a.y / 1000),
            (b.x / 1000, low, b.y / 1000),
            (b.x / 1000, high, b.y / 1000),
            (a.x / 1000, high, a.y / 1000),
        ]
        camera_corners = [
            to_camera_space(corner, camera, basis) for corner in corners_3d
        ]
        wall_plane = _opening_wall_plane(camera_corners[0], camera_corners[1])
        clipped_polygon = _clip_camera_polygon_near(camera_corners)
        if len(clipped_polygon) < 3:
            continue
        projected = [
            project_camera_space(point, camera) for point in clipped_polygon
        ]
        xs = [point[0] for point in projected]
        ys = [point[1] for point in projected]
        clipped = _clipped_opening_bbox(xs, ys, width, height)
        if clipped is None:
            continue
        x1, y1, x2, y2 = clipped
        if (x2 - x1) < min_width_frac * long_edge:
            continue  # 侧视/像素级窄开口,滤除
        mid_x = (x1 + x2) / 2
        mid_y = (y1 + y2) / 2
        result.append(
            VisibleOpening(
                id=opening.id,
                kind=opening.kind,
                norm_x=round(mid_x / width, 4),
                norm_y=round(mid_y / height, 4),
                orientation=_orientation_from_x(mid_x / width),
                wall_plane=wall_plane,
                bbox=(
                    round(x1 / width, 6),
                    round(y1 / height, 6),
                    round(x2 / width, 6),
                    round(y2 / height, 6),
                ),
            )
        )
    return result
