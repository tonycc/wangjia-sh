"""room-ceiling-v1：房间顶面事实只从本房结构边界推导，不借用相邻层高。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from shapely.geometry import Polygon

ROOM_CEILING_RULE_VERSION = "room-ceiling-v1"
DEFAULT_WALL_TOP_MM = 2800.0


class RoomCeiling(BaseModel):
    model_config = ConfigDict(extra="forbid")

    room_id: str
    closed: bool
    height_mm: float = Field(gt=0, allow_inf_nan=False)
    source: Literal["source_snapshot", "system_default"]
    reason: Literal[
        "boundary_walls", "missing_height", "explicit_open", "floor_hole",
        "ambiguous_height", "invalid_boundary",
    ]
    rule_version: Literal["room-ceiling-v1"] = ROOM_CEILING_RULE_VERSION


def wall_vertical_range(raw: dict[str, Any]) -> tuple[float, float, str]:
    """interval 使用绝对毫米标高；未知、不有限或反向区间统一使用旧默认。"""
    interval = raw.get("interval")
    if isinstance(interval, dict):
        low, high = interval.get("s"), interval.get("e")
        if (
            isinstance(low, (int, float)) and not isinstance(low, bool)
            and isinstance(high, (int, float)) and not isinstance(high, bool)
            and math.isfinite(low) and math.isfinite(high) and 0 <= low < high
        ):
            return float(low), float(high), "source_snapshot"
    return 0.0, DEFAULT_WALL_TOP_MM, "system_default"


def boundary_walls(a: Any, b: Any, walls: list[Any]) -> list[Any]:
    """只匹配平行且在墙半厚度附近、有有效重叠的本房直墙。"""
    length = math.hypot(b.x - a.x, b.y - a.y)
    if length <= 1e-6:
        return []
    ux, uy = (b.x - a.x) / length, (b.y - a.y) / length
    result = []
    for wall in walls:
        if wall.curve_type.lower() not in {"ls2", "line", "linesegment"}:
            continue
        if len(wall.points) != 2:
            continue
        start, end = wall.points
        size = math.hypot(end.x - start.x, end.y - start.y)
        if size <= 1e-6 or abs(ux * (end.y - start.y) - uy * (end.x - start.x)) / size > 0.01:
            continue
        tolerance = max(0.0, wall.thickness or 0.0) / 2 + 25.0
        if max(abs(ux * (p.y - a.y) - uy * (p.x - a.x)) for p in (start, end)) > tolerance:
            continue
        projections = [(p.x - a.x) * ux + (p.y - a.y) * uy for p in (start, end)]
        overlap = min(length, max(projections)) - max(0.0, min(projections))
        if overlap >= min(100.0, length * 0.1):
            result.append(wall)
    return result


@dataclass(frozen=True)
class BoundaryWallSpan:
    start: tuple[float, float]
    end: tuple[float, float]
    bottom_mm: float
    top_mm: float


def boundary_wall_spans(
    a: Any, b: Any, walls: list[Any], *, default_top_mm: float,
) -> list[BoundaryWallSpan]:
    """按实际墙段的投影切分轮廓边，避免一段高墙抬升同边其他墙段。

    未匹配的区间保留既有房间标高回退；重叠墙只在其共同覆盖区间合并标高。
    相邻等高区间重新合并，避免给连续平墙增加没有结构意义的线框接缝。
    """
    length = math.hypot(b.x - a.x, b.y - a.y)
    if length <= 1e-6:
        return []
    ux, uy = (b.x - a.x) / length, (b.y - a.y) / length
    intervals = []
    cuts = {0.0, length}
    for wall in boundary_walls(a, b, walls):
        projections = [(p.x - a.x) * ux + (p.y - a.y) * uy for p in wall.points]
        start, end = max(0.0, min(projections)), min(length, max(projections))
        intervals.append((start, end, wall))
        cuts.update((start, end))
    if not intervals:
        return [BoundaryWallSpan((a.x, a.y), (b.x, b.y), 0.0, default_top_mm)]
    positions = sorted(cuts)
    spans: list[BoundaryWallSpan] = []
    for start, end in zip(positions, positions[1:], strict=False):
        if end - start <= 1e-6:
            continue
        middle = (start + end) / 2
        covering = [wall for low, high, wall in intervals if low <= middle <= high]
        bottom = min((wall.bottom_mm or 0.0 for wall in covering), default=0.0)
        top = max(
            (wall.top_mm for wall in covering if wall.top_mm is not None),
            default=default_top_mm,
        )
        span = BoundaryWallSpan(
            start=(a.x + ux * start, a.y + uy * start),
            end=(a.x + ux * end, a.y + uy * end),
            bottom_mm=bottom, top_mm=top,
        )
        if spans and spans[-1].bottom_mm == bottom and spans[-1].top_mm == top:
            span = BoundaryWallSpan(spans.pop().start, span.end, bottom, top)
        spans.append(span)
    return spans


def _closed_raw_boundary(raw: dict[str, Any]) -> bool:
    loop = raw.get("roomContour") or raw.get("geomLoop2d")
    if not isinstance(loop, dict):
        return False
    curves = loop.get("curves")
    if not isinstance(curves, list) or len(curves) < 3:
        return False
    for index, curve in enumerate(curves):
        if not isinstance(curve, dict) or str(curve.get("tp") or "LS2").lower() != "ls2":
            return False
        next_curve = curves[(index + 1) % len(curves)]
        if not isinstance(next_curve, dict):
            return False
        end, next_start = curve.get("p1"), next_curve.get("p0")
        if not isinstance(end, dict) or not isinstance(next_start, dict):
            return False
        try:
            gap = math.hypot(
                float(end["x"]) - float(next_start["x"]),
                float(end["y"]) - float(next_start["y"]),
            )
        except (KeyError, TypeError, ValueError):
            return False
        if not math.isfinite(gap) or gap > 1.0:
            return False
    return True


def resolve_room_ceiling(
    room: Any, walls: list[Any], elements: list[Any], raw: dict[str, Any],
) -> RoomCeiling:
    polygon = Polygon([(p.x, p.y) for p in room.polygon]) if len(room.polygon) >= 3 else None
    candidates = {
        wall.id: wall
        for index, a in enumerate(room.polygon)
        for wall in boundary_walls(a, room.polygon[(index + 1) % len(room.polygon)], walls)
    }
    tops = [wall.top_mm or DEFAULT_WALL_TOP_MM for wall in candidates.values()]
    source = "source_snapshot" if candidates and all(
        wall.vertical_source == "source_snapshot" for wall in candidates.values()
    ) else "system_default"
    height = min(tops, default=DEFAULT_WALL_TOP_MM)
    reason = "boundary_walls" if source == "source_snapshot" else "missing_height"
    if (
        not _closed_raw_boundary(raw) or polygon is None
        or not polygon.is_valid or polygon.area <= 1
    ):
        reason = "invalid_boundary"
    elif (
        (isinstance(raw.get("ceiling"), dict) and (
            raw["ceiling"].get("enabled") is False or raw["ceiling"].get("open_to_above") is True
        ))
        or raw.get("openToAbove") is True or raw.get("isDoubleHeight") is True
    ):
        reason = "explicit_open"
    elif any(
        isinstance(raw.get(key), dict)
        and any(raw[key].get(hole_key) for hole_key in ("holes", "innerLoops"))
        for key in ("roomContour", "geomLoop2d")
    ):
        reason = "floor_hole"
    else:
        for element in elements:
            if element.kind.casefold() != "floorhole" or len(element.polygon) < 3:
                continue
            hole = Polygon([(p.x, p.y) for p in element.polygon])
            if hole.is_valid and polygon.intersection(hole).area > 1:
                reason = "floor_hole"
                break
        else:
            if tops and max(tops) - min(tops) > 10.0:
                reason = "ambiguous_height"
    return RoomCeiling(
        room_id=room.id, closed=reason in {"boundary_walls", "missing_height"},
        height_mm=height, source=source, reason=reason,
    )
