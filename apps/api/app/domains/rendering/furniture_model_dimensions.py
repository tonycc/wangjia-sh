"""设计资产模型尺寸的默认朝向校正与快照恢复。"""

from __future__ import annotations

import math
from typing import Any

from app.domains.rendering.furniture_layout import FurnitureModelDimensions


def oriented_model_dimensions(
    *,
    width_mm: object,
    depth_mm: object,
    height_mm: object,
    default_orientation_deg: object = 0.0,
) -> FurnitureModelDimensions | None:
    """返回应用资产默认 Y 轴朝向后的世界轴包围盒尺寸。"""

    try:
        width = float(width_mm)
        depth = float(depth_mm)
        height = float(height_mm)
        orientation = float(default_orientation_deg or 0.0)
    except (TypeError, ValueError):
        return None
    if not all(
        math.isfinite(value) and value > 0
        for value in (width, depth, height)
    ) or not math.isfinite(orientation):
        return None

    radians = math.radians(orientation)
    cosine = abs(math.cos(radians))
    sine = abs(math.sin(radians))
    return (
        width * cosine + depth * sine,
        width * sine + depth * cosine,
        height,
    )


def snapshot_model_dimensions_by_slot(
    records: list[dict[str, Any]],
    *,
    room_id: str,
) -> dict[str, FurnitureModelDimensions]:
    """恢复全部求解输入，含最终未选中的 slot；冻结时不重新解析资产。"""

    dimensions: dict[str, FurnitureModelDimensions] = {}
    for record in records:
        if record.get("room_id") != room_id or record.get("status") != "resolved":
            continue
        slot_id = str(record.get("slot_id") or "")
        resolved = oriented_model_dimensions(
            width_mm=record.get("asset_width_mm"),
            depth_mm=record.get("asset_depth_mm"),
            height_mm=record.get("asset_height_mm"),
            default_orientation_deg=record.get("default_orientation_deg"),
        )
        if slot_id and resolved is not None:
            dimensions[slot_id] = resolved
    return dimensions
