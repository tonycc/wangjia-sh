"""冻结布局的渲染数据与几何合同，不生成候选或求解布局。

版本默认值保留旧冻结合同；回放优先使用 SceneSpec 中记录的版本。
"""

import hashlib
import math
from dataclasses import dataclass, field

from shapely.geometry import Polygon

from app.domains.rendering.sofa_geometry import SofaGeometry

SCHEMA_VERSION = 1


CATALOG_VERSION = 16  # 四人桌椅整组足迹 + 异常深沙发的均衡尺度上限


RULESET_VERSION = 45  # 会客组以茶几为中心串联候选；旧覆盖继续走版本校验


SOLVER_TYPE = "cp_sat_shapely"


LAYOUT_SOLVER_VERSION = f"solver-s{SCHEMA_VERSION}-c{CATALOG_VERSION}-r{RULESET_VERSION}"


_WALL_ROLES = frozenset({"primary", "desk", "storage", "fixture"})  # 靠墙


@dataclass(frozen=True)
class FurnitureItem:
    slot_id: str  # room_id:role:index —— 稳定 ID(LI 覆盖用)
    name: str
    role: str
    x_mm: float  # 家具中心,房间局部坐标(相对 origin_world)
    y_mm: float
    width_mm: int  # 面宽(沿墙方向)
    depth_mm: int  # 进深(法向)
    height_mm: int
    orientation_deg: float  # 家具正面朝向(0=+x,逆时针);靠墙家具朝房间内(墙内法向)
    asset_id: str | None = None  # 绑定的设计资产（D1 穿透;布局求解阶段为 None）
    # 资产模型默认朝向；不入 to_dict()，避免污染 layout_hash（摆位语义不含模型校正）。
    default_orientation_deg: float = 0.0
    # 统一类别/空间上下文：旧覆盖读取时允许为空，新布局输出由目录边界补齐。
    required_category: str | None = None
    room_type_code: str | None = None
    zone_id: str | None = None
    zone_type_code: str | None = None
    spatial_context_hash: str | None = None
    # 安装合同为可选字段：旧布局没有这些值时仍按落地、base=0 读取；新安装项
    # 必须由安装合同解析后再写入，不能靠房间名称推断。
    mounting_mode: str | None = None
    base_elevation_mm: float | None = None
    support_slot_id: str | None = None
    placement_profile: str | None = None
    placement_rule_version: str | None = None
    group_id: str | None = None
    parent_slot_id: str | None = None
    seat_index: int | None = None
    dining_rule_version: str | None = None
    asset_content_version: str | None = None  # 内部覆盖锁定版本，不进入公开摆位 DTO
    sofa_geometry: SofaGeometry | None = None

    def to_dict(self) -> dict:
        payload = {
            "slot_id": self.slot_id,
            "name": self.name,
            "role": self.role,
            "x_mm": round(self.x_mm, 1),
            "y_mm": round(self.y_mm, 1),
            "width_mm": self.width_mm,
            "depth_mm": self.depth_mm,
            "height_mm": self.height_mm,
            "orientation_deg": round(self.orientation_deg, 1),
            "asset_id": self.asset_id,
        }
        for key in (
            "required_category",
            "room_type_code",
            "zone_id",
            "zone_type_code",
            "spatial_context_hash",
            "mounting_mode",
            "base_elevation_mm",
            "support_slot_id",
            "placement_profile",
            "placement_rule_version",
            "group_id",
            "parent_slot_id",
            "seat_index",
            "dining_rule_version",
        ):
            value = getattr(self, key)
            if value is not None:
                payload[key] = value
        if self.sofa_geometry is not None:
            payload["sofa_geometry"] = self.sofa_geometry.model_dump(mode="json")
        return payload


@dataclass(frozen=True)
class FurnitureLayout:
    room_id: str
    items: list[FurnitureItem]
    structure_hash: str  # 绑定结构快照,防旧布局错套新结构(LI-2)
    origin_world_x: float  # 局部坐标原点的世界位置(bbox min)
    origin_world_y: float
    schema_version: int = SCHEMA_VERSION
    catalog_version: int = CATALOG_VERSION
    ruleset_version: int = RULESET_VERSION
    layout_revision: int = 0
    skipped: list[str] = field(default_factory=list)  # 放不下的家具名
    skipped_reasons: dict[str, str] = field(default_factory=dict)
    actual_coverage: float = 0.0
    target_coverage: float = 0.0
    quality_warnings: list[str] = field(default_factory=list)
    solver_type: str = SOLVER_TYPE

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "room_id": self.room_id,
            "structure_hash": self.structure_hash,
            "coordinate_system": {
                "unit": "mm",
                "origin_world": [self.origin_world_x, self.origin_world_y],
                "x_axis": "world +x",
                "y_axis": "world +y",
                "orientation": "家具正面朝向角度,0=+x 逆时针为正",
            },
            "catalog_version": self.catalog_version,
            "ruleset_version": self.ruleset_version,
            "solver_type": self.solver_type,
            "layout_revision": self.layout_revision,
            "actual_coverage": round(self.actual_coverage, 4),
            "target_coverage": round(self.target_coverage, 4),
            "quality_warnings": list(self.quality_warnings),
            "items": [item.to_dict() for item in self.items],
            "skipped": list(self.skipped),
            "skipped_reasons": dict(self.skipped_reasons),
        }


def item_polygon(item: FurnitureItem) -> Polygon:
    theta = math.radians(item.orientation_deg)
    nx, ny = math.cos(theta), math.sin(theta)
    tx, ty = -ny, nx
    if item.sofa_geometry is not None:
        item.sofa_geometry.validate_dimensions((item.width_mm, item.depth_mm, item.height_mm))
        return Polygon([
            (item.x_mm + tx * u + nx * v, item.y_mm + ty * u + ny * v)
            for u, v in item.sofa_geometry.local_points()
        ])
    half_width = item.width_mm / 2
    half_depth = item.depth_mm / 2
    return Polygon(
        [
            (
                item.x_mm + tx * half_width + nx * half_depth,
                item.y_mm + ty * half_width + ny * half_depth,
            ),
            (
                item.x_mm - tx * half_width + nx * half_depth,
                item.y_mm - ty * half_width + ny * half_depth,
            ),
            (
                item.x_mm - tx * half_width - nx * half_depth,
                item.y_mm - ty * half_width - ny * half_depth,
            ),
            (
                item.x_mm + tx * half_width - nx * half_depth,
                item.y_mm + ty * half_width - ny * half_depth,
            ),
        ]
    )


def _dedup_counts(names: list[str]) -> list[str]:
    """去重保序,重复计数:['床头柜','床头柜'] → ['床头柜×2']。"""
    counts: dict[str, int] = {}
    for name in names:
        counts[name] = counts.get(name, 0) + 1
    return [f"{name}×{c}" if c > 1 else name for name, c in counts.items()]


def layout_to_prompt_text(layout: FurnitureLayout, room_label: str) -> str:
    """几何布局 → prompt 家具描述(OPT2-1/2-2 接入 / 图文一致)。

    只述**实际放下**的家具(skip 的不提,不误导模型);不强求精确左右方位(相机视角相对,
    留给控制图),用"沿墙/居中"相对描述 + 通道提醒。取代已退役的文字家具计划。
    """
    if not layout.items:
        return ""
    wall_names = [item.name for item in layout.items if item.role in _WALL_ROLES]
    dining_names = [item.name for item in layout.items if item.name == "餐桌"]
    has_sideboard = any(item.name == "餐边柜" for item in layout.items)
    central_names = [
        item.name for item in layout.items if item.role not in _WALL_ROLES and item.name != "餐桌"
    ]
    clauses: list[str] = []
    if wall_names:
        clauses.append("、".join(_dedup_counts(wall_names)) + "沿墙摆放")
    if dining_names:
        dining_clause = "、".join(_dedup_counts(dining_names)) + "靠近厨房布置"
        if has_sideboard:
            dining_clause += "，并与餐边柜形成完整餐区组合"
        clauses.append(dining_clause)
    if central_names:
        clauses.append("、".join(_dedup_counts(central_names)) + "居中摆放")
    return (
        f"{room_label}内布置以下家具："
        + "；".join(clauses)
        + "；家具之间留出通行动线，不遮挡门窗。"
    )


def layout_structure_hash(rooms_payload: object) -> str:
    """结构快照内容 hash(绑定布局,防错套)。稳定序列化后 sha256 前 16 位。"""
    import json

    blob = json.dumps(rooms_payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
