"""结构语义有效性校验(OPT1-14 / 方案 S9)。

OPT1-2 只校验原始 JSON 的 rooms 非空,但 SpatialModelBuilder 会跳过解析不出多边形的
房间,构建后 SpatialModel 仍可语义为空、管线静默退化为与户型无关的纯文生图。此模块在
构建后做语义有效性校验——独立小模块(而非塞进 856 行的 control_maps),供 service 的
创建闸与 pipeline 的场景级失败共同消费,builder 保持宽容解析不动。
"""

import math
from dataclasses import dataclass
from typing import Any

from app.domains.floorplans.spatial_model import RoomGeometry, SpatialModel

# 结构化问题码(OPT3-2 落 failure_code 列时平迁)
STRUCTURE_EMPTY = "structure_empty"  # 构建后无任何有效房间
STRUCTURE_ROOM_MISSING = "structure_room_missing"  # 目标房间不存在
STRUCTURE_ROOM_INVALID = "structure_room_invalid"  # 目标房间几何无效

# 阈值(模块常量,不进 settings——无运营调参需求,进配置反而引入错配面)
MIN_ROOM_AREA_MM2 = 5.0e5  # 0.5 m²;米制误当毫米(4m 房算成 4mm)必被此项拦下
MAX_COORD_MM = 1.0e7  # 10 km,荒谬坐标界(捕捉解析错位/单位混乱)


@dataclass(frozen=True)
class StructureValidation:
    total_rooms: int
    valid_room_ids: set[str]
    issues: dict[str, str]  # room_id -> 问题码

    @property
    def is_usable(self) -> bool:
        return bool(self.valid_room_ids)


def _polygon_area_mm2(polygon: list[Any]) -> float:
    """shoelace 面积(绝对值)。共线/退化多边形面积趋近 0。"""
    n = len(polygon)
    total = 0.0
    for i in range(n):
        a = polygon[i]
        b = polygon[(i + 1) % n]
        total += a.x * b.y - b.x * a.y
    return abs(total) / 2.0


def validate_room(room: RoomGeometry) -> str | None:
    """返回问题码(几何无效)或 None(有效)。"""
    polygon = room.polygon
    if len(polygon) < 3:
        return STRUCTURE_ROOM_INVALID
    for point in polygon:
        # NaN/inf 是合法 float,会穿透 _optional_float 并毒化画布 min/max 与相机计算
        if not (math.isfinite(point.x) and math.isfinite(point.y)):
            return STRUCTURE_ROOM_INVALID
        if abs(point.x) > MAX_COORD_MM or abs(point.y) > MAX_COORD_MM:
            return STRUCTURE_ROOM_INVALID
    # 面积阈值同时兜住共线(面积≈0)与过小/单位错乱房间
    if _polygon_area_mm2(polygon) < MIN_ROOM_AREA_MM2:
        return STRUCTURE_ROOM_INVALID
    return None


def validate_spatial_model(model: SpatialModel) -> StructureValidation:
    valid_room_ids: set[str] = set()
    issues: dict[str, str] = {}
    for room in model.rooms:
        code = validate_room(room)
        if code is None:
            valid_room_ids.add(room.id)
        else:
            issues[room.id] = code
    return StructureValidation(
        total_rooms=len(model.rooms),
        valid_room_ids=valid_room_ids,
        issues=issues,
    )


def structure_snapshot_source(structure: Any) -> dict[str, Any]:
    """结构快照 DB 行 → SpatialModelBuilder 输入映射(从 pipeline 迁出,service 同用)。"""
    return {
        "roomInfoList": structure.rooms or [],
        "wallProfile": structure.walls or [],
        "holeInfoList": structure.openings or [],
        "elementMeshInfoList": structure.element_mesh_summary or [],
    }
