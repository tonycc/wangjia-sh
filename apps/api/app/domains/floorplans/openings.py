"""酷家乐门窗/开口的规范化辅助函数。

本模块位于 floorplans 领域层，供真实/Mock adapter 与渲染 SpatialModel 共用。
目标是让供应商原始类型只在一个入口解释，并在压缩为 door/window/opening 前保留
raw_type、subtype、宿主墙、平面跨度和真实竖向范围。
"""

from __future__ import annotations

import math
import re
from typing import Any

OPENING_KINDS = frozenset({"door", "window", "opening"})
KUJIALE_OPENING_PARSER_VERSION = "kujiale-opening-parser-v2"

_OPENING_ALIASES = frozenset(
    {
        "opening",
        "pass",
        "passage",
        "wallopening",
        "dooropening",
        "doorhole",
    }
)


def _token(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", str(value).strip().casefold())


def opening_raw_type(item: dict[str, Any]) -> str | None:
    for key in ("raw_type", "tp", "type", "elementType"):
        value = item.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def normalize_opening_kind(item: dict[str, Any]) -> str | None:
    """将真实供应商变体归一为 door/window/opening；非开口返回 None。"""

    existing = _token(item.get("opening_kind") or item.get("normalizedKind"))
    if existing in OPENING_KINDS:
        return existing

    raw_tokens = [
        _token(item.get(key))
        for key in ("tp", "type", "elementType", "raw_type")
        if item.get(key) is not None
    ]
    if item.get("windowType") is not None or any(
        "window" in value or "窗" in value for value in raw_tokens
    ):
        return "window"
    if item.get("doorType") is not None or any(
        "door" in value or "门" in value for value in raw_tokens
    ):
        return "door"
    if any(
        value in _OPENING_ALIASES
        or "opening" in value
        or value.startswith("passage")
        or "开口" in value
        for value in raw_tokens
    ):
        return "opening"
    return None


def opening_subtype(item: dict[str, Any], kind: str) -> str:
    existing = item.get("opening_subtype")
    if existing is not None and str(existing).strip():
        return str(existing).strip()

    raw = opening_raw_type(item)
    if raw and _token(raw) != kind:
        return raw
    typed = item.get("windowType") if kind == "window" else item.get("doorType")
    if typed is not None:
        return f"{kind}:{typed}"
    return kind


def opening_host_ids(item: dict[str, Any]) -> list[str]:
    values: list[str] = []

    def add(value: Any) -> None:
        if value is None:
            return
        if isinstance(value, list | tuple | set):
            for child in value:
                add(child)
            return
        if isinstance(value, dict):
            for key in ("id", "hostId", "wallId"):
                if value.get(key) is not None:
                    add(value[key])
                    return
            return
        text = str(value).strip()
        if text:
            values.append(text)

    for key in ("host_ids", "hostIds", "hostId", "wallId"):
        add(item.get(key))
    for segment_info in item.get("segmentInfos") or []:
        if isinstance(segment_info, dict):
            add(segment_info.get("hosts"))
            add(segment_info.get("hostId"))
            add(segment_info.get("wallId"))
    return list(dict.fromkeys(values))


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        result = float(value)
        return result if math.isfinite(result) else None
    return None


def _iter_curves(item: dict[str, Any]) -> list[dict[str, Any]]:
    curves: list[dict[str, Any]] = []
    for segment_info in item.get("segmentInfos") or []:
        if not isinstance(segment_info, dict):
            continue
        curve3d = segment_info.get("curve3d")
        candidates: list[Any] = []
        if isinstance(curve3d, dict):
            candidates.extend(curve3d.get("curves") or [])
            if "p0" in curve3d and "p1" in curve3d:
                candidates.append(curve3d)
        curve = segment_info.get("curve")
        if isinstance(curve, dict):
            candidates.append(curve)
        for candidate in candidates:
            if isinstance(candidate, dict):
                curves.append(candidate)
    return curves


def _curve_endpoints(item: dict[str, Any]) -> list[tuple[float, float, float | None]]:
    endpoints: list[tuple[float, float, float | None]] = []
    for curve in _iter_curves(item):
        for key in ("p0", "p1"):
            point = curve.get(key)
            if not isinstance(point, dict):
                continue
            x = _number(point.get("x"))
            y = _number(point.get("y"))
            if x is None or y is None:
                continue
            endpoints.append((x, y, _number(point.get("z"))))
    return endpoints


def opening_plan_span(item: dict[str, Any]) -> list[dict[str, float]]:
    """返回开口自身最长平面边，不使用宿主整墙作为回退。"""

    explicit = item.get("plan_span")
    if isinstance(explicit, list) and len(explicit) >= 2:
        points: list[dict[str, float]] = []
        for point in explicit:
            if not isinstance(point, dict):
                continue
            x = _number(point.get("x"))
            y = _number(point.get("y"))
            if x is not None and y is not None:
                points.append({"x": x, "y": y})
        if len(points) >= 2:
            return points[:2]

    longest_length = 0.0
    longest: list[dict[str, float]] = []
    for curve in _iter_curves(item):
        p0 = curve.get("p0")
        p1 = curve.get("p1")
        if not isinstance(p0, dict) or not isinstance(p1, dict):
            continue
        x0, y0 = _number(p0.get("x")), _number(p0.get("y"))
        x1, y1 = _number(p1.get("x")), _number(p1.get("y"))
        if None in (x0, y0, x1, y1):
            continue
        assert x0 is not None and y0 is not None and x1 is not None and y1 is not None
        length = math.hypot(x1 - x0, y1 - y0)
        if length > longest_length:
            longest_length = length
            longest = [{"x": x0, "y": y0}, {"x": x1, "y": y1}]
    return longest


def opening_vertical_range_mm(item: dict[str, Any]) -> tuple[float, float] | None:
    """优先显式标高，否则从完整 curve3d.z 包围范围解析。"""

    sill = next(
        (
            value
            for key in (
                "sill_mm",
                "sillHeight",
                "sill",
                "bottomHeight",
                "bottom",
                "bottomZ",
            )
            if (value := _number(item.get(key))) is not None
        ),
        None,
    )
    head = next(
        (
            value
            for key in (
                "head_mm",
                "headHeight",
                "head",
                "topHeight",
                "top",
                "topZ",
            )
            if (value := _number(item.get(key))) is not None
        ),
        None,
    )
    opening_height = next(
        (
            value
            for key in ("height_mm", "openingHeight", "height")
            if (value := _number(item.get(key))) is not None
        ),
        None,
    )
    wall_height = next(
        (
            value
            for key in ("wallHeight", "hostWallHeight")
            if (value := _number(item.get(key))) is not None
        ),
        None,
    )
    if sill is not None and head is None and opening_height is not None:
        head = sill + opening_height
    elif head is not None and sill is None and opening_height is not None:
        sill = head - opening_height
    if head is not None and wall_height is not None:
        head = min(head, wall_height)
    if sill is not None and head is not None and 0 <= sill < head:
        return sill, head

    z_values = [point[2] for point in _curve_endpoints(item) if point[2] is not None]
    if not z_values:
        return None
    low, high = min(z_values), max(z_values)
    if wall_height is not None:
        high = min(high, wall_height)
    if low < 0 or high - low <= 1e-6:
        return None
    return low, high


def normalize_opening_payload(item: dict[str, Any]) -> dict[str, Any] | None:
    kind = normalize_opening_kind(item)
    if kind is None:
        return None

    payload = dict(item)
    raw_type = opening_raw_type(item)
    payload["tp"] = kind
    payload["opening_kind"] = kind
    payload["opening_subtype"] = opening_subtype(item, kind)
    if raw_type:
        payload["raw_type"] = raw_type
    host_ids = opening_host_ids(item)
    if host_ids:
        payload["host_ids"] = host_ids
    span = opening_plan_span(item)
    if span:
        payload["plan_span"] = span
    vertical = opening_vertical_range_mm(item)
    if vertical is not None:
        payload["sill_mm"], payload["head_mm"] = vertical
    return payload


def canonical_openings(openings: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """把早期原样入库的门窗补成统一格式；已是统一格式的内容不变，无法识别的原样保留。"""
    return [
        (normalize_opening_payload(item) or item) if isinstance(item, dict) else item
        for item in openings or []
    ]


__all__ = [
    "OPENING_KINDS",
    "KUJIALE_OPENING_PARSER_VERSION",
    "canonical_openings",
    "normalize_opening_kind",
    "normalize_opening_payload",
    "opening_host_ids",
    "opening_plan_span",
    "opening_raw_type",
    "opening_subtype",
    "opening_vertical_range_mm",
]
