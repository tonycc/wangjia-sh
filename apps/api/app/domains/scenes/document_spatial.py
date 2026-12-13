"""从 PlanDocument（含墙体编辑结果）直接构建渲染链消费的 SpatialModel。

几何推导与 packages/plan-editor 的 topology/floors 保持一致：
- 所有墙段（含 virtual 虚拟分区线）共同参与 polygonize 提取闭合面；
- 仅实体墙（structure != "virtual"）和立柱/楼板洞口（kind != "beam"）扣除净地面，
  且仅实体墙进入 SpatialModel.walls 生成 3D 控制图墙体；
- 每个净地面多边形按 PlanRoom.anchor 绑定房间，并用闭合外环构造 RoomCeiling。
"""

from __future__ import annotations

import math
from dataclasses import replace

from shapely.geometry import (
    GeometryCollection,
    LineString,
    MultiPolygon,
    Point,
    Polygon,
)
from shapely.ops import polygonize, unary_union

from app.domains.floorplans.room_surfaces import resolve_room_ceiling
from app.domains.plan_documents.schemas import (
    PlanDocument,
    PlanOpening,
    PlanPoint,
    PlanWall,
)
from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RoomGeometry,
    SpatialModel,
    StructuralElementGeometry,
    WallGeometry,
)
from app.domains.rendering.layout_model import layout_structure_hash

_MIN_POLYGON_AREA_MM2 = 1.0
_MIN_SEGMENT_LENGTH_MM = 1e-6


def document_has_geometry(document: PlanDocument) -> bool:
    """方案文档包含有效节点与墙体时，出图空间模型直接以文档结构为准。"""
    return bool(document.nodes and document.walls)


def document_structure_hash(document: PlanDocument) -> str:
    """基于方案文档的结构部分（节点/墙体/洞口/构件）计算 16 位稳定摘要。"""
    payload = {
        "nodes": {
            key: node.model_dump(mode="json")
            for key, node in sorted(document.nodes.items())
        },
        "walls": {
            key: wall.model_dump(mode="json")
            for key, wall in sorted(document.walls.items())
        },
        "openings": {
            key: opening.model_dump(mode="json")
            for key, opening in sorted(document.openings.items())
        },
        "structuralElements": {
            key: element.model_dump(mode="json")
            for key, element in sorted(document.structuralElements.items())
        },
    }
    return layout_structure_hash(payload)


def _wall_polygon(a: PlanPoint, b: PlanPoint, thickness: float) -> Polygon | None:
    dx, dy = b.x - a.x, b.y - a.y
    length = math.hypot(dx, dy)
    if length <= _MIN_SEGMENT_LENGTH_MM or thickness <= 0:
        return None
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    half = thickness / 2.0
    sx, sy = a.x - ux * half, a.y - uy * half
    ex, ey = b.x + ux * half, b.y + uy * half
    poly = Polygon([
        (sx - nx * half, sy - ny * half),
        (ex - nx * half, ey - ny * half),
        (ex + nx * half, ey + ny * half),
        (sx + nx * half, sy + ny * half),
    ]).buffer(0)
    return poly if isinstance(poly, Polygon) and poly.area > _MIN_POLYGON_AREA_MM2 else None


def _extract_polygons(geometry: object) -> list[Polygon]:
    if isinstance(geometry, Polygon):
        return [geometry] if geometry.is_valid and geometry.area > _MIN_POLYGON_AREA_MM2 else []
    if isinstance(geometry, (MultiPolygon, GeometryCollection)):
        out: list[Polygon] = []
        for sub in geometry.geoms:
            out.extend(_extract_polygons(sub))
        return out
    return []


def _opening_kind(kind: str) -> str:
    if kind == "window":
        return "window"
    if kind in {"swing_door", "sliding_door"}:
        return "door"
    return "opening"


def _build_opening(
    opening_id: str,
    opening: PlanOpening,
    wall: PlanWall,
    a: PlanPoint,
    b: PlanPoint,
) -> OpeningGeometry | None:
    dx, dy = b.x - a.x, b.y - a.y
    length = math.hypot(dx, dy)
    if length <= _MIN_SEGMENT_LENGTH_MM:
        return None
    ux, uy = dx / length, dy / length
    cx = a.x + ux * opening.offset
    cy = a.y + uy * opening.offset
    half = opening.width / 2.0
    p0 = Point2D(cx - ux * half, cy - uy * half)
    p1 = Point2D(cx + ux * half, cy + uy * half)
    return OpeningGeometry(
        id=opening_id,
        kind=_opening_kind(opening.kind),
        points=[p0, p1],
        host_ids=[opening.wallId],
        raw_type=opening.kind,
        subtype=opening.kind,
        sill_mm=float(wall.bottom + opening.sill),
        head_mm=float(wall.bottom + opening.head),
    )


def _raw_room_contour(points: list[Point2D]) -> dict:
    curves = [
        {
            "tp": "LS2",
            "p0": {"x": points[index].x, "y": points[index].y},
            "p1": {
                "x": points[(index + 1) % len(points)].x,
                "y": points[(index + 1) % len(points)].y,
            },
        }
        for index in range(len(points))
    ]
    return {"roomContour": {"curves": curves}}


def spatial_model_from_document(document: PlanDocument) -> SpatialModel:
    """将 PlanDocument 转换为渲染与机位模块消费的 SpatialModel。"""
    nodes = document.nodes
    structural_elements: list[StructuralElementGeometry] = []
    obstacles: list[Polygon] = []

    for element_id, element in sorted(document.structuralElements.items()):
        kind = "floorHole" if element.kind == "floor_hole" else element.kind
        pts = [Point2D(p.x, p.y) for p in element.polygon]
        structural_elements.append(
            StructuralElementGeometry(id=element_id, kind=kind, polygon=pts)
        )
        if element.kind != "beam" and len(element.polygon) >= 3:
            poly = Polygon([(p.x, p.y) for p in element.polygon]).buffer(0)
            obstacles.extend(_extract_polygons(poly))

    walls: list[WallGeometry] = []
    center_lines: list[LineString] = []
    for wall_id, wall in sorted(document.walls.items()):
        a = nodes.get(wall.a)
        b = nodes.get(wall.b)
        if a is None or b is None:
            continue
        if math.hypot(b.x - a.x, b.y - a.y) <= _MIN_SEGMENT_LENGTH_MM:
            continue
        center_lines.append(LineString([(a.x, a.y), (b.x, b.y)]))
        if wall.structure == "virtual":
            continue
        walls.append(
            WallGeometry(
                id=wall_id,
                curve_type="LS2",
                points=[Point2D(a.x, a.y), Point2D(b.x, b.y)],
                thickness=float(wall.thickness),
                bottom_mm=float(wall.bottom),
                top_mm=float(wall.top),
                vertical_source="source_snapshot",
            )
        )
        wall_poly = _wall_polygon(a, b, float(wall.thickness))
        if wall_poly is not None:
            obstacles.append(wall_poly)

    openings: list[OpeningGeometry] = []
    for opening_id, opening in sorted(document.openings.items()):
        wall = document.walls.get(opening.wallId)
        if wall is None or wall.structure == "virtual":
            continue
        a = nodes.get(wall.a)
        b = nodes.get(wall.b)
        if a is None or b is None:
            continue
        built = _build_opening(opening_id, opening, wall, a, b)
        if built is not None:
            openings.append(built)

    floor_polygons: list[Polygon] = []
    if center_lines:
        noded = unary_union(center_lines)
        raw_faces = [face for face in polygonize(noded) if face.area > _MIN_POLYGON_AREA_MM2]
        # 扣减嵌套内环（如回字形户型中的独立内岛），与 plan-editor 的 faces() 保持一致。
        face_points = [face.representative_point() for face in raw_faces]
        faces = []
        for idx, face in enumerate(raw_faces):
            inners = [
                other
                for j, other in enumerate(raw_faces)
                if j != idx
                and face.covers(face_points[j])
                and not other.covers(face_points[idx])
            ]
            faces.append(face.difference(unary_union(inners)) if inners else face)
        obstacles_union = unary_union(obstacles) if obstacles else None
        for face in faces:
            net = face.difference(obstacles_union) if obstacles_union is not None else face
            floor_polygons.extend(_extract_polygons(net))

    rooms: list[RoomGeometry] = []
    used_room_ids: set[str] = set()
    sorted_doc_rooms = sorted(document.rooms.items(), key=lambda item: item[0])
    for index, poly in enumerate(floor_polygons):
        matched = [
            (room_id, room)
            for room_id, room in sorted_doc_rooms
            if room_id not in used_room_ids and poly.covers(Point(room.anchor.x, room.anchor.y))
        ]
        if matched:
            room_id, doc_room = matched[0]
            used_room_ids.add(room_id)
            room_name = doc_room.name
            room_type = doc_room.type
        else:
            room_id = f"unassigned-{index}"
            room_name = "未识别房间"
            room_type = "unknown"

        exterior_coords = list(poly.exterior.coords)[:-1]
        if len(exterior_coords) < 3:
            continue
        pts = [Point2D(float(x), float(y)) for x, y in exterior_coords]
        base_room = RoomGeometry(
            id=room_id,
            name=room_name,
            room_type=room_type,
            area=round(poly.area / 1_000_000.0, 4),
            polygon=pts,
        )
        ceiling = resolve_room_ceiling(
            base_room,
            walls,
            structural_elements,
            _raw_room_contour(pts),
        )
        rooms.append(replace(base_room, ceiling=ceiling))

    return SpatialModel(
        rooms=rooms,
        walls=walls,
        openings=openings,
        structural_elements=structural_elements,
    )
