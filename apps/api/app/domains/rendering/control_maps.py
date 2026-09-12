import logging
import math
import struct
import zlib
from collections import Counter
from dataclasses import dataclass, replace
from typing import Any

from app.core.storage import Storage
from app.domains.floorplans.openings import (
    normalize_opening_kind as canonical_opening_kind,
)
from app.domains.floorplans.openings import (
    opening_host_ids,
    opening_plan_span,
    opening_raw_type,
    opening_subtype,
    opening_vertical_range_mm,
)
from app.domains.floorplans.room_surfaces import (
    RoomCeiling,
    resolve_room_ceiling,
    wall_vertical_range,
)
from app.domains.rendering.placement_sources import (
    InstallationSource,
    SceneInstallationFacts,
    read_scene_installation_source,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Point2D:
    x: float
    y: float


@dataclass(frozen=True)
class RoomGeometry:
    id: str
    name: str
    room_type: str
    area: float | None
    polygon: list[Point2D]
    installation_source: InstallationSource[SceneInstallationFacts] | None = None
    ceiling: RoomCeiling | None = None


@dataclass(frozen=True)
class WallGeometry:
    id: str
    curve_type: str
    points: list[Point2D]
    thickness: float | None
    bottom_mm: float | None = None
    top_mm: float | None = None
    vertical_source: str | None = None


@dataclass(frozen=True)
class OpeningGeometry:
    id: str
    kind: str
    points: list[Point2D]
    host_ids: list[str]
    raw_type: str | None = None
    subtype: str | None = None
    sill_mm: float | None = None
    head_mm: float | None = None


def normalize_opening_kind(item: dict[str, Any], fallback: str = "opening") -> str:
    """兼容旧调用，同时把类型解释集中到 floorplans 领域唯一入口。"""

    return canonical_opening_kind(item) or fallback


def opening_height_range_m(
    opening: OpeningGeometry,
    ceiling_height: float,
) -> tuple[float, float]:
    """控制图使用结构快照真实标高；旧数据缺失时保留版本化既有默认。"""

    if (
        opening.sill_mm is not None
        and opening.head_mm is not None
        and 0 <= opening.sill_mm < opening.head_mm
    ):
        low = opening.sill_mm / 1000
        high = min(opening.head_mm / 1000, ceiling_height)
        if low < high:
            return low, high
    if opening.kind == "window":
        return 0.9, min(2.2, ceiling_height)
    return 0.0, min(2.1, ceiling_height)


@dataclass(frozen=True)
class StructuralElementGeometry:
    id: str
    kind: str
    polygon: list[Point2D]


@dataclass(frozen=True)
class SpatialModel:
    rooms: list[RoomGeometry]
    walls: list[WallGeometry]
    openings: list[OpeningGeometry]
    structural_elements: list[StructuralElementGeometry]


@dataclass(frozen=True)
class ControlMap:
    name: str
    content_type: str
    data: bytes


@dataclass(frozen=True)
class StoredControlMap:
    name: str
    path: str
    url: str
    content_type: str
    size_bytes: int


class SpatialModelBuilder:
    def build(self, source: dict[str, Any]) -> SpatialModel:
        structure_infos = self._extract_structure_infos(source)
        if structure_infos is not None:
            model = self._build_from_structure_infos(structure_infos)
            raw_rooms = {
                str(item.get("id") or "room"): item for item in structure_infos
                if str(item.get("tp") or "").casefold() == "room"
            }
        else:
            model = self._build_from_mock_mesh(source)
            raw_rooms = {
                str(item.get("roomId") or item.get("id") or f"room-{index}"): item
                for index, item in enumerate(source.get("roomInfoList") or [])
                if isinstance(item, dict)
            }
        return replace(model, rooms=[
            replace(room, ceiling=resolve_room_ceiling(
                room, model.walls, model.structural_elements, raw_rooms.get(room.id, {}),
            ))
            for room in model.rooms
        ])

    def _extract_structure_infos(self, source: dict[str, Any]) -> list[dict[str, Any]] | None:
        direct = source.get("structureInfos")
        if isinstance(direct, list):
            return [item for item in direct if isinstance(item, dict)]

        data = source.get("d")
        if isinstance(data, dict) and isinstance(data.get("structureInfos"), list):
            return [item for item in data["structureInfos"] if isinstance(item, dict)]
        return None

    def _build_from_structure_infos(
        self,
        structure_infos: list[dict[str, Any]],
    ) -> SpatialModel:
        rooms: list[RoomGeometry] = []
        walls: list[WallGeometry] = []
        openings: list[OpeningGeometry] = []
        structural_elements: list[StructuralElementGeometry] = []

        for item in structure_infos:
            item_type = str(item.get("tp") or "").strip()
            normalized_type = item_type.casefold()
            item_id = str(item.get("id") or normalized_type)

            if normalized_type == "room":
                polygon = self._curve_loop_points(item.get("roomContour"))
                if polygon:
                    rooms.append(
                        RoomGeometry(
                            id=item_id,
                            name=str(item.get("roomName") or ""),
                            room_type=str(item.get("roomType") or ""),
                            area=self._optional_float(item.get("area")),
                            polygon=polygon,
                            installation_source=read_scene_installation_source(
                                item.get("installation_context"), room_id=item_id,
                            ),
                        )
                    )
            elif normalized_type == "wall":
                points = self._location_points(item.get("location"))
                if len(points) >= 2:
                    walls.append(
                        WallGeometry(
                            id=item_id,
                            curve_type=str((item.get("location") or {}).get("tp") or "LS2"),
                            points=points,
                            thickness=self._optional_float(item.get("thickness")),
                            bottom_mm=wall_vertical_range(item)[0],
                            top_mm=wall_vertical_range(item)[1],
                            vertical_source=wall_vertical_range(item)[2],
                        )
                    )
            elif canonical_opening_kind(item) is not None:
                points = self._opening_points(item)
                if len(points) >= 2:
                    kind = normalize_opening_kind(item)
                    vertical = opening_vertical_range_mm(item)
                    openings.append(
                        OpeningGeometry(
                            id=item_id,
                            kind=kind,
                            points=points,
                            host_ids=opening_host_ids(item),
                            raw_type=opening_raw_type(item),
                            subtype=opening_subtype(item, kind),
                            sill_mm=vertical[0] if vertical else None,
                            head_mm=vertical[1] if vertical else None,
                        )
                    )
            elif normalized_type in {"beam", "floorhole", "pillar"}:
                polygon = self._curve_loop_points(item.get("geomLoop2d"))
                if polygon:
                    structural_elements.append(
                        StructuralElementGeometry(
                            id=item_id,
                            kind=item_type,
                            polygon=polygon,
                        )
                    )

        return SpatialModel(
            rooms=rooms,
            walls=walls,
            openings=self._validate_opening_hosts(openings, walls),
            structural_elements=structural_elements,
        )

    def _build_from_mock_mesh(self, source: dict[str, Any]) -> SpatialModel:
        walls = []
        for wall in source.get("wallProfile") or []:
            if not isinstance(wall, dict):
                continue
            start = self._list_point(wall.get("start"))
            end = self._list_point(wall.get("end"))
            location_points = self._location_points(wall.get("location"))
            if start is not None and end is not None:
                points = [start, end]
            elif len(location_points) >= 2:
                points = location_points
            else:
                continue
            walls.append(
                WallGeometry(
                    id=str(wall.get("wallId") or wall.get("id") or "wall"),
                    curve_type=str((wall.get("location") or {}).get("tp") or "LS2"),
                    points=points,
                    thickness=self._optional_float(wall.get("thickness")),
                    bottom_mm=wall_vertical_range(wall)[0],
                    top_mm=wall_vertical_range(wall)[1],
                    vertical_source=wall_vertical_range(wall)[2],
                )
            )

        openings = []
        for hole in source.get("holeInfoList") or []:
            if not isinstance(hole, dict):
                continue
            points = self._opening_points(hole)
            if len(points) < 2:
                continue
            kind = normalize_opening_kind(hole)
            vertical = opening_vertical_range_mm(hole)
            openings.append(
                OpeningGeometry(
                    id=str(hole.get("holeId") or hole.get("id") or "opening"),
                    kind=kind,
                    points=points,
                    host_ids=opening_host_ids(hole),
                    raw_type=opening_raw_type(hole),
                    subtype=opening_subtype(hole, kind),
                    sill_mm=vertical[0] if vertical else None,
                    head_mm=vertical[1] if vertical else None,
                )
            )

        rooms = self._mock_rooms_from_room_contours(source)
        if not rooms:
            rooms = self._mock_rooms_from_wall_bounds(source, walls)
        structural_elements = self._mock_structural_elements(source, rooms)
        return SpatialModel(
            rooms=rooms,
            walls=walls,
            openings=self._validate_opening_hosts(openings, walls),
            structural_elements=structural_elements,
        )

    def _mock_rooms_from_room_contours(self, source: dict[str, Any]) -> list[RoomGeometry]:
        rooms: list[RoomGeometry] = []
        room_infos = [item for item in source.get("roomInfoList") or [] if isinstance(item, dict)]
        for index, room_info in enumerate(room_infos):
            polygon = self._curve_loop_points(room_info.get("roomContour"))
            if not polygon:
                polygon = self._curve_loop_points(room_info.get("geomLoop2d"))
            if not polygon:
                continue
            room_id = str(room_info.get("roomId") or room_info.get("id") or f"room-{index}")
            rooms.append(
                RoomGeometry(
                    id=room_id,
                    name=str(room_info.get("name") or room_info.get("roomName") or ""),
                    room_type=str(room_info.get("roomType") or ""),
                    area=self._optional_float(room_info.get("area")),
                    polygon=polygon,
                    installation_source=read_scene_installation_source(
                        room_info.get("installation_context"), room_id=room_id,
                    ),
                )
            )
        return rooms

    def _mock_rooms_from_wall_bounds(
        self,
        source: dict[str, Any],
        walls: list[WallGeometry],
    ) -> list[RoomGeometry]:
        room_infos = [item for item in source.get("roomInfoList") or [] if isinstance(item, dict)]
        points = [point for wall in walls for point in wall.points]
        if not room_infos or not points:
            return []

        min_x = min(point.x for point in points)
        max_x = max(point.x for point in points)
        min_y = min(point.y for point in points)
        max_y = max(point.y for point in points)
        polygon = [
            Point2D(min_x, min_y),
            Point2D(max_x, min_y),
            Point2D(max_x, max_y),
            Point2D(min_x, max_y),
        ]
        first_room = room_infos[0]
        return [
            RoomGeometry(
                id=str(first_room.get("roomId") or "room"),
                name=str(first_room.get("name") or ""),
                room_type=str(first_room.get("roomType") or ""),
                area=self._optional_float(first_room.get("area")),
                polygon=polygon,
            )
        ]

    def _mock_structural_elements(
        self,
        source: dict[str, Any],
        rooms: list[RoomGeometry],
    ) -> list[StructuralElementGeometry]:
        elements: list[StructuralElementGeometry] = []
        for index, element in enumerate(source.get("elementMeshInfoList") or []):
            if not isinstance(element, dict):
                continue
            polygon = self._mesh_element_polygon(element)
            if not polygon:
                polygon = self._mock_element_marker_polygon(element, rooms, index)
            if not polygon:
                continue
            elements.append(
                StructuralElementGeometry(
                    id=str(element.get("elementId") or element.get("id") or f"element-{index}"),
                    kind=str(
                        element.get("type")
                        or element.get("elementType")
                        or element.get("tp")
                        or "element"
                    ),
                    polygon=polygon,
                )
            )
        return elements

    def _mesh_element_polygon(self, element: dict[str, Any]) -> list[Point2D]:
        loop_points = self._curve_loop_points(element.get("geomLoop2d"))
        if loop_points:
            return loop_points

        for key in ("polygon", "points", "vertices"):
            points = self._point_sequence(element.get(key))
            if len(points) >= 3:
                return points

        bbox = element.get("bbox") or element.get("boundingBox")
        return self._bbox_polygon(bbox)

    def _mock_element_marker_polygon(
        self,
        element: dict[str, Any],
        rooms: list[RoomGeometry],
        index: int,
    ) -> list[Point2D]:
        if not rooms:
            return []
        room_id = str(element.get("roomId") or "")
        room = next((candidate for candidate in rooms if candidate.id == room_id), rooms[0])
        min_x = min(point.x for point in room.polygon)
        max_x = max(point.x for point in room.polygon)
        min_y = min(point.y for point in room.polygon)
        max_y = max(point.y for point in room.polygon)
        span_x = max(max_x - min_x, 1.0)
        span_y = max(max_y - min_y, 1.0)
        size = max(min(span_x, span_y) * 0.06, 80.0)
        fraction = (index % 5 + 1) / 6
        center_x = min_x + span_x * fraction
        center_y = min_y + span_y * (0.2 + 0.12 * (index % 3))
        return [
            Point2D(center_x - size / 2, center_y - size / 2),
            Point2D(center_x + size / 2, center_y - size / 2),
            Point2D(center_x + size / 2, center_y + size / 2),
            Point2D(center_x - size / 2, center_y + size / 2),
        ]

    def _location_points(self, location: Any) -> list[Point2D]:
        if not isinstance(location, dict):
            return []
        location_type = str(location.get("tp") or "LS2").upper()
        if location_type == "LS2":
            p0 = self._dict_point(location.get("p0"))
            p1 = self._dict_point(location.get("p1"))
            return [point for point in (p0, p1) if point is not None]
        if location_type == "ARC2":
            return self._arc_points(location)
        return []

    def _arc_points(self, location: dict[str, Any], segments: int = 16) -> list[Point2D]:
        circle = location.get("circle")
        if not isinstance(circle, dict):
            return []
        center = self._dict_point(circle.get("c"))
        radius = self._optional_float(circle.get("r"))
        start = self._optional_float(location.get("s"))
        end = self._optional_float(location.get("e"))
        if center is None or radius is None or start is None or end is None:
            return []

        if end < start:
            end += math.tau
        return [
            Point2D(
                center.x + radius * math.cos(start + (end - start) * index / segments),
                center.y + radius * math.sin(start + (end - start) * index / segments),
            )
            for index in range(segments + 1)
        ]

    def _curve_loop_points(self, loop: Any) -> list[Point2D]:
        if not isinstance(loop, dict):
            return []
        points: list[Point2D] = []
        for curve in loop.get("curves") or []:
            if not isinstance(curve, dict):
                continue
            curve_points = self._location_points(curve)
            if len(curve_points) < 2:
                continue
            # ARC2 的中间采样点参与真实轮廓，不能只保留端点并把弧替换成弦。
            # 相邻曲线端点允许浮点误差；只去重连续接缝，不改变轮廓点的顺序。
            for point in curve_points:
                if not points or not self._same_point(points[-1], point):
                    points.append(point)

        if len(points) > 1 and self._same_point(points[0], points[-1]):
            points.pop()
        return points

    def _point_sequence(self, value: Any) -> list[Point2D]:
        if not isinstance(value, list):
            return []
        points = []
        for item in value:
            point = self._dict_point(item) or self._list_point(item)
            if point is not None:
                points.append(point)
        return points

    def _bbox_polygon(self, value: Any) -> list[Point2D]:
        if isinstance(value, dict):
            min_x = self._optional_float(value.get("minX") or value.get("min_x"))
            min_y = self._optional_float(value.get("minY") or value.get("min_y"))
            max_x = self._optional_float(value.get("maxX") or value.get("max_x"))
            max_y = self._optional_float(value.get("maxY") or value.get("max_y"))
        elif isinstance(value, list | tuple) and len(value) >= 4:
            min_x = self._optional_float(value[0])
            min_y = self._optional_float(value[1])
            max_x = self._optional_float(value[2])
            max_y = self._optional_float(value[3])
        else:
            return []

        if min_x is None or min_y is None or max_x is None or max_y is None:
            return []
        return [
            Point2D(min_x, min_y),
            Point2D(max_x, min_y),
            Point2D(max_x, max_y),
            Point2D(min_x, max_y),
        ]

    def _opening_points(self, item: dict[str, Any]) -> list[Point2D]:
        return [
            point
            for value in opening_plan_span(item)
            if (point := self._dict_point(value)) is not None
        ]

    def _validate_opening_hosts(
        self,
        openings: list[OpeningGeometry],
        walls: list[WallGeometry],
    ) -> list[OpeningGeometry]:
        wall_by_id = {wall.id: wall for wall in walls}
        for opening in openings:
            if not opening.host_ids:
                continue
            hosts = [
                wall_by_id[host_id]
                for host_id in opening.host_ids
                if host_id in wall_by_id
            ]
            if not hosts or not any(
                self._opening_lies_on_wall(opening, wall) for wall in hosts
            ):
                logger.warning(
                    "opening_host_mismatch opening_id=%s host_ids=%s",
                    opening.id,
                    opening.host_ids,
                )
        return openings

    def _opening_lies_on_wall(
        self,
        opening: OpeningGeometry,
        wall: WallGeometry,
    ) -> bool:
        if len(opening.points) < 2 or len(wall.points) < 2:
            return False
        tolerance = max((wall.thickness or 0.0) / 2 + 50.0, 100.0)
        return all(
            min(
                self._point_segment_distance(point, start, end)
                for start, end in zip(wall.points, wall.points[1:], strict=False)
            )
            <= tolerance
            for point in (opening.points[0], opening.points[-1])
        )

    def _point_segment_distance(
        self,
        point: Point2D,
        start: Point2D,
        end: Point2D,
    ) -> float:
        dx, dy = end.x - start.x, end.y - start.y
        length_squared = dx * dx + dy * dy
        if length_squared <= 1e-12:
            return math.dist((point.x, point.y), (start.x, start.y))
        ratio = max(
            0.0,
            min(
                1.0,
                ((point.x - start.x) * dx + (point.y - start.y) * dy)
                / length_squared,
            ),
        )
        projection = Point2D(start.x + ratio * dx, start.y + ratio * dy)
        return math.dist((point.x, point.y), (projection.x, projection.y))

    def _dict_point(self, value: Any) -> Point2D | None:
        if not isinstance(value, dict):
            return None
        x = self._optional_float(value.get("x"))
        y = self._optional_float(value.get("y"))
        if x is None or y is None:
            return None
        return Point2D(x, y)

    def _list_point(self, value: Any) -> Point2D | None:
        if not isinstance(value, list | tuple) or len(value) < 2:
            return None
        x = self._optional_float(value[0])
        y = self._optional_float(value[1])
        if x is None or y is None:
            return None
        return Point2D(x, y)

    def _optional_float(self, value: Any) -> float | None:
        if isinstance(value, int | float):
            return float(value)
        return None

    def _same_point(self, a: Point2D, b: Point2D) -> bool:
        return abs(a.x - b.x) < 1e-6 and abs(a.y - b.y) < 1e-6


class LayoutConstraintBuilder:
    def build(self, model: SpatialModel, room_type: str) -> list[str]:
        # 局部导入:room_openings 依赖本模块的几何数据类,顶层互引会成环
        from app.domains.rendering.room_openings import openings_for_room

        constraints: list[str] = []
        target_room = self._target_room(model.rooms, room_type)
        if target_room is not None:
            constraints.append(self._room_constraint(target_room))
        elif model.rooms:
            constraints.append(
                f"Floor plan contains {len(model.rooms)} room(s); "
                f"use the room that best matches {room_type.replace('_', ' ')}."
            )

        if model.walls:
            constraints.append(
                f"Keep {len(model.walls)} structural wall segment(s) as hard room boundaries."
            )
        # 开口约束只描述目标房间贴边归属的开口,与 prompt 计数同口径(问题 #3)
        scoped_openings = (
            openings_for_room(target_room, model.openings)
            if target_room is not None
            else model.openings
        )
        if scoped_openings:
            constraints.append(self._opening_constraint(scoped_openings))
        if model.structural_elements:
            constraints.append(self._structural_element_constraint(model.structural_elements))
        return constraints

    def _target_room(
        self,
        rooms: list[RoomGeometry],
        requested_room_type: str,
    ) -> RoomGeometry | None:
        if not rooms:
            return None

        requested = self._normalize(requested_room_type)
        for room in rooms:
            if self._normalize(room.room_type) == requested:
                return room

        if requested in {"masterbedroom", "bedroom"}:
            for room in rooms:
                normalized_type = self._normalize(room.room_type)
                normalized_name = self._normalize(room.name)
                if (
                    normalized_type == "bedroom"
                    or "主卧" in room.name
                    or "bedroom" in normalized_name
                ):
                    return room

        return rooms[0]

    def _room_constraint(self, room: RoomGeometry) -> str:
        parts = [
            f"Target room from floor plan: {room.name or room.id}, "
            f"type {room.room_type or 'unknown'}"
        ]
        if room.area is not None:
            parts.append(f"area {room.area:.1f} sqm")

        footprint = self._footprint(room.polygon)
        if footprint is not None:
            width_m, depth_m = footprint
            parts.append(f"approximate footprint {width_m:.1f}m x {depth_m:.1f}m")
        return ", ".join(parts) + "."

    def _opening_constraint(self, openings: list[OpeningGeometry]) -> str:
        counts = Counter(opening.kind for opening in openings)
        door_count = counts.get("door", 0)
        window_count = counts.get("window", 0)
        other_count = sum(
            count for kind, count in counts.items() if kind not in {"door", "window"}
        )
        return (
            "Preserve opening layout: "
            f"{door_count} door(s), {window_count} window(s), {other_count} opening(s)."
        )

    def _structural_element_constraint(
        self,
        elements: list[StructuralElementGeometry],
    ) -> str:
        counts = Counter(element.kind for element in elements)
        summary = ", ".join(f"{count} {kind}" for kind, count in sorted(counts.items()))
        return f"Avoid covering fixed structural elements: {summary}."

    def _footprint(self, polygon: list[Point2D]) -> tuple[float, float] | None:
        if not polygon:
            return None
        width = max(point.x for point in polygon) - min(point.x for point in polygon)
        depth = max(point.y for point in polygon) - min(point.y for point in polygon)
        if width <= 0 or depth <= 0:
            return None
        return width / 1000, depth / 1000

    def _normalize(self, value: str) -> str:
        return value.replace("_", "").replace(" ", "").casefold()


class CanvasTransform:
    def __init__(self, model: SpatialModel, width: int, height: int, margin: int = 32) -> None:
        points = self._all_points(model)
        if not points:
            points = [Point2D(0, 0), Point2D(1, 1)]
        self.width = width
        self.height = height
        self.min_x = min(point.x for point in points)
        self.max_x = max(point.x for point in points)
        self.min_y = min(point.y for point in points)
        self.max_y = max(point.y for point in points)
        span_x = max(self.max_x - self.min_x, 1.0)
        span_y = max(self.max_y - self.min_y, 1.0)
        self.scale = min((width - margin * 2) / span_x, (height - margin * 2) / span_y)
        self.offset_x = (width - span_x * self.scale) / 2
        self.offset_y = (height - span_y * self.scale) / 2

    def to_pixel(self, point: Point2D) -> tuple[int, int]:
        x = round((point.x - self.min_x) * self.scale + self.offset_x)
        y = round(self.height - ((point.y - self.min_y) * self.scale + self.offset_y))
        return x, y

    def _all_points(self, model: SpatialModel) -> list[Point2D]:
        points: list[Point2D] = []
        for room in model.rooms:
            points.extend(room.polygon)
        for wall in model.walls:
            points.extend(wall.points)
        for opening in model.openings:
            points.extend(opening.points)
        for element in model.structural_elements:
            points.extend(element.polygon)
        return points


class RasterCanvas:
    def __init__(self, width: int, height: int, background: tuple[int, int, int]) -> None:
        self.width = width
        self.height = height
        self.pixels = bytearray(background * (width * height))

    def fill_polygon(self, points: list[tuple[int, int]], color: tuple[int, int, int]) -> None:
        if len(points) < 3:
            return
        min_x = max(min(point[0] for point in points), 0)
        max_x = min(max(point[0] for point in points), self.width - 1)
        min_y = max(min(point[1] for point in points), 0)
        max_y = min(max(point[1] for point in points), self.height - 1)
        for y in range(min_y, max_y + 1):
            for x in range(min_x, max_x + 1):
                if self._point_in_polygon(x + 0.5, y + 0.5, points):
                    self.set_pixel(x, y, color)

    def draw_polyline(
        self,
        points: list[tuple[int, int]],
        color: tuple[int, int, int],
        thickness: int = 1,
        closed: bool = False,
    ) -> None:
        if len(points) < 2:
            return
        pairs = zip(points, points[1:], strict=False)
        for start, end in pairs:
            self.draw_line(start, end, color, thickness)
        if closed:
            self.draw_line(points[-1], points[0], color, thickness)

    def draw_line(
        self,
        start: tuple[int, int],
        end: tuple[int, int],
        color: tuple[int, int, int],
        thickness: int = 1,
    ) -> None:
        x0, y0 = start
        x1, y1 = end
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        radius = max(thickness // 2, 0)
        for step in range(steps + 1):
            x = round(x0 + (x1 - x0) * step / steps)
            y = round(y0 + (y1 - y0) * step / steps)
            self._draw_square(x, y, radius, color)

    def set_pixel(self, x: int, y: int, color: tuple[int, int, int]) -> None:
        if not (0 <= x < self.width and 0 <= y < self.height):
            return
        offset = (y * self.width + x) * 3
        self.pixels[offset : offset + 3] = bytes(color)

    def to_png(self) -> bytes:
        raw_rows = bytearray()
        stride = self.width * 3
        for row in range(self.height):
            raw_rows.append(0)
            start = row * stride
            raw_rows.extend(self.pixels[start : start + stride])
        return encode_rgb_png(self.width, self.height, bytes(raw_rows))

    def _draw_square(
        self,
        center_x: int,
        center_y: int,
        radius: int,
        color: tuple[int, int, int],
    ) -> None:
        for y in range(center_y - radius, center_y + radius + 1):
            for x in range(center_x - radius, center_x + radius + 1):
                self.set_pixel(x, y, color)

    def _point_in_polygon(
        self,
        x: float,
        y: float,
        points: list[tuple[int, int]],
    ) -> bool:
        inside = False
        j = len(points) - 1
        for i, point in enumerate(points):
            xi, yi = point
            xj, yj = points[j]
            intersects = (yi > y) != (yj > y) and (
                x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-9) + xi
            )
            if intersects:
                inside = not inside
            j = i
        return inside


class ControlMapRenderer:
    def __init__(self, width: int = 512, height: int = 512) -> None:
        self.width = width
        self.height = height

    def render(self, model: SpatialModel) -> list[ControlMap]:
        transform = CanvasTransform(model, self.width, self.height)
        return [
            ControlMap(
                name="room-mask",
                content_type="image/png",
                data=self._render_room_mask(model, transform),
            ),
            ControlMap(
                name="wall-lines",
                content_type="image/png",
                data=self._render_wall_lines(model, transform),
            ),
            ControlMap(
                name="opening-overlay",
                content_type="image/png",
                data=self._render_opening_overlay(model, transform),
            ),
        ]

    def _render_room_mask(self, model: SpatialModel, transform: CanvasTransform) -> bytes:
        canvas = RasterCanvas(self.width, self.height, (255, 255, 255))
        for room in model.rooms:
            canvas.fill_polygon(
                [transform.to_pixel(point) for point in room.polygon],
                (40, 40, 40),
            )
        return canvas.to_png()

    def _render_wall_lines(self, model: SpatialModel, transform: CanvasTransform) -> bytes:
        canvas = RasterCanvas(self.width, self.height, (255, 255, 255))
        self._draw_structural_elements(canvas, model, transform, fill_color=(225, 225, 225))
        for wall in model.walls:
            canvas.draw_polyline(
                [transform.to_pixel(point) for point in wall.points],
                (0, 0, 0),
                thickness=3,
            )
        return canvas.to_png()

    def _render_opening_overlay(self, model: SpatialModel, transform: CanvasTransform) -> bytes:
        canvas = RasterCanvas(self.width, self.height, (255, 255, 255))
        for wall in model.walls:
            canvas.draw_polyline(
                [transform.to_pixel(point) for point in wall.points],
                (55, 55, 55),
                thickness=2,
            )
        self._draw_structural_elements(canvas, model, transform, fill_color=(235, 235, 235))
        for opening in model.openings:
            canvas.draw_polyline(
                [transform.to_pixel(point) for point in opening.points],
                self._opening_color(opening.kind),
                thickness=5,
            )
        return canvas.to_png()

    def _draw_structural_elements(
        self,
        canvas: RasterCanvas,
        model: SpatialModel,
        transform: CanvasTransform,
        fill_color: tuple[int, int, int],
    ) -> None:
        for element in model.structural_elements:
            points = [transform.to_pixel(point) for point in element.polygon]
            canvas.fill_polygon(points, fill_color)
            canvas.draw_polyline(points, (120, 120, 120), thickness=1, closed=True)

    def _opening_color(self, kind: str) -> tuple[int, int, int]:
        if kind == "door":
            return (40, 125, 255)
        if kind == "window":
            # 与 semantic_map.PALETTE["window"] 同源(天蓝/青,玻璃联想,防读成挂画)
            return (80, 200, 235)
        return (255, 130, 0)


def store_control_maps(
    storage: Storage,
    job_id: str,
    control_maps: list[ControlMap],
) -> list[StoredControlMap]:
    stored_maps: list[StoredControlMap] = []
    for control_map in control_maps:
        stored = storage.put_bytes(
            f"render-jobs/{job_id}/control-maps/{control_map.name}.png",
            control_map.content_type,
            control_map.data,
        )
        stored_maps.append(
            StoredControlMap(
                name=control_map.name,
                path=stored.path,
                url=stored.url,
                content_type=stored.content_type,
                size_bytes=stored.size_bytes,
            )
        )
    return stored_maps


def encode_rgb_png(width: int, height: int, raw_rows: bytes) -> bytes:
    return _encode_png(width, height, color_type=2, raw_rows=raw_rows)


def encode_gray_png(width: int, height: int, raw_rows: bytes) -> bytes:
    """8-bit grayscale PNG（color type 0），与 encode_rgb_png 同一套 IHDR + filter-0 + zlib。"""
    return _encode_png(width, height, color_type=0, raw_rows=raw_rows)


def _encode_png(width: int, height: int, *, color_type: int, raw_rows: bytes) -> bytes:
    def chunk(chunk_type: bytes, data: bytes) -> bytes:
        checksum = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", checksum)

    return b"".join(
        [
            b"\x89PNG\r\n\x1a\n",
            chunk(
                b"IHDR",
                struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0),
            ),
            chunk(b"IDAT", zlib.compress(raw_rows)),
            chunk(b"IEND", b""),
        ]
    )


def _normalize_room_label(value: str) -> str:
    return value.replace("_", "").replace(" ", "").casefold()


def select_target_room(
    rooms: list[RoomGeometry], room_id: str | None, room_type: str
) -> RoomGeometry | None:
    """Pick the geometry room for a scene: stable id first, then room_type/name,
    then the sole room, else None (never silently return the wrong room among many).

    Worker / prompt / perspective 依赖此回退顺序（见 scene-room-id-join 方案）。
    SceneSpec 冻结路径不得使用本函数的回退：见 ``freeze_job_scenes`` 内精确 ID 查找。
    """
    if not rooms:
        return None
    if room_id:
        for room in rooms:
            if room.id == room_id:
                return room
    target = _normalize_room_label(room_type)
    if target:
        for room in rooms:
            if _normalize_room_label(room.room_type) == target:
                return room
        for room in rooms:
            if _normalize_room_label(room.name) == target:
                return room
    if len(rooms) == 1:
        return rooms[0]
    return None
