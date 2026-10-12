"""户型方案单房间自动取景（RENDER-DOC，2026-10-11 新写）。

目标：像设计师拍效果图那样，主体家具（客厅沙发、卧室床等）完整入画，其余核心家具
尽量入画，从房间另一侧略俯视取景，避免近处墙面挡住画面一侧。

做法：在房间内按网格取候选站位，注视点在核心家具中心、主体家具中心、房间内部点中选；
逐组合计算主体/核心/其余家具角点落在水平视场内的比例、主体家具在画面中的横向大小、
视场内可见地面面积（近处墙面挡住一侧时变小），以及对床/沙发「越接近正面越好、不从背后拍」的偏好，
取得分最高且通过统一机位校验（validate_user_camera，含家具与墙体遮挡）的站位。
卫生间等小房间在标准约束下可能找不到站位（站位离注视点需 ≥1.2 m），此时再按兜底约束
搜索一轮：离注视点 ≥0.6 m、离墙 ≥150 mm、网格加密、视场 74°，遮挡校验不放宽（2026-10-12）。
「换个角度」候选不足时同样用兜底约束补足；标准约束已有结果时第一个机位不变。
全程确定性，同一输入同一结果。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from shapely.geometry import LineString, Point, Polygon

from app.domains.rendering.control_maps import RoomGeometry, SpatialModel
from app.domains.rendering.layout_model import FurnitureItem, FurnitureLayout, item_polygon
from app.domains.rendering.perspective import (
    camera_obstacles_for_layout,
    structural_camera_obstacles,
    validate_user_camera,
)

# 竖幅 3:4 下 68° 水平视场≈83° 垂直视场；俯视约 6–10° 让地面与家具占画面主体，少拍天花。
EYE_HEIGHT_MM = 1350.0
TARGET_HEIGHT_MM = 750.0
FOV_HORIZONTAL_DEG = 68.0
_FOV_MARGIN_DEG = 4.0  # 核心家具离画面左右边缘至少留出的角度
_WALL_CLEARANCE_MM = 300.0
_GRID_STEPS = 16
_VIEW_RAYS = 25
_PRIMARY_SPAN = 0.5  # 主体家具横向占视场的理想比例
# 「换个角度」候选之间的最小差异：站位相距或视线朝向至少相差其一，避免几乎相同的画面。
_CANDIDATE_MIN_EYE_DISTANCE_MM = 1500.0
_CANDIDATE_MIN_HEADING_DEG = 45.0

# 各房型的核心家具（标准类别）。不在表中或房间内没有核心家具时，以全部家具为核心。
CORE_CATEGORIES: dict[str, frozenset[str]] = {
    "living": frozenset({"sofa", "tv_stand", "coffee_table"}),
    "living_dining": frozenset({"sofa", "tv_stand", "coffee_table"}),
    "dining": frozenset({"dining_set", "dining_table", "sideboard"}),
    "bedroom": frozenset({"bed", "children_bed", "nightstand"}),
    "study": frozenset({"desk", "bookshelf"}),
    "kitchen": frozenset({"kitchen_cabinet", "cooktop", "kitchen_sink"}),
    "bathroom": frozenset({"toilet", "washbasin", "vanity", "shower"}),
    "balcony": frozenset({"washing_machine", "lounge_chair"}),
}
# 主体家具：必须完整入画的那一件（组）。
PRIMARY_CATEGORIES: dict[str, frozenset[str]] = {
    "living": frozenset({"sofa"}),
    "living_dining": frozenset({"sofa"}),
    "dining": frozenset({"dining_set", "dining_table"}),
    "bedroom": frozenset({"bed", "children_bed"}),
    "study": frozenset({"desk"}),
    "kitchen": frozenset({"cooktop", "kitchen_sink"}),
    "bathroom": frozenset({"toilet", "washbasin", "vanity"}),
    "balcony": frozenset({"washing_machine"}),
}
# 这些家具应从正面或侧面拍：站位不得在其背后（床头、沙发靠背一侧）。
_FRONT_FACING = frozenset({"bed", "children_bed", "sofa"})


class NoCameraError(ValueError):
    pass


@dataclass(frozen=True)
class AutoCamera:
    eye: tuple[float, float]
    target: tuple[float, float]
    eye_height_mm: float = EYE_HEIGHT_MM
    target_height_mm: float = TARGET_HEIGHT_MM
    fov_horizontal_deg: float = FOV_HORIZONTAL_DEG

    def params(self) -> dict:
        return {
            "v": 3,
            "eye": [round(self.eye[0], 1), round(self.eye[1], 1)],
            "target": [round(self.target[0], 1), round(self.target[1], 1)],
            "eye_height_mm": self.eye_height_mm,
            "target_height_mm": self.target_height_mm,
            "fov_horizontal_deg": self.fov_horizontal_deg,
            "selection_mode": "auto",
        }


def _world_corners(layout: FurnitureLayout, item: FurnitureItem) -> list[tuple[float, float]]:
    ox, oy = layout.origin_world_x, layout.origin_world_y
    return [(x + ox, y + oy) for x, y in list(item_polygon(item).exterior.coords)[:-1]]


def _angle_offset(eye: tuple[float, float], forward: float, point: tuple[float, float]) -> float:
    """点相对视线方向的水平夹角（度，-180~180）。"""
    angle = math.atan2(point[1] - eye[1], point[0] - eye[0]) - forward
    return math.degrees(math.atan2(math.sin(angle), math.cos(angle)))


def _inside_fraction(
    eye: tuple[float, float], forward: float, points: list[tuple[float, float]], half: float
) -> float:
    if not points:
        return 1.0
    return sum(abs(_angle_offset(eye, forward, p)) <= half for p in points) / len(points)


def auto_camera(
    room: RoomGeometry,
    spatial_model: SpatialModel,
    layout: FurnitureLayout,
    room_type_code: str,
) -> AutoCamera:
    return auto_cameras(room, spatial_model, layout, room_type_code, limit=1)[0]


@dataclass(frozen=True)
class _SearchPass:
    """一轮取景搜索的约束；第二轮为小房间兜底，只在前一轮候选不足时使用。"""

    fov_horizontal_deg: float
    min_target_distance_mm: float
    wall_clearance_mm: float
    min_grid_step_mm: float
    item_targets: bool  # 是否把每件核心家具的中心也作为注视点


_SEARCH_PASSES = (
    _SearchPass(FOV_HORIZONTAL_DEG, 1200.0, _WALL_CLEARANCE_MM, 200.0, item_targets=False),
    # 卫生间等小房间：站位离注视点 ≥0.6 m、离墙 ≥150 mm，网格加密，视场用到上限 74°；
    # 遮挡校验不放宽。
    _SearchPass(74.0, 600.0, 150.0, 100.0, item_targets=True),
)


def auto_cameras(
    room: RoomGeometry,
    spatial_model: SpatialModel,
    layout: FurnitureLayout,
    room_type_code: str,
    *,
    limit: int = 1,
) -> list[AutoCamera]:
    """按得分从高到低取至多 limit 个通过校验、彼此差异明显的机位；第一个即自动取景结果。

    先按标准约束搜索；候选不足 limit 个时再按小房间兜底约束补足，标准约束已有结果时
    第一个机位不变。
    """
    polygon = Polygon([(p.x, p.y) for p in room.polygon]).buffer(0)
    if polygon.is_empty:
        raise NoCameraError(f"room {room.id} 轮廓无效")
    obstacles = [
        *camera_obstacles_for_layout(layout),
        *structural_camera_obstacles(spatial_model, room),
    ]
    chosen: list[AutoCamera] = []
    for search in _SEARCH_PASSES:
        if len(chosen) >= limit:
            break
        for _, eye, target in _ranked(polygon, layout, room_type_code, search):
            if len(chosen) >= limit:
                break
            if any(not _distinct(camera, eye, target) for camera in chosen):
                continue
            reason = validate_user_camera(
                (eye, target),
                room.polygon,
                eye_height_mm=EYE_HEIGHT_MM,
                target_height_mm=TARGET_HEIGHT_MM,
                fov_horizontal_deg=search.fov_horizontal_deg,
                obstacles=obstacles,
            )
            if reason is None:
                chosen.append(AutoCamera(
                    eye=eye, target=target, fov_horizontal_deg=search.fov_horizontal_deg,
                ))
    if not chosen:
        raise NoCameraError(f"room {room.id} 没有避开家具和结构件的安全机位")
    return chosen


def _ranked(
    polygon: Polygon,
    layout: FurnitureLayout,
    room_type_code: str,
    search: _SearchPass,
) -> list[tuple[float, tuple[float, float], tuple[float, float]]]:
    """按一轮搜索约束为全部（站位, 注视点）组合打分，按得分降序返回。"""
    fov = search.fov_horizontal_deg
    core_codes = CORE_CATEGORIES.get(room_type_code, frozenset())
    core = [item for item in layout.items if item.required_category in core_codes]
    if not core:
        core = list(layout.items)
    others = [item for item in layout.items if item not in core]
    primary_codes = PRIMARY_CATEGORIES.get(room_type_code, frozenset())
    primary = [item for item in core if item.required_category in primary_codes] or core
    primary_points = [p for item in primary for p in _world_corners(layout, item)]
    core_points = [p for item in core for p in _world_corners(layout, item)]
    other_points = [p for item in others for p in _world_corners(layout, item)]
    # 注视方向候选：核心家具中心、主体家具中心、房间内部代表点；逐站位取最优方向。
    targets = []
    for points in (core_points, primary_points):
        if points:
            xs, ys = [p[0] for p in points], [p[1] for p in points]
            centre = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
            if polygon.covers(Point(centre)):
                targets.append(centre)
    if search.item_targets:
        for item in core:
            centre = (layout.origin_world_x + item.x_mm, layout.origin_world_y + item.y_mm)
            if polygon.covers(Point(centre)):
                targets.append(centre)
    inner = polygon.representative_point()
    targets.append((inner.x, inner.y))
    targets = list(dict.fromkeys((round(x, 1), round(y, 1)) for x, y in targets))

    facing = [
        (item, math.radians(item.orientation_deg))
        for item in core if item.required_category in _FRONT_FACING
    ]
    min_x, min_y, max_x, max_y = polygon.bounds
    step = max(search.min_grid_step_mm, min(max_x - min_x, max_y - min_y) / _GRID_STEPS)
    reach = math.hypot(max_x - min_x, max_y - min_y) * 1.5
    grid = _grid(polygon, step)
    deepest = max((polygon.exterior.distance(Point(p)) for p in grid), default=0.0)
    clearance = min(search.wall_clearance_mm, deepest * 0.8)
    half = fov / 2 - _FOV_MARGIN_DEG
    room_area = max(polygon.area, 1.0)

    ranked: list[tuple[float, tuple[float, float], tuple[float, float]]] = []
    for eye in grid:
        if polygon.exterior.distance(Point(eye)) < clearance:
            continue
        behind = front = 0.0
        for item, theta in facing:
            centre = (layout.origin_world_x + item.x_mm, layout.origin_world_y + item.y_mm)
            toward_eye = math.atan2(eye[1] - centre[1], eye[0] - centre[0])
            off = abs(math.degrees(math.atan2(
                math.sin(toward_eye - theta), math.cos(toward_eye - theta)
            )))
            behind += 1.5 if off > 100 else 0.0  # 站在床头/沙发靠背一侧
            front += max(0.0, math.cos(math.radians(off)))  # 越接近正面越好
        for target in targets:
            if math.dist(eye, target) < search.min_target_distance_mm:
                continue
            forward = math.atan2(target[1] - eye[1], target[0] - eye[0])
            score = 4.0 * _inside_fraction(eye, forward, primary_points, half)
            score += 2.0 * _inside_fraction(eye, forward, core_points, half)
            score += 0.5 * _inside_fraction(eye, forward, other_points, half)
            # 主体家具在画面中要足够大：横向占到视场一半记满分，远远一小块分数低。
            span = _angular_span(eye, forward, primary_points, fov)
            score += 4.0 * min(span / _PRIMARY_SPAN, 1.0)
            # 画面里能看到的地面越多越开阔；近处墙面挡住一侧时这一项自然变小。
            area = _visible_area(polygon, eye, forward, reach, fov)
            score += 1.5 * min(area / room_area, 1.0)
            ranked.append((score + 1.5 * front - behind, eye, target))
    ranked.sort(key=lambda entry: (-entry[0], entry[1], entry[2]))
    return ranked


def _heading(eye: tuple[float, float], target: tuple[float, float]) -> float:
    return math.atan2(target[1] - eye[1], target[0] - eye[0])


def _distinct(camera: AutoCamera, eye: tuple[float, float], target: tuple[float, float]) -> bool:
    """候选与已选机位站位足够远，或视线朝向差足够大。"""
    if math.dist(camera.eye, eye) >= _CANDIDATE_MIN_EYE_DISTANCE_MM:
        return True
    delta = _heading(eye, target) - _heading(camera.eye, camera.target)
    turn = abs(math.degrees(math.atan2(math.sin(delta), math.cos(delta))))
    return turn >= _CANDIDATE_MIN_HEADING_DEG


def _angular_span(
    eye: tuple[float, float],
    forward: float,
    points: list[tuple[float, float]],
    fov_horizontal_deg: float = FOV_HORIZONTAL_DEG,
) -> float:
    """点集在水平视场中横向张开的角度占视场的比例（只计视线前方的点）。"""
    offsets = [_angle_offset(eye, forward, p) for p in points]
    offsets = [o for o in offsets if abs(o) < 90]
    if not offsets:
        return 0.0
    return (max(offsets) - min(offsets)) / fov_horizontal_deg


def _visible_area(
    polygon: Polygon,
    eye: tuple[float, float],
    forward: float,
    reach: float,
    fov_horizontal_deg: float = FOV_HORIZONTAL_DEG,
) -> float:
    """水平视场内逐条视线求到房间边界的距离，围成的可见地面面积（考虑墙体转折遮挡）。"""
    half = math.radians(fov_horizontal_deg / 2)
    fan = [eye]
    for index in range(_VIEW_RAYS):
        angle = forward - half + 2 * half * index / (_VIEW_RAYS - 1)
        end = (eye[0] + math.cos(angle) * reach, eye[1] + math.sin(angle) * reach)
        hit = LineString([eye, end]).intersection(polygon.boundary)
        length = Point(eye).distance(hit) if not hit.is_empty else reach
        fan.append((eye[0] + math.cos(angle) * length, eye[1] + math.sin(angle) * length))
    return Polygon(fan).area


def _grid(polygon: Polygon, step: float) -> list[tuple[float, float]]:
    min_x, min_y, max_x, max_y = polygon.bounds
    points = []
    y = min_y + step / 2
    while y < max_y:
        x = min_x + step / 2
        while x < max_x:
            if polygon.contains(Point(x, y)):
                points.append((round(x, 1), round(y, 1)))
            x += step
        y += step
    return points


__all__ = ["AutoCamera", "NoCameraError", "auto_camera", "auto_cameras"]
