"""确定性二维几何：地面三角化、直墙洞口切分（COMPILER-001）。"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.domains.scene_compiler.schemas import CompileIssue, CompileIssueCode, CompileIssueSeverity
from app.domains.scenes.schemas import (
    PlanPointMm,
    SceneOpening,
    SceneRoom,
    SceneStructuralElement,
    SceneWall,
)

# 酷家乐 location.tp：LS2=直线段；ARC2 等曲线进入 unsupported。
_STRAIGHT_WALL_TYPES = frozenset({"", "line", "straight", "polyline", "ls2"})
DEFAULT_WALL_THICKNESS_MM = 240.0


class GeometryError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


@dataclass(frozen=True)
class Vec2:
    x: float
    y: float


@dataclass(frozen=True)
class WallSegment:
    wall_id: str
    segment_index: int
    start: Vec2
    end: Vec2
    thickness_mm: float
    height_mm: float
    bottom_mm: float = 0.0


@dataclass(frozen=True)
class WallSolid:
    """直墙在开口切分后的实体盒（局部沿墙轴）。"""

    wall_id: str
    segment_index: int
    solid_index: int
    # 中心世界坐标（平面 mm）与尺寸
    center_x_mm: float
    center_z_mm: float
    length_mm: float
    thickness_mm: float
    height_mm: float
    bottom_mm: float
    yaw_deg: float


@dataclass(frozen=True)
class OpeningProxy:
    opening_id: str
    kind: str
    host_wall_id: str
    center_x_mm: float
    center_z_mm: float
    width_mm: float
    height_mm: float
    bottom_mm: float
    thickness_mm: float
    yaw_deg: float


@dataclass(frozen=True)
class FloorMesh:
    room_id: str
    vertices_mm: list[tuple[float, float, float]]  # x,y,z
    indices: list[int]


@dataclass(frozen=True)
class StructuralProxy:
    element_id: str
    kind: str
    center_x_mm: float
    center_z_mm: float
    width_mm: float
    depth_mm: float
    height_mm: float
    bottom_mm: float
    yaw_deg: float = 0.0


def _cross(o: Vec2, a: Vec2, b: Vec2) -> float:
    return (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x)


def _point_in_tri(p: Vec2, a: Vec2, b: Vec2, c: Vec2) -> bool:
    c1 = _cross(a, b, p)
    c2 = _cross(b, c, p)
    c3 = _cross(c, a, p)
    has_neg = (c1 < 0) or (c2 < 0) or (c3 < 0)
    has_pos = (c1 > 0) or (c2 > 0) or (c3 > 0)
    return not (has_neg and has_pos)


def earclip_triangulate(polygon: list[PlanPointMm]) -> list[tuple[int, int, int]]:
    """简单耳切；要求简单多边形、至少 3 点、非自交。"""
    if len(polygon) < 3:
        raise GeometryError("room_polygon_invalid", "polygon needs >= 3 points")
    pts = [Vec2(p.x, p.y) for p in polygon]
    # 去掉闭合重复点
    if math.hypot(pts[0].x - pts[-1].x, pts[0].y - pts[-1].y) < 1e-6:
        pts = pts[:-1]
    if len(pts) < 3:
        raise GeometryError("room_polygon_invalid", "degenerate polygon")

    area = 0.0
    for i in range(len(pts)):
        j = (i + 1) % len(pts)
        area += pts[i].x * pts[j].y - pts[j].x * pts[i].y
    if abs(area) < 1e-3:
        raise GeometryError("room_polygon_invalid", "zero area polygon")
    ccw = area > 0

    indices = list(range(len(pts)))
    triangles: list[tuple[int, int, int]] = []
    guard = 0
    while len(indices) > 3 and guard < 10_000:
        guard += 1
        ear_found = False
        n = len(indices)
        for i in range(n):
            i0 = indices[(i - 1) % n]
            i1 = indices[i]
            i2 = indices[(i + 1) % n]
            a, b, c = pts[i0], pts[i1], pts[i2]
            cross = _cross(a, b, c)
            if ccw and cross <= 0:
                continue
            if not ccw and cross >= 0:
                continue
            # ear tip not containing other points
            contains = False
            for idx in indices:
                if idx in (i0, i1, i2):
                    continue
                if _point_in_tri(pts[idx], a, b, c):
                    contains = True
                    break
            if contains:
                continue
            triangles.append((i0, i1, i2))
            del indices[i]
            ear_found = True
            break
        if not ear_found:
            raise GeometryError("room_polygon_invalid", "cannot triangulate polygon")
    if len(indices) == 3:
        triangles.append((indices[0], indices[1], indices[2]))
    return triangles


def _floor_triangle_normal_y(
    vertices: list[tuple[float, float, float]], a: int, b: int, c: int
) -> float:
    """标准叉积 u×v 的 Y 分量；u=b-a, v=c-a。"""
    ax, _ay, az = vertices[a]
    bx, _by, bz = vertices[b]
    cx, _cy, cz = vertices[c]
    return (bz - az) * (cx - ax) - (bx - ax) * (cz - az)


def build_floor_mesh(room: SceneRoom) -> FloorMesh:
    tris = earclip_triangulate(room.polygon)
    vertices = [(p.x, 0.0, p.y) for p in room.polygon]
    first, last = room.polygon[0], room.polygon[-1]
    if math.hypot(first.x - last.x, first.y - last.y) < 1e-6:
        vertices = vertices[:-1]
    indices: list[int] = []
    for a, b, c in tris:
        # 统一地板正面朝 +Y（材质默认单面）
        if _floor_triangle_normal_y(vertices, a, b, c) < 0:
            indices.extend([a, c, b])
        else:
            indices.extend([a, b, c])
    return FloorMesh(room_id=room.id, vertices_mm=vertices, indices=indices)


def build_ceiling_mesh(room: SceneRoom, *, ceiling_height_mm: float) -> FloorMesh:
    """Build ceiling mesh at specified height.

    Similar to floor mesh but positioned at ceiling height and facing downward (-Y).
    UV coordinates will be computed based on physical dimensions for proper texture tiling.
    """
    tris = earclip_triangulate(room.polygon)
    vertices = [(p.x, ceiling_height_mm, p.y) for p in room.polygon]
    first, last = room.polygon[0], room.polygon[-1]
    if math.hypot(first.x - last.x, first.y - last.y) < 1e-6:
        vertices = vertices[:-1]
    indices: list[int] = []
    for a, b, c in tris:
        # Ceiling faces downward (-Y), so reverse winding compared to floor
        if _floor_triangle_normal_y(vertices, a, b, c) < 0:
            indices.extend([a, b, c])
        else:
            indices.extend([a, c, b])
    return FloorMesh(room_id=room.id, vertices_mm=vertices, indices=indices)


def _wall_segments(wall: SceneWall, *, height_mm: float) -> list[WallSegment] | None:
    curve = (wall.curve_type or "").strip().lower()
    if curve not in _STRAIGHT_WALL_TYPES:
        return None
    if len(wall.points) < 2:
        return None
    thickness = (
        float(wall.thickness_mm.value)
        if wall.thickness_mm
        else DEFAULT_WALL_THICKNESS_MM
    )
    segments: list[WallSegment] = []
    for index in range(len(wall.points) - 1):
        a = wall.points[index]
        b = wall.points[index + 1]
        if math.hypot(b.x - a.x, b.y - a.y) < 1e-3:
            continue
        segments.append(
            WallSegment(
                wall_id=wall.id,
                segment_index=index,
                start=Vec2(a.x, a.y),
                end=Vec2(b.x, b.y),
                thickness_mm=thickness,
                height_mm=float(wall.top_mm.value) if wall.top_mm else height_mm,
                bottom_mm=float(wall.bottom_mm.value) if wall.bottom_mm else 0.0,
            )
        )
    return segments


def _project_opening_on_segment(
    opening: SceneOpening,
    segment: WallSegment,
) -> tuple[float, float] | None:
    """返回沿墙局部 t0,t1（mm，从 start 起）。"""
    if len(opening.points) < 2:
        return None
    sx, sy = segment.start.x, segment.start.y
    ex, ey = segment.end.x, segment.end.y
    dx, dy = ex - sx, ey - sy
    length = math.hypot(dx, dy)
    if length < 1e-3:
        return None
    ux, uy = dx / length, dy / length

    def proj(p: PlanPointMm) -> float:
        return (p.x - sx) * ux + (p.y - sy) * uy

    ts = [proj(p) for p in opening.points]
    t0, t1 = min(ts), max(ts)
    # 开口中心需靠近墙线
    mid = opening.points[len(opening.points) // 2]
    lateral = abs(-(mid.x - sx) * uy + (mid.y - sy) * ux)
    if lateral > max(segment.thickness_mm, 200.0):
        return None
    t0 = max(0.0, min(length, t0))
    t1 = max(0.0, min(length, t1))
    if t1 - t0 < 1.0:
        return None
    return t0, t1


def _merge_intervals(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if not intervals:
        return []
    ordered = sorted(intervals)
    merged = [ordered[0]]
    for start, end in ordered[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end + 1e-3:
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))
    return merged


def _complement_intervals(
    occupied: list[tuple[float, float]], *, lo: float, hi: float
) -> list[tuple[float, float]]:
    free: list[tuple[float, float]] = []
    cursor = lo
    for start, end in _merge_intervals(occupied):
        clipped_start = max(start, lo)
        clipped_end = min(end, hi)
        if clipped_end <= clipped_start:
            continue
        if clipped_start > cursor + 1e-3:
            free.append((cursor, clipped_start))
        cursor = max(cursor, clipped_end)
    if hi > cursor + 1e-3:
        free.append((cursor, hi))
    return free


def build_wall_solids_and_openings(
    *,
    walls: list[SceneWall],
    openings: list[SceneOpening],
    wall_height_mm: float,
) -> tuple[list[WallSolid], list[OpeningProxy], list[CompileIssue]]:
    issues: list[CompileIssue] = []
    segments_by_wall: dict[str, list[WallSegment]] = {}
    all_segments: list[WallSegment] = []
    for wall in sorted(walls, key=lambda w: w.id):
        segs = _wall_segments(wall, height_mm=wall_height_mm)
        if segs is None:
            issues.append(
                CompileIssue(
                    code=CompileIssueCode.UNSUPPORTED_CURVED_WALL.value,
                    severity=CompileIssueSeverity.WARNING,
                    message=f"wall {wall.id} curve_type={wall.curve_type!r} unsupported",
                    subject_id=wall.id,
                )
            )
            continue
        segments_by_wall[wall.id] = segs
        all_segments.extend(segs)

    solids: list[WallSolid] = []
    proxies: list[OpeningProxy] = []

    # 每段墙收集开口区间 (t0,t1,sill,head,opening)
    OpeningInterval = tuple[float, float, float, float, SceneOpening]
    openings_on_seg: dict[tuple[str, int], list[OpeningInterval]] = {}
    for opening in sorted(openings, key=lambda o: o.id):
        host_candidates: list[tuple[WallSegment, float, float]] = []
        preferred_ids = set(opening.host_ids or [])
        for seg in all_segments:
            if preferred_ids and seg.wall_id not in preferred_ids:
                continue
            proj = _project_opening_on_segment(opening, seg)
            if proj is None:
                continue
            host_candidates.append((seg, proj[0], proj[1]))
        if not host_candidates and not preferred_ids:
            # 无 host_ids 时在全部直墙中找唯一最近
            for seg in all_segments:
                proj = _project_opening_on_segment(opening, seg)
                if proj is None:
                    continue
                host_candidates.append((seg, proj[0], proj[1]))
        if len(host_candidates) != 1:
            issues.append(
                CompileIssue(
                    code=(
                        CompileIssueCode.OPENING_HOST_AMBIGUOUS.value
                        if len(host_candidates) > 1
                        else CompileIssueCode.OPENING_OUT_OF_BOUNDS.value
                    ),
                    severity=CompileIssueSeverity.WARNING,
                    message=f"opening {opening.id} host resolution failed ({len(host_candidates)})",
                    subject_id=opening.id,
                )
            )
            continue
        seg, t0, t1 = host_candidates[0]
        sill = float(opening.vertical_range.sill_mm.value)
        head = float(opening.vertical_range.head_mm.value)
        if head <= sill:
            issues.append(
                CompileIssue(
                    code=CompileIssueCode.OPENING_OUT_OF_BOUNDS.value,
                    severity=CompileIssueSeverity.WARNING,
                    message=f"opening {opening.id} invalid vertical range",
                    subject_id=opening.id,
                )
            )
            continue
        key = (seg.wall_id, seg.segment_index)
        openings_on_seg.setdefault(key, []).append((t0, t1, sill, head, opening))

    for wall_id in sorted(segments_by_wall.keys()):
        for seg in segments_by_wall[wall_id]:
            length = math.hypot(seg.end.x - seg.start.x, seg.end.y - seg.start.y)
            yaw = math.degrees(math.atan2(seg.end.y - seg.start.y, seg.end.x - seg.start.x))
            ux = (seg.end.x - seg.start.x) / length
            uy = (seg.end.y - seg.start.y) / length
            key = (seg.wall_id, seg.segment_index)
            intervals = sorted(openings_on_seg.get(key, []), key=lambda row: row[0])
            # 重叠检测（水平投影）
            for i in range(1, len(intervals)):
                if intervals[i][0] < intervals[i - 1][1] - 1e-3:
                    issues.append(
                        CompileIssue(
                            code=CompileIssueCode.OPENING_OVERLAP.value,
                            severity=CompileIssueSeverity.WARNING,
                            message=f"overlapping openings on wall {seg.wall_id}",
                            subject_id=seg.wall_id,
                        )
                    )

            # 水平 × 竖向二维切分：保留窗下墙、窗上墙、门上过梁
            cuts = [0.0]
            for t0, t1, _sill, _head, _op in intervals:
                cuts.extend([t0, t1])
            cuts.append(length)
            cuts = sorted(cuts)
            solid_index = 0
            for i in range(len(cuts) - 1):
                a, b = cuts[i], cuts[i + 1]
                if b - a < 1.0:
                    continue
                mid_t = (a + b) / 2
                covering = [
                    (sill, head)
                    for t0, t1, sill, head, _op in intervals
                    if t0 - 1e-3 <= mid_t <= t1 + 1e-3
                ]
                free_bands = (
                    _complement_intervals(covering, lo=seg.bottom_mm, hi=seg.height_mm)
                    if covering
                    else [(seg.bottom_mm, seg.height_mm)]
                )
                for bottom, top in free_bands:
                    band_h = top - bottom
                    if band_h < 1.0:
                        continue
                    cx = seg.start.x + ux * ((a + b) / 2)
                    cz = seg.start.y + uy * ((a + b) / 2)
                    solids.append(
                        WallSolid(
                            wall_id=seg.wall_id,
                            segment_index=seg.segment_index,
                            solid_index=solid_index,
                            center_x_mm=cx,
                            center_z_mm=cz,
                            length_mm=b - a,
                            thickness_mm=seg.thickness_mm,
                            height_mm=band_h,
                            bottom_mm=bottom,
                            yaw_deg=yaw,
                        )
                    )
                    solid_index += 1

            for t0, t1, sill, head, opening in intervals:
                cx = seg.start.x + ux * ((t0 + t1) / 2)
                cz = seg.start.y + uy * ((t0 + t1) / 2)
                proxies.append(
                    OpeningProxy(
                        opening_id=opening.id,
                        kind=opening.kind,
                        host_wall_id=seg.wall_id,
                        center_x_mm=cx,
                        center_z_mm=cz,
                        width_mm=t1 - t0,
                        height_mm=head - sill,
                        bottom_mm=sill,
                        thickness_mm=max(40.0, seg.thickness_mm * 0.3),
                        yaw_deg=yaw,
                    )
                )

    solids.sort(key=lambda s: (s.wall_id, s.segment_index, s.solid_index))
    proxies.sort(key=lambda p: p.opening_id)
    return solids, proxies, issues


def build_structural_proxies(
    elements: list[SceneStructuralElement],
    *,
    wall_height_mm: float,
) -> list[StructuralProxy]:
    """柱/梁等冻结结构件 → 确定性 AABB 代理盒。"""
    proxies: list[StructuralProxy] = []
    for element in sorted(elements, key=lambda item: item.id):
        if len(element.polygon) < 3:
            continue
        xs = [p.x for p in element.polygon]
        ys = [p.y for p in element.polygon]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        width = max(max_x - min_x, 50.0)
        depth = max(max_y - min_y, 50.0)
        kind = (element.kind or "").strip().lower()
        if kind in {"floorhole", "floor_hole"}:
            # 楼板洞不生成实体代理，避免伪装成墙体
            continue
        if kind == "beam":
            height = min(400.0, wall_height_mm * 0.15)
            bottom = max(0.0, wall_height_mm - height)
        else:
            height = wall_height_mm
            bottom = 0.0
        proxies.append(
            StructuralProxy(
                element_id=element.id,
                kind=element.kind,
                center_x_mm=(min_x + max_x) * 0.5,
                center_z_mm=(min_y + max_y) * 0.5,
                width_mm=width,
                depth_mm=depth,
                height_mm=height,
                bottom_mm=bottom,
                yaw_deg=0.0,
            )
        )
    return proxies
