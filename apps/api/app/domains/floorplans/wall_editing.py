"""户型墙体编辑的纯领域引擎（W9.6）。

本模块不读写数据库，也不依赖 API schema。输入和输出保持现有结构快照 JSON 形状，
只接受由直线构成、拓扑可确定重建的简单多边形；任何不确定情况均 fail-closed。
"""

from __future__ import annotations

import math
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from typing import Any

from app.domains.floorplans.openings import opening_host_ids

MIN_ROOM_AREA_MM2 = 500_000.0
MIN_WALL_LENGTH_MM = 100.0
MAX_COORD_MM = 10_000_000.0
GEOMETRY_EPS_MM = 1e-3
MAX_OPERATIONS = 20
_STRAIGHT_CURVE_TYPES = frozenset({"", "line", "line2", "straight", "polyline", "ls2"})

Point = tuple[float, float]


class WallEditValidationError(ValueError):
    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        super().__init__(message or code)


class WallEditConflictError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class WallEditCapability:
    wall_id: str
    editable: bool
    allowed_operations: list[str]
    blocked_reason: str | None
    adjacent_room_ids: list[str]


@dataclass(frozen=True)
class WallEditResult:
    structure_snapshot: dict[str, Any]
    changed_room_ids: list[str]
    removed_room_ids: list[str]
    removed_opening_ids: list[str]
    warnings: list[str]


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    result = float(value)
    return result if math.isfinite(result) else None


def _point(value: Any) -> Point | None:
    if isinstance(value, dict):
        x = _number(value.get("x"))
        y = _number(value.get("y"))
    elif isinstance(value, list | tuple) and len(value) >= 2:
        x = _number(value[0])
        y = _number(value[1])
    else:
        return None
    if x is None or y is None:
        return None
    return (x, y)


def _same_point(first: Point, second: Point, eps: float = GEOMETRY_EPS_MM) -> bool:
    return math.dist(first, second) <= eps


def _cross(origin: Point, first: Point, second: Point) -> float:
    return (first[0] - origin[0]) * (second[1] - origin[1]) - (
        first[1] - origin[1]
    ) * (second[0] - origin[0])


def _point_on_segment(point: Point, start: Point, end: Point) -> bool:
    if abs(_cross(start, end, point)) > GEOMETRY_EPS_MM * max(
        math.dist(start, end), 1.0
    ):
        return False
    return (
        min(start[0], end[0]) - GEOMETRY_EPS_MM
        <= point[0]
        <= max(start[0], end[0]) + GEOMETRY_EPS_MM
        and min(start[1], end[1]) - GEOMETRY_EPS_MM
        <= point[1]
        <= max(start[1], end[1]) + GEOMETRY_EPS_MM
    )


def _segments_intersect(
    first_start: Point,
    first_end: Point,
    second_start: Point,
    second_end: Point,
) -> bool:
    c1 = _cross(first_start, first_end, second_start)
    c2 = _cross(first_start, first_end, second_end)
    c3 = _cross(second_start, second_end, first_start)
    c4 = _cross(second_start, second_end, first_end)
    if ((c1 > GEOMETRY_EPS_MM and c2 < -GEOMETRY_EPS_MM) or (
        c1 < -GEOMETRY_EPS_MM and c2 > GEOMETRY_EPS_MM
    )) and ((c3 > GEOMETRY_EPS_MM and c4 < -GEOMETRY_EPS_MM) or (
        c3 < -GEOMETRY_EPS_MM and c4 > GEOMETRY_EPS_MM
    )):
        return True
    return any(
        (
            abs(cross_value) <= GEOMETRY_EPS_MM
            and _point_on_segment(point, segment_start, segment_end)
        )
        for cross_value, point, segment_start, segment_end in (
            (c1, second_start, first_start, first_end),
            (c2, second_end, first_start, first_end),
            (c3, first_start, second_start, second_end),
            (c4, first_end, second_start, second_end),
        )
    )


def _segments_properly_intersect(
    first_start: Point,
    first_end: Point,
    second_start: Point,
    second_end: Point,
) -> bool:
    c1 = _cross(first_start, first_end, second_start)
    c2 = _cross(first_start, first_end, second_end)
    c3 = _cross(second_start, second_end, first_start)
    c4 = _cross(second_start, second_end, first_end)
    return (
        (c1 > GEOMETRY_EPS_MM and c2 < -GEOMETRY_EPS_MM)
        or (c1 < -GEOMETRY_EPS_MM and c2 > GEOMETRY_EPS_MM)
    ) and (
        (c3 > GEOMETRY_EPS_MM and c4 < -GEOMETRY_EPS_MM)
        or (c3 < -GEOMETRY_EPS_MM and c4 > GEOMETRY_EPS_MM)
    )


def _point_in_polygon(point: Point, polygon: list[Point], *, include_boundary: bool) -> bool:
    for index, start in enumerate(polygon):
        if _point_on_segment(point, start, polygon[(index + 1) % len(polygon)]):
            return include_boundary
    inside = False
    previous = polygon[-1]
    for current in polygon:
        if (current[1] > point[1]) != (previous[1] > point[1]):
            intersection_x = (previous[0] - current[0]) * (
                point[1] - current[1]
            ) / (previous[1] - current[1]) + current[0]
            if point[0] < intersection_x:
                inside = not inside
        previous = current
    return inside


def _polygon_area(polygon: list[Point]) -> float:
    return abs(
        sum(
            start[0] * polygon[(index + 1) % len(polygon)][1]
            - polygon[(index + 1) % len(polygon)][0] * start[1]
            for index, start in enumerate(polygon)
        )
    ) / 2.0


def _polygon_self_intersects(polygon: list[Point]) -> bool:
    count = len(polygon)
    for first_index in range(count):
        first_start = polygon[first_index]
        first_end = polygon[(first_index + 1) % count]
        for second_index in range(first_index + 1, count):
            if second_index in {
                first_index,
                (first_index + 1) % count,
                (first_index - 1) % count,
            }:
                continue
            second_start = polygon[second_index]
            second_end = polygon[(second_index + 1) % count]
            if _segments_intersect(first_start, first_end, second_start, second_end):
                return True
    return False


def _polygons_overlap(first: list[Point], second: list[Point]) -> bool:
    for first_index, first_start in enumerate(first):
        first_end = first[(first_index + 1) % len(first)]
        for second_index, second_start in enumerate(second):
            second_end = second[(second_index + 1) % len(second)]
            if _segments_properly_intersect(
                first_start,
                first_end,
                second_start,
                second_end,
            ):
                return True
    candidates = [
        *first,
        *[
            ((start[0] + first[(index + 1) % len(first)][0]) / 2,
             (start[1] + first[(index + 1) % len(first)][1]) / 2)
            for index, start in enumerate(first)
        ],
    ]
    if any(_point_in_polygon(point, second, include_boundary=False) for point in candidates):
        return True
    candidates = [
        *second,
        *[
            ((start[0] + second[(index + 1) % len(second)][0]) / 2,
             (start[1] + second[(index + 1) % len(second)][1]) / 2)
            for index, start in enumerate(second)
        ],
    ]
    return any(_point_in_polygon(point, first, include_boundary=False) for point in candidates)


def _collection(snapshot: dict[str, Any], key: str, provider_key: str) -> list[dict[str, Any]]:
    value = snapshot.get(key)
    if value is None:
        value = snapshot.get(provider_key)
    if not isinstance(value, list):
        return []
    return value


def _rooms(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    return _collection(snapshot, "rooms", "roomInfoList")


def _walls(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    return _collection(snapshot, "walls", "wallProfile")


def _openings(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    return _collection(snapshot, "openings", "holeInfoList")


def _elements(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    return _collection(snapshot, "element_mesh_summary", "elementMeshInfoList")


def _room_id(room: dict[str, Any]) -> str:
    return str(room.get("roomId") or room.get("id") or "")


def _wall_id(wall: dict[str, Any]) -> str:
    return str(wall.get("wallId") or wall.get("id") or "")


def _opening_id(opening: dict[str, Any]) -> str:
    return str(opening.get("holeId") or opening.get("id") or "")


def _curve_type(wall: dict[str, Any]) -> str:
    location = wall.get("location")
    value = location.get("tp") if isinstance(location, dict) else None
    return str(value or wall.get("curve_type") or "").strip().casefold()


def _wall_endpoints(wall: dict[str, Any]) -> tuple[Point, Point]:
    start = _point(wall.get("start"))
    end = _point(wall.get("end"))
    location = wall.get("location")
    if (start is None or end is None) and isinstance(location, dict):
        start = start or _point(location.get("p0"))
        end = end or _point(location.get("p1"))
    if start is None or end is None:
        raise WallEditValidationError("WALL_GEOMETRY_INVALID")
    return start, end


def _room_polygon(room: dict[str, Any]) -> list[Point]:
    loop = room.get("roomContour") or room.get("geomLoop2d")
    if isinstance(loop, dict):
        curves = [curve for curve in loop.get("curves") or [] if isinstance(curve, dict)]
        if not curves:
            raise WallEditValidationError("ROOM_BOUNDARY_NOT_CLOSED")
        polygon: list[Point] = []
        previous_end: Point | None = None
        for curve in curves:
            if str(curve.get("tp") or "LS2").casefold() not in _STRAIGHT_CURVE_TYPES:
                raise WallEditValidationError("ROOM_CURVE_UNSUPPORTED")
            start = _point(curve.get("p0"))
            end = _point(curve.get("p1"))
            if start is None or end is None:
                raise WallEditValidationError("ROOM_BOUNDARY_NOT_CLOSED")
            if previous_end is not None and not _same_point(previous_end, start):
                raise WallEditValidationError("ROOM_BOUNDARY_NOT_CLOSED")
            polygon.append(start)
            previous_end = end
        if previous_end is None or not _same_point(previous_end, polygon[0]):
            raise WallEditValidationError("ROOM_BOUNDARY_NOT_CLOSED")
        return polygon
    for key in ("polygon", "points", "vertices"):
        value = room.get(key)
        if isinstance(value, list):
            polygon = [point for item in value if (point := _point(item)) is not None]
            if len(polygon) >= 3:
                if _same_point(polygon[0], polygon[-1]):
                    polygon.pop()
                return polygon
    raise WallEditValidationError("ROOM_BOUNDARY_NOT_CLOSED")


def _element_polygon(element: dict[str, Any]) -> list[Point]:
    for key in ("polygon", "points", "vertices"):
        value = element.get(key)
        if isinstance(value, list):
            polygon = [point for item in value if (point := _point(item)) is not None]
            if len(polygon) >= 3:
                return polygon
    loop = element.get("geomLoop2d")
    if isinstance(loop, dict):
        proxy = {"roomContour": loop}
        try:
            return _room_polygon(proxy)
        except WallEditValidationError:
            return []
    return []


def _set_wall_endpoints(wall: dict[str, Any], start: Point, end: Point) -> None:
    wall["start"] = [start[0], start[1]]
    wall["end"] = [end[0], end[1]]
    location = wall.get("location")
    if not isinstance(location, dict):
        location = {"tp": "LS2"}
        wall["location"] = location
    location["p0"] = {"x": start[0], "y": start[1]}
    location["p1"] = {"x": end[0], "y": end[1]}


def _set_room_polygon(room: dict[str, Any], polygon: list[Point]) -> None:
    room["roomContour"] = {
        "curves": [
            {
                "tp": "LS2",
                "p0": {"x": start[0], "y": start[1]},
                "p1": {"x": end[0], "y": end[1]},
            }
            for start, end in zip(polygon, [*polygon[1:], polygon[0]], strict=True)
        ]
    }
    room["area"] = _polygon_area(polygon) / 1_000_000


def _explicit_boolean(item: dict[str, Any], keys: tuple[str, ...]) -> bool | None:
    for key in keys:
        if key not in item:
            continue
        value = item[key]
        if isinstance(value, bool):
            return value
        if value in (0, 1):
            return bool(value)
        return None
    return None


def _adjacent_room_ids(
    wall: dict[str, Any],
    rooms: list[dict[str, Any]],
) -> list[str]:
    explicit = wall.get("adjacent_room_ids")
    if explicit is None:
        explicit = wall.get("adjacentRoomIds")
    if isinstance(explicit, list):
        return list(dict.fromkeys(str(value) for value in explicit if str(value)))
    start, end = _wall_endpoints(wall)
    midpoint = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
    adjacent: list[str] = []
    for room in rooms:
        try:
            polygon = _room_polygon(room)
        except WallEditValidationError:
            continue
        boundary = [
            (polygon[index], polygon[(index + 1) % len(polygon)])
            for index in range(len(polygon))
        ]
        if all(
            any(_point_on_segment(point, edge_start, edge_end) for edge_start, edge_end in boundary)
            for point in (start, midpoint, end)
        ):
            adjacent.append(_room_id(room))
    return adjacent


def _wall_hits_element(wall: dict[str, Any], element: dict[str, Any]) -> bool:
    polygon = _element_polygon(element)
    if len(polygon) < 3:
        return False
    start, end = _wall_endpoints(wall)
    if _point_in_polygon(start, polygon, include_boundary=True) or _point_in_polygon(
        end, polygon, include_boundary=True
    ):
        return True
    return any(
        _segments_intersect(start, end, edge_start, polygon[(index + 1) % len(polygon)])
        for index, edge_start in enumerate(polygon)
    )


def _has_endpoint_support(wall: dict[str, Any], walls: list[dict[str, Any]]) -> bool:
    start, end = _wall_endpoints(wall)
    direction = (end[0] - start[0], end[1] - start[1])
    for endpoint in (start, end):
        supported = False
        for candidate in walls:
            if candidate is wall or _curve_type(candidate) not in _STRAIGHT_CURVE_TYPES:
                continue
            candidate_start, candidate_end = _wall_endpoints(candidate)
            if not (
                _same_point(endpoint, candidate_start)
                or _same_point(endpoint, candidate_end)
            ):
                continue
            candidate_direction = (
                candidate_end[0] - candidate_start[0],
                candidate_end[1] - candidate_start[1],
            )
            if abs(
                direction[0] * candidate_direction[1]
                - direction[1] * candidate_direction[0]
            ) > GEOMETRY_EPS_MM:
                supported = True
                break
        if not supported:
            return False
    return True


def _capability_for_wall(
    wall: dict[str, Any],
    rooms: list[dict[str, Any]],
    walls: list[dict[str, Any]],
    elements: list[dict[str, Any]],
) -> WallEditCapability:
    wall_id = _wall_id(wall)
    try:
        adjacent = _adjacent_room_ids(wall, rooms)
        start, end = _wall_endpoints(wall)
    except WallEditValidationError:
        return WallEditCapability(wall_id, False, [], "WALL_GEOMETRY_INVALID", [])
    reason: str | None = None
    exterior = _explicit_boolean(wall, ("is_exterior", "isExterior", "exterior"))
    load_bearing = _explicit_boolean(
        wall,
        ("load_bearing", "loadBearing", "isLoadBearing", "isBearingWall"),
    )
    room_ids = {_room_id(room) for room in rooms}
    if exterior is True:
        reason = "EXTERIOR_WALL"
    elif _curve_type(wall) not in _STRAIGHT_CURVE_TYPES:
        reason = "CURVED_OR_UNSUPPORTED_WALL"
    elif load_bearing is True:
        reason = "LOAD_BEARING_WALL"
    elif load_bearing is not False:
        reason = "UNKNOWN_LOAD_BEARING"
    elif len(adjacent) != 2 or len(set(adjacent)) != 2 or not set(adjacent) <= room_ids:
        reason = "INVALID_ADJACENCY"
    elif math.dist(start, end) < MIN_WALL_LENGTH_MM:
        reason = "WALL_TOO_SHORT"
    elif any(_wall_hits_element(wall, element) for element in elements):
        reason = "STRUCTURAL_ELEMENT_CONFLICT"
    elif not _has_endpoint_support(wall, walls):
        reason = "INVALID_ENDPOINT_SUPPORT"
    return WallEditCapability(
        wall_id=wall_id,
        editable=reason is None,
        allowed_operations=["MOVE_WALL", "DELETE_WALL"] if reason is None else [],
        blocked_reason=reason,
        adjacent_room_ids=adjacent,
    )


def build_wall_edit_capabilities(snapshot: dict[str, Any]) -> list[WallEditCapability]:
    rooms = _rooms(snapshot)
    walls = _walls(snapshot)
    elements = _elements(snapshot)
    return [
        _capability_for_wall(wall, rooms, walls, elements)
        for wall in walls
    ]


def _raw_points(snapshot: dict[str, Any]) -> list[Point]:
    points: list[Point] = []
    for wall in _walls(snapshot):
        for value in (wall.get("start"), wall.get("end")):
            if (point := _point(value)) is not None:
                points.append(point)
        location = wall.get("location")
        if isinstance(location, dict):
            for key in ("p0", "p1"):
                if (point := _point(location.get(key))) is not None:
                    points.append(point)
    for room in _rooms(snapshot):
        try:
            points.extend(_room_polygon(room))
        except WallEditValidationError:
            pass
    for opening in _openings(snapshot):
        for key in ("start", "end"):
            if (point := _point(opening.get(key))) is not None:
                points.append(point)
    for element in _elements(snapshot):
        points.extend(_element_polygon(element))
    return points


def _validate_coordinates(snapshot: dict[str, Any]) -> None:
    if any(abs(x) > MAX_COORD_MM or abs(y) > MAX_COORD_MM for x, y in _raw_points(snapshot)):
        raise WallEditValidationError("COORDINATE_OUT_OF_RANGE")


def _validate_rooms(snapshot: dict[str, Any]) -> list[tuple[str, list[Point]]]:
    polygons: list[tuple[str, list[Point]]] = []
    for room in _rooms(snapshot):
        polygon = _room_polygon(room)
        if len(polygon) < 3 or _polygon_self_intersects(polygon):
            raise WallEditValidationError("ROOM_SELF_INTERSECTION")
        if _polygon_area(polygon) < MIN_ROOM_AREA_MM2:
            raise WallEditValidationError("ROOM_AREA_TOO_SMALL")
        polygons.append((_room_id(room), polygon))
    for index, (_, first) in enumerate(polygons):
        for _, second in polygons[index + 1 :]:
            if _polygons_overlap(first, second):
                raise WallEditValidationError("ROOM_OVERLAP")
    return polygons


def _validate_walls(snapshot: dict[str, Any]) -> None:
    walls = _walls(snapshot)
    for wall in walls:
        start, end = _wall_endpoints(wall)
        if math.dist(start, end) < MIN_WALL_LENGTH_MM:
            raise WallEditValidationError("WALL_TOO_SHORT")
    for index, first in enumerate(walls):
        first_start, first_end = _wall_endpoints(first)
        for second in walls[index + 1 :]:
            second_start, second_end = _wall_endpoints(second)
            if abs(_cross(first_start, first_end, second_start)) > GEOMETRY_EPS_MM:
                continue
            if abs(_cross(first_start, first_end, second_end)) > GEOMETRY_EPS_MM:
                continue
            axis = (
                0
                if abs(first_end[0] - first_start[0])
                >= abs(first_end[1] - first_start[1])
                else 1
            )
            overlap = min(
                max(first_start[axis], first_end[axis]),
                max(second_start[axis], second_end[axis]),
            ) - max(
                min(first_start[axis], first_end[axis]),
                min(second_start[axis], second_end[axis]),
            )
            if overlap > GEOMETRY_EPS_MM:
                raise WallEditValidationError("WALL_OVERLAP")


def _opening_points(opening: dict[str, Any]) -> tuple[Point, Point] | None:
    start = _point(opening.get("start"))
    end = _point(opening.get("end"))
    if start is not None and end is not None:
        return start, end
    location = opening.get("location")
    if isinstance(location, dict):
        start = _point(location.get("p0"))
        end = _point(location.get("p1"))
        if start is not None and end is not None:
            return start, end
    return None


def _validate_openings(snapshot: dict[str, Any]) -> None:
    walls = {_wall_id(wall): wall for wall in _walls(snapshot)}
    for opening in _openings(snapshot):
        hosts = opening_host_ids(opening)
        if not hosts:
            continue
        host = next((walls[host_id] for host_id in hosts if host_id in walls), None)
        if host is None:
            raise WallEditValidationError("OPENING_HOST_MISSING")
        points = _opening_points(opening)
        if points is None:
            raise WallEditValidationError("OPENING_GEOMETRY_INVALID")
        host_start, host_end = _wall_endpoints(host)
        if not all(_point_on_segment(point, host_start, host_end) for point in points):
            raise WallEditValidationError("OPENING_OUTSIDE_HOST_WALL")


def _validate_structural_elements(snapshot: dict[str, Any]) -> None:
    for wall in _walls(snapshot):
        if any(_wall_hits_element(wall, element) for element in _elements(snapshot)):
            raise WallEditValidationError("STRUCTURAL_ELEMENT_CONFLICT")


def validate_edited_structure(snapshot: dict[str, Any]) -> None:
    _validate_coordinates(snapshot)
    _validate_rooms(snapshot)
    _validate_walls(snapshot)
    _validate_openings(snapshot)
    _validate_structural_elements(snapshot)


def _replace_point(point: Point, replacements: list[tuple[Point, Point]]) -> Point:
    for old, new in replacements:
        if _same_point(point, old):
            return new
    return point


def _translate_opening(opening: dict[str, Any], delta: Point) -> None:
    points = _opening_points(opening)
    if points is None:
        raise WallEditValidationError("OPENING_GEOMETRY_INVALID")
    start = (points[0][0] + delta[0], points[0][1] + delta[1])
    end = (points[1][0] + delta[0], points[1][1] + delta[1])
    opening["start"] = [start[0], start[1]]
    opening["end"] = [end[0], end[1]]
    location = opening.get("location")
    if isinstance(location, dict):
        location["p0"] = {"x": start[0], "y": start[1]}
        location["p1"] = {"x": end[0], "y": end[1]}


def _move_wall(
    snapshot: dict[str, Any],
    wall: dict[str, Any],
    operation: dict[str, Any],
) -> list[str]:
    delta_x = _number(operation.get("delta_x_mm"))
    delta_y = _number(operation.get("delta_y_mm"))
    if delta_x is None or delta_y is None or math.hypot(delta_x, delta_y) <= GEOMETRY_EPS_MM:
        raise WallEditValidationError("MOVE_VECTOR_INVALID")
    start, end = _wall_endpoints(wall)
    wall_vector = (end[0] - start[0], end[1] - start[1])
    dot = wall_vector[0] * delta_x + wall_vector[1] * delta_y
    tolerance = max(1.0, math.hypot(*wall_vector) * math.hypot(delta_x, delta_y) * 1e-6)
    if abs(dot) > tolerance:
        raise WallEditValidationError("MOVE_VECTOR_NOT_NORMAL")
    new_start = (start[0] + delta_x, start[1] + delta_y)
    new_end = (end[0] + delta_x, end[1] + delta_y)
    replacements = [(start, new_start), (end, new_end)]
    for candidate in _walls(snapshot):
        candidate_start, candidate_end = _wall_endpoints(candidate)
        updated_start = _replace_point(candidate_start, replacements)
        updated_end = _replace_point(candidate_end, replacements)
        if updated_start != candidate_start or updated_end != candidate_end:
            _set_wall_endpoints(candidate, updated_start, updated_end)
    changed_room_ids: list[str] = []
    for room in _rooms(snapshot):
        polygon = _room_polygon(room)
        updated = [_replace_point(point, replacements) for point in polygon]
        if updated != polygon:
            _set_room_polygon(room, updated)
            changed_room_ids.append(_room_id(room))
    wall_id = _wall_id(wall)
    for opening in _openings(snapshot):
        if wall_id in opening_host_ids(opening):
            _translate_opening(opening, (delta_x, delta_y))
    validate_edited_structure(snapshot)
    return changed_room_ids


def _edge_key(start: Point, end: Point) -> tuple[Point, Point]:
    rounded_start = (round(start[0], 6), round(start[1], 6))
    rounded_end = (round(end[0], 6), round(end[1], 6))
    return tuple(sorted((rounded_start, rounded_end)))  # type: ignore[return-value]


def _merge_polygons(first: list[Point], second: list[Point]) -> list[Point]:
    edges: dict[tuple[Point, Point], list[tuple[Point, Point]]] = {}
    for polygon in (first, second):
        for start, end in zip(polygon, [*polygon[1:], polygon[0]], strict=True):
            edges.setdefault(_edge_key(start, end), []).append((start, end))
    boundary_edges = [items[0] for items in edges.values() if len(items) == 1]
    shared_edges = [items for items in edges.values() if len(items) == 2]
    if not shared_edges or len(boundary_edges) < 3:
        raise WallEditValidationError("ROOM_MERGE_TOPOLOGY_INVALID")

    adjacency: dict[Point, list[Point]] = {}
    for start, end in boundary_edges:
        adjacency.setdefault(start, []).append(end)
        adjacency.setdefault(end, []).append(start)
    if any(len(neighbours) != 2 for neighbours in adjacency.values()):
        raise WallEditValidationError("ROOM_MERGE_TOPOLOGY_INVALID")
    origin = min(adjacency)
    polygon = [origin]
    previous: Point | None = None
    current = origin
    for _ in range(len(boundary_edges)):
        neighbours = sorted(adjacency[current])
        next_point = next((point for point in neighbours if point != previous), None)
        if next_point is None:
            raise WallEditValidationError("ROOM_MERGE_TOPOLOGY_INVALID")
        if next_point == origin:
            break
        polygon.append(next_point)
        previous, current = current, next_point
    if len(polygon) != len(boundary_edges):
        raise WallEditValidationError("ROOM_MERGE_TOPOLOGY_INVALID")
    if _polygon_self_intersects(polygon):
        raise WallEditValidationError("ROOM_MERGE_TOPOLOGY_INVALID")
    return polygon


def _merged_room_id(first_id: str, second_id: str, wall_id: str) -> str:
    identity = "|".join([*sorted((first_id, second_id)), wall_id])
    return f"merged-{sha256(identity.encode()).hexdigest()[:20]}"


def _delete_wall(
    snapshot: dict[str, Any],
    wall: dict[str, Any],
    operation: dict[str, Any],
) -> tuple[list[str], list[str], list[str]]:
    wall_id = _wall_id(wall)
    hosted = [
        opening for opening in _openings(snapshot) if wall_id in opening_host_ids(opening)
    ]
    if hosted and operation.get("remove_hosted_openings") is not True:
        raise WallEditValidationError("HOSTED_OPENING_CONFIRMATION_REQUIRED")
    adjacent_ids = _adjacent_room_ids(wall, _rooms(snapshot))
    adjacent = [room for room in _rooms(snapshot) if _room_id(room) in adjacent_ids]
    if len(adjacent) != 2:
        raise WallEditValidationError("INVALID_ADJACENCY")
    first, second = adjacent
    first_polygon = _room_polygon(first)
    second_polygon = _room_polygon(second)
    merged_polygon = _merge_polygons(first_polygon, second_polygon)
    first_area = _polygon_area(first_polygon)
    second_area = _polygon_area(second_polygon)
    inherited = first if first_area >= second_area else second
    merged = deepcopy(inherited)
    removed_room_ids = [_room_id(first), _room_id(second)]
    merged_id = _merged_room_id(removed_room_ids[0], removed_room_ids[1], wall_id)
    merged["roomId"] = merged_id
    if "id" in merged:
        merged["id"] = merged_id
    _set_room_polygon(merged, merged_polygon)

    rooms = _rooms(snapshot)
    rooms[:] = [room for room in rooms if room not in adjacent]
    rooms.append(merged)
    walls = _walls(snapshot)
    walls[:] = [candidate for candidate in walls if candidate is not wall]
    for candidate in walls:
        for key in ("adjacent_room_ids", "adjacentRoomIds"):
            value = candidate.get(key)
            if not isinstance(value, list):
                continue
            replaced = [
                merged_id if str(room_id) in removed_room_ids else str(room_id)
                for room_id in value
            ]
            candidate[key] = list(dict.fromkeys(replaced))
    openings = _openings(snapshot)
    removed_opening_ids = [_opening_id(opening) for opening in hosted]
    openings[:] = [opening for opening in openings if opening not in hosted]
    validate_edited_structure(snapshot)
    return [merged_id], removed_room_ids, removed_opening_ids


def _operation_id(operation: dict[str, Any]) -> str:
    return str(operation.get("operation_id") or "").strip()


def apply_wall_edit_operations(
    snapshot: dict[str, Any],
    operations: list[dict[str, Any]],
) -> WallEditResult:
    if len(operations) > MAX_OPERATIONS:
        raise WallEditValidationError("TOO_MANY_OPERATIONS")
    operation_ids = [_operation_id(operation) for operation in operations]
    if any(not operation_id for operation_id in operation_ids) or len(set(operation_ids)) != len(
        operation_ids
    ):
        raise WallEditValidationError("OPERATION_ID_INVALID")

    edited = deepcopy(snapshot)
    changed_room_ids: list[str] = []
    removed_room_ids: list[str] = []
    removed_opening_ids: list[str] = []
    for operation in operations:
        wall_id = str(operation.get("wall_id") or "")
        wall = next(
            (
                candidate
                for candidate in _walls(edited)
                if _wall_id(candidate) == wall_id
            ),
            None,
        )
        if wall is None:
            raise WallEditValidationError("WALL_NOT_FOUND")
        capability = next(
            item for item in build_wall_edit_capabilities(edited) if item.wall_id == wall_id
        )
        if not capability.editable:
            raise WallEditValidationError(capability.blocked_reason or "WALL_NOT_EDITABLE")
        operation_type = str(operation.get("type") or "").upper()
        if operation_type == "MOVE_WALL":
            changed_room_ids.extend(_move_wall(edited, wall, operation))
        elif operation_type == "DELETE_WALL":
            changed, removed_rooms, removed_openings = _delete_wall(
                edited,
                wall,
                operation,
            )
            changed_room_ids.extend(changed)
            removed_room_ids.extend(removed_rooms)
            removed_opening_ids.extend(removed_openings)
        else:
            raise WallEditValidationError("OPERATION_TYPE_UNSUPPORTED")
    validate_edited_structure(edited)
    return WallEditResult(
        structure_snapshot=edited,
        changed_room_ids=list(dict.fromkeys(changed_room_ids)),
        removed_room_ids=list(dict.fromkeys(removed_room_ids)),
        removed_opening_ids=list(dict.fromkeys(removed_opening_ids)),
        warnings=[],
    )
