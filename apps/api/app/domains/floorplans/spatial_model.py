import logging
import math
from dataclasses import dataclass, replace
from typing import Any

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


