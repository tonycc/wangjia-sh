"""统一房间轮廓的起点。

酷家乐每次返回同一房间时，``curves`` 可能从不同的边开始。这里只做循环排列，
不改坐标、边的先后关系和绕行方向，使同一结构始终得到相同的内容。
"""

import json
from typing import Any

_LOOP_KEYS = ("roomContour", "geomLoop2d")


def canonical_room_contours(rooms: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """返回起点统一后的房间列表，不修改传入的数据。"""
    return [_canonical_room(room) for room in rooms or []]


def _canonical_room(room: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(room, dict):
        return room
    result = dict(room)
    for key in _LOOP_KEYS:
        loop = room.get(key)
        if isinstance(loop, dict) and isinstance(loop.get("curves"), list):
            result[key] = {**loop, "curves": _canonical_rotation(loop["curves"])}
    return result


def _canonical_rotation(curves: list[Any]) -> list[Any]:
    if len(curves) < 2:
        return curves
    keys = [json.dumps(curve, sort_keys=True, ensure_ascii=False) for curve in curves]
    start = min(range(len(curves)), key=lambda index: keys[index:] + keys[:index])
    return curves[start:] + curves[:start]
