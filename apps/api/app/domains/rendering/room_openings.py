"""开口(门/窗/洞)与房间的几何归属判定。

结构数据没有"开口 → 房间"直连: OpeningGeometry.host_ids 关联的是墙 id,
墙也不携带房间 id。归属以几何为准——开口线段贴合房间多边形边界(容差内)
即归属该房间;共墙上的门天然双属(卧室门同时是走廊门)。纯 bbox 包含判定
会把 L 形凹口/相邻房间的开口误归属,只用作候选预筛。
"""

import math
from collections.abc import Sequence

from app.domains.rendering.control_maps import OpeningGeometry, Point2D, RoomGeometry

# 开口位于墙中心线,与房间轮廓(墙内侧)相距半墙厚(常见 240/2=120mm),留数据抖动余量
OPENING_ATTRIBUTION_TOLERANCE_MM = 300.0


def openings_for_room(
    room: RoomGeometry,
    openings: Sequence[OpeningGeometry],
    *,
    tolerance_mm: float = OPENING_ATTRIBUTION_TOLERANCE_MM,
) -> list[OpeningGeometry]:
    """返回贴合房间边界的开口(bbox 预筛 + 线段首/中/尾三点贴边精判)。"""
    if len(room.polygon) < 3:
        return []
    min_x = min(point.x for point in room.polygon) - tolerance_mm
    max_x = max(point.x for point in room.polygon) + tolerance_mm
    min_y = min(point.y for point in room.polygon) - tolerance_mm
    max_y = max(point.y for point in room.polygon) + tolerance_mm

    attributed: list[OpeningGeometry] = []
    for opening in openings:
        if len(opening.points) < 2:
            continue
        start, end = opening.points[0], opening.points[-1]
        if not all(
            min_x <= point.x <= max_x and min_y <= point.y <= max_y
            for point in (start, end)
        ):
            continue
        middle = Point2D((start.x + end.x) / 2, (start.y + end.y) / 2)
        if all(
            distance_to_boundary(point, room.polygon) <= tolerance_mm
            for point in (start, middle, end)
        ):
            attributed.append(opening)
    return attributed


def room_has_opening(
    room: RoomGeometry,
    openings: Sequence[OpeningGeometry],
    kind: str,
    *,
    tolerance_mm: float = OPENING_ATTRIBUTION_TOLERANCE_MM,
) -> bool:
    return any(
        opening.kind == kind
        for opening in openings_for_room(room, openings, tolerance_mm=tolerance_mm)
    )


def distance_to_boundary(point: Point2D, polygon: list[Point2D]) -> float:
    return min(
        _point_to_segment_distance(point, polygon[index], polygon[(index + 1) % len(polygon)])
        for index in range(len(polygon))
    )


def point_in_polygon(point: Point2D, polygon: list[Point2D]) -> bool:
    """射线法判定点是否在多边形内(环绕方向无关)。边界上的点按"在内"处理
    (鲁棒优先——相机取位差半毫米不该翻转结果)。"""
    if len(polygon) < 3:
        return False
    if distance_to_boundary(point, polygon) <= 1e-9:
        return True
    inside = False
    n = len(polygon)
    j = n - 1
    for i in range(n):
        pi, pj = polygon[i], polygon[j]
        if (pi.y > point.y) != (pj.y > point.y):
            x_intersect = (pj.x - pi.x) * (point.y - pi.y) / (pj.y - pi.y) + pi.x
            if point.x < x_intersect:
                inside = not inside
        j = i
    return inside


def _point_to_segment_distance(point: Point2D, start: Point2D, end: Point2D) -> float:
    delta_x = end.x - start.x
    delta_y = end.y - start.y
    length_squared = delta_x * delta_x + delta_y * delta_y
    if length_squared <= 1e-12:
        return math.dist((point.x, point.y), (start.x, start.y))
    t = ((point.x - start.x) * delta_x + (point.y - start.y) * delta_y) / length_squared
    t = max(0.0, min(1.0, t))
    return math.dist((point.x, point.y), (start.x + t * delta_x, start.y + t * delta_y))
