"""家具布局求解器(OPT2-1 / L3 起点 / 方案 F1a)。

酷家乐 floorplanstructure 不返回家具(实测户型 elements 仅 pillar 等建筑构件),
家具布局是自研核心资产。本模块维护 catalog/role 并执行**几何求解**：输出每件家具
的占位框 + 房间局部坐标 + 朝向,可 JSON 序列化、可覆盖
(为阶段五 LI 用户拖拽调整摆位预埋:稳定 slot_id + 版本 + 结构绑定防错套)。

求解保持确定性：先按房间面积与模型原始比例生成离散候选，再由 CP-SAT 全局选择
家具组合，并用 Shapely 对旋转后的真实占位多边形做边界、门区和碰撞校验。旧启发式
实现仅保留作迁移对照，不在生产入口中回退调用。
"""

import hashlib
import math
import time
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from shapely import get_coordinates
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from app.domains.design_assets.category_registry import (
    registry_category,
    registry_category_for_furniture_name,
)
from app.domains.rendering.control_maps import RoomGeometry
from app.domains.rendering.cp_sat_layout import (
    DEFAULT_SOLVE_TIMEOUT_SECONDS,
    CpSatPlacementCandidate,
    LayoutSolverError,
    select_layout_candidates,
)
from app.domains.rendering.device_generation import DeviceGenerationInput
from app.domains.rendering.dining_groups import dining_group_id
from app.domains.rendering.placement_rules import (
    PlacementEvidence,
    PlacementResolutionError,
    allows_support_contact,
    resolve_item_placement,
    support_contact_is_valid,
    validate_resolved_placement,
    vertical_interval_mm,
)
from app.domains.rendering.room_openings import openings_for_room
from app.domains.rendering.sofa_geometry import SofaGeometry
from app.domains.rendering.supplemental_generation import (
    SUPPLEMENTAL_ROLES,
    SupplementalFurnitureInput,
)
from app.domains.scene_compiler.spatial_context import (
    normalize_room_type,
    normalize_spatial_context,
)

if TYPE_CHECKING:
    from app.domains.rendering.dining_generation import DiningGenerationInput

# role-based catalog:规范化房间键 → [(家具, role)]。目录属于几何求解器的生产输入，
# 与已退役的文字版 furniture_plan 解耦后在本模块单一维护。
FURNITURE_CATALOG: dict[str, list[tuple[str, str]]] = {
    "客厅": [
        ("沙发", "primary"),
        ("电视柜", "storage"),
        ("茶几", "central"),
        ("餐桌", "central"),
        ("餐边柜", "storage"),
    ],
    "客餐厅": [
        ("沙发", "primary"),
        ("电视柜", "storage"),
        ("茶几", "central"),
        ("餐桌", "central"),
        ("餐边柜", "storage"),
    ],
    "卧室": [("床", "primary"), ("床头柜", "storage"), ("衣柜", "storage")],
    "主卧": [("床", "primary"), ("床头柜", "storage"), ("衣柜", "storage")],
    "次卧": [("床", "primary"), ("床头柜", "storage"), ("衣柜", "storage")],
    "儿童房": [
        ("儿童床", "primary"),
        ("书桌", "desk"),
        ("书架", "storage"),
        ("衣柜", "storage"),
    ],
    "书房": [("书桌", "desk"), ("书架", "storage"), ("座椅", "central")],
    "餐厅": [("餐桌", "central"), ("餐边柜", "storage")],
    "厨房": [("橱柜", "fixture"), ("灶台", "fixture"), ("水槽", "fixture")],
    "卫生间": [("马桶", "fixture"), ("洗手台", "fixture"), ("淋浴", "fixture")],
    "阳台": [("休闲椅", "central"), ("洗衣机", "fixture")],
    "玄关": [("鞋柜", "storage")],
    "衣帽间": [("挂衣架", "storage"), ("储物柜", "storage")],
    "储物间": [("储物柜", "storage")],
    "其他": [("储物柜", "storage")],
}
DEFAULT_FURNITURE: list[tuple[str, str]] = [("储物柜", "storage")]


def _category_code_for_name(name: str) -> str | None:
    """只在旧目录边界把展示名称转换成标准类别。"""

    return registry_category_for_furniture_name(name)


def _category_code_for_item(item: "FurnitureItem") -> str | None:
    """运行时优先消费冻结类别；旧布局才回退到一次性名称兼容映射。"""

    return item.required_category or _category_code_for_name(item.name)


def _category_is(item: "FurnitureItem", *category_codes: str) -> bool:
    return _category_code_for_item(item) in category_codes


def _resolve_layout_item_placement(
    item: "FurnitureItem",
    *,
    room_id: str,
    placement_evidence_by_slot: Mapping[str, PlacementEvidence] | None,
) -> "FurnitureItem":
    """仅用显式证据解析安装合同，不把类别要求当成已确认事实。"""

    evidence = (
        placement_evidence_by_slot.get(item.slot_id)
        if placement_evidence_by_slot is not None
        else None
    )
    if evidence is None:
        # 兼容旧布局的可选字段；既不补造安装结论，也不重解释历史冻结合同。
        return item
    try:
        return resolve_item_placement(item, evidence)
    except PlacementResolutionError as exc:
        raise LayoutSolverError(
            "LAYOUT_PLACEMENT_UNRESOLVED",
            f"{item.name}({item.slot_id})安装合同无效: {exc.message}",
            room_id=room_id,
        ) from exc


def _dimension_name_for_item(item: "FurnitureItem") -> str:
    """用类别的历史尺寸键读取目录参数，不让显示名改变几何。"""

    category = registry_category(_category_code_for_item(item) or "")
    return (
        category.legacy_furniture_name if category and category.legacy_furniture_name else item.name
    )


def _normalize_room_key(label: str) -> str:
    text = (label or "").strip()
    normalized = text.lower()
    normalized_code = normalize_room_type(text)
    code_to_key = {
        "living": "客厅",
        "living_dining": "客餐厅",
        "bedroom": "卧室",
        "master_bedroom": "主卧",
        "guest_bedroom": "次卧",
        "children_room": "儿童房",
        "study": "书房",
        "dining": "餐厅",
        "kitchen": "厨房",
        "bathroom": "卫生间",
        "balcony": "阳台",
        "laundry": "洗衣房",
        "entrance": "玄关",
        "cloakroom": "衣帽间",
        "storage": "储物间",
        "corridor": "走廊",
        "other": "其他",
    }
    if normalized_code in code_to_key:
        return code_to_key[normalized_code]
    if "儿童" in text or "children" in normalized or "kid" in normalized:
        return "儿童房"
    if "客餐" in text or "living_dining" in normalized or "living dining" in normalized:
        return "客餐厅"
    if "客厅" in text or "起居" in text or "living" in normalized:
        return "客厅"
    if "餐" in text or "dining" in normalized:
        return "餐厅"
    if "书房" in text or "study" in normalized or "office" in normalized:
        return "书房"
    if "主卧" in text or "master_bedroom" in normalized or "master bedroom" in normalized:
        return "主卧"
    if (
        "次卧" in text
        or "客卧" in text
        or "guest_bedroom" in normalized
        or "guest bedroom" in normalized
    ):
        return "次卧"
    if "卧" in text or "bedroom" in normalized:
        return "卧室"
    if "厨" in text or "kitchen" in normalized:
        return "厨房"
    if "卫" in text or "洗手间" in text or "bathroom" in normalized or "toilet" in normalized:
        return "卫生间"
    if "阳台" in text or "balcony" in normalized:
        return "阳台"
    if "玄关" in text or "entry" in normalized or "foyer" in normalized:
        return "玄关"
    if "衣帽" in text or "closet" in normalized or "wardrobe" in normalized:
        return "衣帽间"
    if "储物" in text or "storage" in normalized or "utility" in normalized:
        return "储物间"
    if text == "其他" or normalized == "other":
        return "其他"
    return text


SCHEMA_VERSION = 1
CATALOG_VERSION = 16  # 四人桌椅整组足迹 + 异常深沙发的均衡尺度上限
RULESET_VERSION = 45  # 会客组以茶几为中心串联候选；旧覆盖继续走版本校验
SOLVER_TYPE = "cp_sat_shapely"
LAYOUT_SOLVER_VERSION = f"solver-s{SCHEMA_VERSION}-c{CATALOG_VERSION}-r{RULESET_VERSION}"

# 家具模型基准占位尺寸(mm):name -> (width 面宽, depth 进深, height 高)
FURNITURE_DIMENSIONS: dict[str, tuple[int, int, int]] = {
    "沙发": (2200, 900, 800),
    "茶几": (1200, 600, 450),
    "电视柜": (1800, 400, 500),
    "床": (1800, 2000, 500),
    "床头柜": (500, 400, 500),
    "衣柜": (1600, 600, 2200),
    "儿童床": (1200, 2000, 500),
    "书桌": (1200, 600, 750),
    "书架": (800, 300, 2000),
    "座椅": (500, 500, 900),
    # 2D 符号和空间功能都表示“餐桌 + 四把餐椅”整组，不能再用
    # 单张桌面的 1400 × 800 尺寸，否则在客餐厅中会明显偏小。
    "餐桌": (1600, 1200, 750),
    "餐边柜": (1200, 400, 800),
    "橱柜": (2000, 600, 850),
    "灶台": (700, 600, 850),
    "水槽": (800, 600, 850),
    "马桶": (400, 700, 750),
    "洗手台": (800, 500, 800),
    "淋浴": (900, 900, 2000),
    "休闲椅": (700, 700, 900),
    "洗衣机": (600, 600, 850),
    "鞋柜": (1000, 350, 1200),
    "挂衣架": (1000, 600, 1800),
    "储物柜": (800, 400, 1800),
}
_DEFAULT_DIM = (800, 400, 1000)
FurnitureModelDimensions = tuple[float, float, float]
_MAX_BOUND_MODEL_HEIGHT_MM = 2600.0
# 真实模型长宽比与目录语义足迹可能差异很大。允许适度溢出以提升视觉占比，但任一
# 水平轴不得超过当前目录候选的 1.3 倍，避免浅柜/长凳在长墙空间被 cover 放大数倍。
_MAX_BOUND_MODEL_AXIS_OVERFLOW = 1.30

# 绑定模型可以因原始包围盒比例与品类基准不同而无法同时填满三个目标轴。此时仍只
# 使用统一倍率，但最终实际包围盒不得突破品类的功能尺度上限；大空间通过组合家具
# 增加密度，不能继续把床、沙发或柜体放大成“建筑构件”。
_MODEL_MAX_DIMENSIONS: dict[str, tuple[int, int, int]] = {
    # 某些通用沙发模型包围盒进深远大于常规沙发。仍使用统一倍率
    # 保持模型不变形，但以 1.35 m 进深为上限，避免挤占整个会客区。
    "沙发": (2800, 1350, 1200),
    "茶几": (1800, 1000, 750),
    "电视柜": (2800, 650, 900),
    "床": (2600, 2400, 1100),
    "床头柜": (750, 650, 850),
    "衣柜": (2600, 900, 2600),
    "儿童床": (1600, 2400, 1100),
    "书桌": (1800, 900, 1100),
    "书架": (1600, 600, 2600),
    "座椅": (1100, 1100, 1300),
    "餐桌": (2400, 1800, 1200),
    # 当前通用餐边柜资产本体高约 2.31 m；高度上限过低会因统一倍率把平面占地
    # 一并压到 1.2 m × 0.2 m。允许高柜形态后仍保持三轴同倍率，不拉伸模型。
    "餐边柜": (2200, 700, 2400),
    "橱柜": (3000, 850, 1200),
    "灶台": (1100, 850, 1200),
    "水槽": (1200, 850, 1200),
    "马桶": (750, 1100, 1200),
    "洗手台": (1400, 800, 1200),
    "淋浴": (1400, 1400, 2400),
    "休闲椅": (1100, 1100, 1300),
    "洗衣机": (900, 900, 1200),
    "鞋柜": (1800, 650, 1800),
    "挂衣架": (1800, 900, 2400),
    "储物柜": (1600, 800, 2400),
}

# 空间画像：(模型原始尺寸参考面积㎡, 最小/最大线性系数, 目标家具占地率)。
# 面积平方根给出连续线性系数；若预测占比低于目标，再在上限内二分增大。
# 目标是视觉密度而非真实 SKU；同一件家具的宽、深、高始终使用相同线性系数。
_ADAPTIVE_ROOM_PROFILES: dict[str, tuple[float, float, float, float]] = {
    "客厅": (12.0, 1.00, 2.20, 0.18),
    "客餐厅": (12.0, 1.00, 2.20, 0.18),
    "卧室": (10.0, 1.00, 1.55, 0.30),
    "主卧": (14.0, 1.00, 1.45, 0.28),
    "次卧": (9.0, 1.00, 1.35, 0.27),
    "儿童房": (8.0, 1.00, 1.65, 0.28),
    "书房": (7.0, 1.00, 1.80, 0.18),
    "餐厅": (8.0, 1.00, 1.70, 0.18),
    "厨房": (6.0, 1.00, 2.00, 0.24),
    "卫生间": (4.0, 1.00, 1.45, 0.25),
    "阳台": (4.0, 1.00, 1.70, 0.22),
    "玄关": (3.0, 1.00, 2.00, 0.12),
    "衣帽间": (5.0, 1.00, 2.00, 0.18),
    "储物间": (4.0, 1.00, 2.00, 0.14),
    "其他": (6.0, 1.00, 1.80, 0.10),
}

# 单件家具保持原始长宽高比例时的最大线性倍率。达到上限后通过补充模块增加空间密度，
# 不再把一件家具放大到接近墙高或穿过相邻墙体。
_ADAPTIVE_ITEM_MAX_SCALES: dict[str, float] = {
    # 客餐厅扩容后优先增加独立座椅与餐区密度，主沙发不再超过
    # 1.50 倍（3.3 m）；放不下时仍按净宽、门区和通道回退。
    "沙发": 1.50,
    "茶几": 1.45,
    "电视柜": 1.55,
    "床": 1.20,
    "床头柜": 1.30,
    "衣柜": 1.20,
    "儿童床": 1.20,
    "书桌": 1.35,
    "书架": 1.20,
    "座椅": 1.30,
    "餐桌": 1.35,
    "餐边柜": 1.50,
    "橱柜": 1.30,
    "灶台": 1.15,
    "水槽": 1.15,
    "马桶": 1.10,
    "洗手台": 1.20,
    "淋浴": 1.10,
    "休闲椅": 1.30,
    "洗衣机": 1.10,
    "鞋柜": 1.40,
    "挂衣架": 1.25,
    "储物柜": 1.25,
}

# 同一品类在不同空间中的合理上限不同；主卧需要明显区别于次卧，但所有三轴仍使用
# 同一个倍率，不能通过分别拉伸宽/深来制造“变大”的假象。
_ROOM_ITEM_MAX_SCALES: dict[tuple[str, str], float] = {
    ("主卧", "床"): 1.25,
    ("主卧", "床头柜"): 1.30,
    ("主卧", "衣柜"): 1.20,
    ("次卧", "床"): 1.15,
    ("次卧", "衣柜"): 1.20,
}

# 大空间达到单件合理尺度后，用现有模型补足组合密度；避免把一个模型无限拉长。
# 餐椅仍由餐桌组合模型/语义足迹表达，不新增独立 SKU 或契约类型。
_SUPPLEMENTAL_MODULES: dict[str, tuple[tuple[float, str, str], ...]] = {
    "客厅": (
        (30.0, "座椅", "central"),
        (45.0, "座椅", "central"),
    ),
    "客餐厅": (
        (30.0, "座椅", "central"),
        (45.0, "座椅", "central"),
    ),
    "卧室": ((14.0, "床头柜", "storage"),),
    "主卧": (
        (14.0, "床头柜", "storage"),
        (18.0, "书桌", "desk"),
    ),
    "次卧": ((14.0, "床头柜", "storage"),),
    "书房": ((12.0, "书架", "storage"),),
    "餐厅": ((12.0, "餐边柜", "storage"),),
    "厨房": ((10.0, "橱柜", "fixture"),),
    "阳台": ((6.0, "休闲椅", "central"), (10.0, "休闲椅", "central")),
    "玄关": ((6.0, "鞋柜", "storage"),),
    "衣帽间": ((8.0, "储物柜", "storage"), (12.0, "储物柜", "storage")),
    "储物间": ((5.0, "储物柜", "storage"), (8.0, "储物柜", "storage")),
    "其他": ((8.0, "储物柜", "storage"), (12.0, "储物柜", "storage")),
}

_WALL_ROLES = frozenset({"primary", "desk", "storage", "fixture"})  # 靠墙
_WALL_GAP_MM = 50.0  # 缺少墙厚数据时的普通柜体兼容间距
_SOFA_BACK_GAP_MM = 0.0  # 缺少墙厚数据时沙发后沿贴房间边界
_BED_HEADBOARD_GAP_MM = 0.0  # 缺少墙厚数据时床头后沿贴房间边界
_DEFAULT_WALL_THICKNESS_MM = 240.0
_WALL_END_CLEARANCE_MM = 80.0
_SCAN_STEP_MM = 100.0  # 沿墙扫描步长
_DOOR_CLEARANCE_MM = 900.0  # 门洞前净空深度；同时覆盖常见平开门扇范围
_DOOR_LATERAL_CLEARANCE_MM = 100.0
_NON_PASSAGE_OPENING_SILL_MM = 150.0  # 高门槛推拉扇不作为地面通行口计算
_OPENING_WALL_THRESHOLD_MM = 300.0  # 开口归属墙的中点距离阈值
# 凹形卧室的入口常位于窄走廊/转角处。只保留门扇回转矩形会允许床组
# 紧贴门框，数值上不碰撞却把进入主空间的通道完全堵住。普通/大卧室扩大
# 650 mm；紧凑卧室已有 900~1100 mm 门洞净空，只追加 400 mm，避免转身区
# 吞掉整个主空间并误报无解。标准矩形卧室仍只使用原门区。
_BEDROOM_ENTRY_TURN_CLEARANCE_MM = 650.0
_COMPACT_BEDROOM_ENTRY_TURN_CLEARANCE_MM = 400.0
_COMPACT_BEDROOM_MAX_AREA_MM2 = 9_000_000.0
_CONCAVE_ROOM_AREA_THRESHOLD_MM2 = 500_000.0

# 实际选中家具的优先占地率。首轮在 CP-SAT 内作为硬约束计算，不再相信“目录全部
# 能放下”的求解前预测；若几何上无解，后续完整度降级允许低于该目标的安全布局。
_MINIMUM_SELECTED_COVERAGE: dict[str, float] = {
    "客厅": 0.16,
    # 沙发、餐桌都沿墙后，客餐分区与门洞会保留更大连续动线；15% 是家具本体
    # 足迹下限（不把通道净空虚算为家具），尺寸评分仍优先选择可行的大规格组合。
    "客餐厅": 0.15,
    "卧室": 0.26,
    "主卧": 0.24,
    "次卧": 0.25,
    "儿童房": 0.25,
    "书房": 0.16,
    "餐厅": 0.15,
    "厨房": 0.21,
    "卫生间": 0.21,
    "阳台": 0.13,
    "玄关": 0.10,
    "衣帽间": 0.16,
    "储物间": 0.12,
    "其他": 0.08,
}

# 目录理论足迹并不等于几何上可同时摆放的足迹（靠墙、门区与功能距离还会继续
# 压缩可行域）。最低占地率最多取目录理论上限的这一比例，避免在超大卫生间、
# 狭长阳台等非典型空间中要求有限家具目录覆盖一个不可能达到的固定百分比。
_CATALOG_CAPACITY_TARGET_RATIO = 0.80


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
    # 必须由 placement_rules 解析后再写入，不能靠房间名称推断。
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


@dataclass(frozen=True)
class LayoutViolation:
    slot_id: str
    kind: str  # out_of_bounds / wall_overlap / structural_overlap / unknown_slot / duplicate_slot
    message: str

    def to_dict(self) -> dict:
        return {"slot_id": self.slot_id, "kind": self.kind, "message": self.message}


# ---------------------------------------------------------------------------
# 几何工具
# ---------------------------------------------------------------------------


def _bbox(polygon: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in polygon]
    ys = [p[1] for p in polygon]
    return min(xs), min(ys), max(xs), max(ys)


def _polygon_area_m2(polygon: list[tuple[float, float]]) -> float:
    """用结构多边形补算面积，避免上游缺失 area 时关闭自适应。"""
    if len(polygon) < 3:
        return 0.0
    twice_area = sum(
        polygon[index][0] * polygon[(index + 1) % len(polygon)][1]
        - polygon[(index + 1) % len(polygon)][0] * polygon[index][1]
        for index in range(len(polygon))
    )
    return abs(twice_area) / 2_000_000


def _centroid(polygon: list[tuple[float, float]]) -> tuple[float, float]:
    n = len(polygon)
    return sum(p[0] for p in polygon) / n, sum(p[1] for p in polygon) / n


def _inward_normal(
    a: tuple[float, float],
    b: tuple[float, float],
    centroid: tuple[float, float],
    room_geometry: BaseGeometry | None = None,
) -> tuple[float, float]:
    """墙段 a→b 的单位内法向。

    凹房的整体质心可能位于某段局部边界的外侧，仅用“朝向质心”会把
    L 形入口墙的门区生成到房间外。CP-SAT 路径传入 Shapely 房间时，优先用
    墙中点两侧的小步试探判定局部内侧；旧启发式对照路径仍可回退质心判定。
    """
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 1e-9:
        return 0.0, 0.0
    nx, ny = -dy / length, dx / length
    mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    if room_geometry is not None:
        for probe_mm in (1.0, 10.0, 50.0):
            positive_inside = room_geometry.covers(
                Point(mid[0] + nx * probe_mm, mid[1] + ny * probe_mm)
            )
            negative_inside = room_geometry.covers(
                Point(mid[0] - nx * probe_mm, mid[1] - ny * probe_mm)
            )
            if positive_inside != negative_inside:
                return (nx, ny) if positive_inside else (-nx, -ny)
    if nx * (centroid[0] - mid[0]) + ny * (centroid[1] - mid[1]) < 0:
        nx, ny = -nx, -ny
    return nx, ny


def _collapse_collinear_wall_vertices(
    polygon: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    """合并轮廓上连续共线的墙节点。

    户型解析会在门窗端点处拆分外轮廓。若直接把每两个节点都当成独立墙段，
    一面完整长墙会变成若干只有几百毫米的短墙，沙发和餐桌便无法生成靠墙
    候选。门窗净空仍会在后续作为独立几何障碍过滤，因此这里可以安全恢复
    连续墙面的真实长度。
    """

    points = list(polygon)
    changed = True
    while changed and len(points) > 3:
        changed = False
        for index, current in enumerate(points):
            previous = points[index - 1]
            following = points[(index + 1) % len(points)]
            first = (current[0] - previous[0], current[1] - previous[1])
            second = (following[0] - current[0], following[1] - current[1])
            first_length = math.hypot(*first)
            second_length = math.hypot(*second)
            if first_length <= 1e-6 or second_length <= 1e-6:
                del points[index]
                changed = True
                break
            cross = first[0] * second[1] - first[1] * second[0]
            dot = first[0] * second[0] + first[1] * second[1]
            if abs(cross) <= first_length * second_length * 1e-8 and dot > 0:
                del points[index]
                changed = True
                break
    return points


def _item_aabb(
    cx: float, cy: float, width: float, depth: float, orientation_deg: float
) -> tuple[float, float, float, float]:
    """旋转矩形的世界轴对齐包围盒。orientation=正面法向;面宽沿切向(法向+90°)。"""
    theta = math.radians(orientation_deg)
    nx, ny = math.cos(theta), math.sin(theta)  # 法向(进深方向)
    tx, ty = -ny, nx  # 切向(面宽方向)
    hw, hd = width / 2, depth / 2
    corners = [
        (cx + tx * hw + nx * hd, cy + ty * hw + ny * hd),
        (cx - tx * hw + nx * hd, cy - ty * hw + ny * hd),
        (cx + tx * hw - nx * hd, cy + ty * hw - ny * hd),
        (cx - tx * hw - nx * hd, cy - ty * hw - ny * hd),
    ]
    xs = [c[0] for c in corners]
    ys = [c[1] for c in corners]
    return min(xs), min(ys), max(xs), max(ys)


def _overlap(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def _within(inner: tuple[float, ...], outer: tuple[float, float, float, float]) -> bool:
    return (
        inner[0] >= outer[0] - 1e-6
        and inner[1] >= outer[1] - 1e-6
        and inner[2] <= outer[2] + 1e-6
        and inner[3] <= outer[3] + 1e-6
    )


# ---------------------------------------------------------------------------
# 求解
# ---------------------------------------------------------------------------


def _dimensions(name: str) -> tuple[int, int, int]:
    return FURNITURE_DIMENSIONS.get(name, _DEFAULT_DIM)


def align_model_dimensions_to_category(
    name: str,
    model_dimensions: FurnitureModelDimensions,
) -> tuple[FurnitureModelDimensions, float]:
    """把模型水平轴归一到品类语义，返回尺寸与附加 Y 轴旋转角。

    部分资产的默认朝向元数据会把床长/宽、柜体面宽/进深对调。直接用该包围盒
    求解会产生横床、深柜，并迫使 2D 层伪造另一套占地。这里只允许交换两个水平
    轴，不改变任何轴的比例；调用方把返回的 90° 校正同步应用到模型朝向。
    """

    standard = FURNITURE_DIMENSIONS.get(name)
    width, depth, height = model_dimensions
    if standard is None or min(width, depth, height) <= 0:
        return model_dimensions, 0.0
    target_ratio = standard[0] / standard[1]
    direct_error = abs(math.log((width / depth) / target_ratio))
    swapped_error = abs(math.log((depth / width) / target_ratio))
    if swapped_error + 1e-9 < direct_error:
        return (depth, width, height), 90.0
    return model_dimensions, 0.0


def _round_dimension_mm(value: float, step: int) -> int:
    return max(step, int(math.floor(value / step + 0.5)) * step)


def _catalog_for_room(room_key: str, area_m2: float) -> list[tuple[str, str]]:
    """按面积补齐可重复功能模块，基础目录本身保持不可变。"""
    catalog = list(FURNITURE_CATALOG.get(room_key, DEFAULT_FURNITURE))
    catalog.extend(
        (name, role)
        for threshold, name, role in _SUPPLEMENTAL_MODULES.get(room_key, ())
        if area_m2 >= threshold
    )
    return catalog


def _scaled_dimensions(
    name: str,
    room_key: str,
    area_scale: float,
) -> tuple[int, int, int]:
    """把空间线性系数等比例映射到家具三轴，保持模型原始长宽高比例。"""
    standard = _dimensions(name)
    if room_key not in _ADAPTIVE_ROOM_PROFILES or name not in FURNITURE_DIMENSIONS:
        return standard
    item_max_scale = _ROOM_ITEM_MAX_SCALES.get(
        (room_key, name),
        _ADAPTIVE_ITEM_MAX_SCALES.get(name, 1.25),
    )
    resolved_scale = min(area_scale, item_max_scale)
    return (
        _round_dimension_mm(standard[0] * resolved_scale, 1),
        _round_dimension_mm(standard[1] * resolved_scale, 1),
        _round_dimension_mm(standard[2] * resolved_scale, 1),
    )


def _predicted_coverage(
    room_key: str,
    area_m2: float,
    catalog: list[tuple[str, str]],
    area_scale: float,
) -> float:
    """求解前的模型占地率预测，用于尺寸闭环而非替代碰撞校验。"""
    if area_m2 <= 0:
        return 0.0
    footprint_mm2 = sum(
        width * depth
        for name, _role in catalog
        for width, depth, _height in [_scaled_dimensions(name, room_key, area_scale)]
    )
    return footprint_mm2 / (area_m2 * 1_000_000)


def _adaptive_area_scale(room_key: str, area_m2: float) -> float:
    """由面积与目标占地率共同确定线性系数，结果稳定且可复现。"""
    profile = _ADAPTIVE_ROOM_PROFILES.get(room_key)
    if profile is None or area_m2 <= 0:
        return 1.0
    reference_area, minimum_scale, maximum_scale, target_coverage = profile
    base_scale = min(
        max(math.sqrt(area_m2 / reference_area), minimum_scale),
        maximum_scale,
    )
    catalog = _catalog_for_room(room_key, area_m2)
    if (
        base_scale >= maximum_scale
        or _predicted_coverage(room_key, area_m2, catalog, base_scale) >= target_coverage
    ):
        return base_scale

    # 二分寻找刚好达到目标占比的最小尺寸，避免简单乘倍数造成过度放大。
    lower = base_scale
    upper = maximum_scale
    if _predicted_coverage(room_key, area_m2, catalog, upper) < target_coverage:
        return upper
    for _index in range(18):
        middle = (lower + upper) / 2
        if _predicted_coverage(room_key, area_m2, catalog, middle) < target_coverage:
            lower = middle
        else:
            upper = middle
    return upper


def _dimension_candidates(
    name: str,
    room_key: str,
    area_m2: float,
    *,
    area_scale: float | None = None,
    model_dimensions: FurnitureModelDimensions | None = None,
) -> list[tuple[int, int, int]]:
    """按空间面积连续缩放；有绑定模型时保持其真实三轴比例再参与碰撞回退。"""
    standard = _dimensions(name)
    uses_standard_dimensions = (
        room_key not in _ADAPTIVE_ROOM_PROFILES or name not in FURNITURE_DIMENSIONS or area_m2 <= 0
    )
    if uses_standard_dimensions:
        catalog_candidates = [standard]
    else:
        resolved_scale = (
            _adaptive_area_scale(room_key, area_m2) if area_scale is None else area_scale
        )
        # 放大时依次尝试目标尺寸、2/3 尺寸、1/3 尺寸和原尺寸；缩小时直接使用
        # 最小目标，因为更大的回退尺寸不会改善放不下的问题。
        strengths = (1.0, 2 / 3, 1 / 3, 0.0) if resolved_scale > 1.0 else (1.0,)
        catalog_candidates = []
        for strength in strengths:
            candidate_scale = 1.0 + (resolved_scale - 1.0) * strength
            dimensions = _scaled_dimensions(
                name,
                room_key,
                candidate_scale,
            )
            if dimensions not in catalog_candidates:
                catalog_candidates.append(dimensions)
        # 仅作“核心组合否则无解”的紧凑回退。候选评分始终优先前面的目标大尺寸，
        # 因此正常空间不会选小；门洞切割严重或净宽不足时，允许等比缩放，
        # 仍保持三轴统一倍率，不会再次出现只拉长某一轴的模型变形。
        compact_scales = (0.90, 0.80)
        if _category_code_for_name(name) == "dining_table":
            # 餐桌占地表示“一桌四椅”整组。标准及大空间不得回退到单张小桌的
            # 1280 × 960 mm；20㎡以下保留 90%/80% 回退，避免为了放大餐桌把
            # 主沙发压缩成双人位。
            compact_scales = (0.90, 0.80) if area_m2 < _DINING_TABLE_STANDARD_MIN_AREA_M2 else ()
        for compact_scale in compact_scales:
            dimensions = _scaled_dimensions(name, room_key, compact_scale)
            if dimensions not in catalog_candidates:
                catalog_candidates.append(dimensions)

    if model_dimensions is None or any(value <= 0 for value in model_dimensions):
        return catalog_candidates

    aligned_dimensions, _orientation_correction = align_model_dimensions_to_category(
        name,
        model_dimensions,
    )
    model_width, model_depth, model_height = aligned_dimensions
    category_max = _MODEL_MAX_DIMENSIONS.get(
        name,
        (_DEFAULT_DIM[0] * 2, _DEFAULT_DIM[1] * 2, _MAX_BOUND_MODEL_HEIGHT_MM),
    )
    if name == "沙发" and room_key in {"客厅", "客餐厅"} and area_m2 >= 30:
        # 大空间允许四人位宽度，进深仍受限；净宽和通道由候选几何校验决定。
        category_max = (3600, 1350, 1200)
    maximum_model_scale = min(
        _MAX_BOUND_MODEL_HEIGHT_MM / model_height,
        category_max[0] / model_width,
        category_max[1] / model_depth,
        category_max[2] / model_height,
    )
    model_scales: set[float] = set()
    for target_width, target_depth, _target_height in catalog_candidates:
        width_scale = target_width / model_width
        depth_scale = target_depth / model_depth
        maximum_horizontal_scale = min(
            target_width * _MAX_BOUND_MODEL_AXIS_OVERFLOW / model_width,
            target_depth * _MAX_BOUND_MODEL_AXIS_OVERFLOW / model_depth,
        )
        maximum_scale = min(maximum_model_scale, maximum_horizontal_scale)
        # cover 保证绑定模型在至少一个方向达到目录目标；area/contain 是空间不足时的
        # 等比回退。三种候选都只改变统一倍率，且限制另一轴不会无限溢出。
        model_scales.update(
            {
                min(max(width_scale, depth_scale), maximum_scale),
                min(math.sqrt(width_scale * depth_scale), maximum_scale),
                min(min(width_scale, depth_scale), maximum_scale),
            }
        )

    candidates: list[tuple[int, int, int]] = []
    for model_scale in sorted(model_scales, reverse=True):
        dimensions = (
            _round_dimension_mm(model_width * model_scale, 1),
            _round_dimension_mm(model_depth * model_scale, 1),
            _round_dimension_mm(model_height * model_scale, 1),
        )
        if dimensions not in candidates:
            candidates.append(dimensions)
    return candidates


def _resize_fixed_item_to_current_catalog(
    item: FurnitureItem,
    room_key: str,
    area_m2: float,
    polygon: list[tuple[float, float]],
    *,
    area_scale: float | None = None,
    model_dimensions: FurnitureModelDimensions | None = None,
    forbidden_geometries: list[BaseGeometry] | None = None,
    peer_items: list[FurnitureItem] | None = None,
) -> FurnitureItem:
    """保留用户摆位与朝向，并在不破坏已保存同房布局时升级模型尺寸。"""
    if item.sofa_geometry is not None:
        item.sofa_geometry.validate_dimensions((item.width_mm, item.depth_mm, item.height_mm))
        return item
    dimension_name = _dimension_name_for_item(item)
    if model_dimensions is None and (
        room_key not in _ADAPTIVE_ROOM_PROFILES or dimension_name not in FURNITURE_DIMENSIONS
    ):
        return item

    candidates = _dimension_candidates(
        dimension_name,
        room_key,
        area_m2,
        area_scale=area_scale,
        model_dimensions=model_dimensions,
    )
    room_geometry = Polygon(polygon)
    for width, depth, height in candidates:
        resized = replace(
            item,
            width_mm=width,
            depth_mm=depth,
            height_mm=height,
        )
        footprint = _item_polygon(resized)
        if room_geometry.covers(footprint) and not any(
            _has_area_overlap(footprint, obstacle) for obstacle in forbidden_geometries or []
        ) and not any(
            _items_have_forbidden_collision(resized, peer)
            and _has_area_overlap(footprint, _item_polygon(peer))
            for peer in peer_items or []
        ):
            return resized
    # 理论上旧覆盖已通过边界校验；若当前目标尺寸都放不下，保留原尺寸与位置。
    return item


def _resize_fixed_items_to_current_catalog(
    fixed_items: list[FurnitureItem],
    room_key: str,
    area_m2: float,
    polygon: list[tuple[float, float]],
    model_dimensions_by_slot: dict[str, FurnitureModelDimensions] | None = None,
    *,
    forbidden_geometries: list[BaseGeometry] | None = None,
) -> list[FurnitureItem]:
    """迁移旧保存布局：尺寸可升级，但不得与同房固定家具产生新的实体碰撞。"""
    area_scale = _adaptive_area_scale(room_key, area_m2)
    resized_by_slot: dict[str, FurnitureItem] = {}
    # 未处理项保留已保存尺寸；已处理项使用本轮选中的尺寸。这样任何放大候选
    # 都同时避让前后同房固定项，且原始合法布局始终是确定性的安全回退。
    for item in sorted(fixed_items, key=lambda candidate: candidate.slot_id):
        peers = [
            resized_by_slot.get(peer.slot_id, peer)
            for peer in fixed_items
            if peer.slot_id != item.slot_id
        ]
        resized_by_slot[item.slot_id] = _resize_fixed_item_to_current_catalog(
            item,
            room_key,
            area_m2,
            polygon,
            area_scale=area_scale,
            model_dimensions=(model_dimensions_by_slot or {}).get(item.slot_id),
            forbidden_geometries=forbidden_geometries,
            peer_items=peers,
        )
    return [resized_by_slot[item.slot_id] for item in fixed_items]


def _living_zone_anchor(
    centroid: tuple[float, float],
    kitchen_local: tuple[float, float] | None,
    room_box: tuple[float, float, float, float],
) -> tuple[float, float]:
    """客厅中心远离厨房，给餐区与会客区各自留出连续空间。"""
    if kitchen_local is None:
        return centroid
    dx = centroid[0] - kitchen_local[0]
    dy = centroid[1] - kitchen_local[1]
    distance = math.hypot(dx, dy)
    if distance < 1e-6:
        return centroid
    width = room_box[2] - room_box[0]
    depth = room_box[3] - room_box[1]
    shift = min(distance * 0.45, min(width, depth) * 0.28)
    margin = min(600.0, min(width, depth) * 0.1)
    return (
        min(max(centroid[0] + dx / distance * shift, room_box[0] + margin), room_box[2] - margin),
        min(max(centroid[1] + dy / distance * shift, room_box[1] + margin), room_box[3] - margin),
    )


def kitchen_hint_from_rooms(rooms: list) -> tuple[float, float] | None:
    """厨房质心(世界坐标):供客餐一体空间的餐区锚定。duck-type 读 name/polygon。"""
    for room in rooms:
        labels = (
            getattr(room, "name", "") or "",
            getattr(room, "room_type", "") or "",
        )
        if not any(_normalize_room_key(label) == "厨房" for label in labels):
            continue
        points = getattr(room, "polygon", None) or []
        if not points:
            continue
        geometry = Polygon([(point.x, point.y) for point in points])
        if geometry.is_valid and geometry.area > _CP_AREA_EPSILON:
            centroid = geometry.centroid
            return centroid.x, centroid.y
        return (
            sum(point.x for point in points) / len(points),
            sum(point.y for point in points) / len(points),
        )
    return None


def solve_room_layout(
    room: RoomGeometry,
    structure_hash: str,
    room_label: str | None = None,
    layout_revision: int = 0,
    openings: list | None = None,
    fixed_items: list[FurnitureItem] | None = None,
    kitchen_hint: tuple[float, float] | None = None,
    model_dimensions_by_slot: dict[str, FurnitureModelDimensions] | None = None,
    deadline_monotonic: float | None = None,
    walls: list | None = None,
    structural_elements: list | None = None,
    placement_evidence_by_slot: Mapping[str, PlacementEvidence] | None = None,
    device_generation_by_slot: Mapping[str, DeviceGenerationInput] | None = None,
    dining_generation_by_slot: "Mapping[str, DiningGenerationInput] | None" = None,
    supplemental_generation_by_slot: Mapping[str, SupplementalFurnitureInput] | None = None,
    sofa_geometry_by_slot: Mapping[str, SofaGeometry] | None = None,
) -> FurnitureLayout:
    """使用 CP-SAT 主求解器生成布局；失败直接抛错，不回退旧启发式算法。"""

    return _solve_room_layout_cp_sat(
        room,
        structure_hash,
        room_label=room_label,
        layout_revision=layout_revision,
        openings=openings,
        structural_walls=walls,
        structural_elements=structural_elements,
        fixed_items=fixed_items,
        kitchen_hint=kitchen_hint,
        model_dimensions_by_slot=model_dimensions_by_slot,
        deadline_monotonic=deadline_monotonic,
        placement_evidence_by_slot=placement_evidence_by_slot,
        device_generation_by_slot=device_generation_by_slot,
        dining_generation_by_slot=dining_generation_by_slot,
        supplemental_generation_by_slot=supplemental_generation_by_slot,
        sofa_geometry_by_slot=sofa_geometry_by_slot,
    )


def _solve_room_layout_heuristic(
    room: RoomGeometry,
    structure_hash: str,
    room_label: str | None = None,
    layout_revision: int = 0,
    openings: list | None = None,
    fixed_items: list[FurnitureItem] | None = None,
    kitchen_hint: tuple[float, float] | None = None,
    model_dimensions_by_slot: dict[str, FurnitureModelDimensions] | None = None,
    placement_evidence_by_slot: Mapping[str, PlacementEvidence] | None = None,
) -> FurnitureLayout:
    """求解单房间家具布局。确定性:同输入同输出(catalog 顺序 + 最长锚墙 + 固定扫描)。

    OPT2-2 约束:门洞前留 ≥0.8m 通道(家具不压门)、床头避窗、书桌朝窗、家具在多边形内
    (凹房正确);无解逐件降级(记 skipped 而非失败)。
    LI-2 钉住重排:fixed_items(用户拖定的家具,按 slot_id)位置/朝向不动并作障碍；
    全空间尺寸按当前目录自动升级，其余件绕开重排。
    旧 RULESET 9 语义组:电视柜与沙发同轴、茶几放沙发正前;会客区远离厨房，餐桌向
    厨房方向锚定(kitchen_hint=厨房质心世界坐标)、餐边柜就近餐桌;床头柜只放床侧，
    避免在卧室任意墙边形成孤立家具;无解回退通用策略。
    仅保留为迁移期对照实现，生产入口不会调用本函数。
    按名称特判而非扩 role:slot_id 含 role,保持稳定以兼容已保存的用户覆盖。
    """
    origin_x = min(p.x for p in room.polygon)
    origin_y = min(p.y for p in room.polygon)
    polygon = [(p.x - origin_x, p.y - origin_y) for p in room.polygon]
    room_box = _bbox(polygon)
    centroid = _centroid(polygon)
    room_key, area_m2 = _layout_room_context(room, room_label)
    catalog = _catalog_for_room(room_key, area_m2)
    area_scale = _adaptive_area_scale(room_key, area_m2)
    current_fixed_items = _resize_fixed_items_to_current_catalog(
        list(fixed_items or []),
        room_key,
        area_m2,
        polygon,
        model_dimensions_by_slot,
    )
    current_fixed_items = [
        _resolve_layout_item_placement(
            item,
            room_id=room.id,
            placement_evidence_by_slot=placement_evidence_by_slot,
        )
        for item in current_fixed_items
    ]
    fixed_by_slot = {item.slot_id: item for item in current_fixed_items}

    # 墙段从最长(锚墙)起顺序排列——确定性布局的基准
    n = len(polygon)
    walls = [(polygon[i], polygon[(i + 1) % n]) for i in range(n)]
    anchor = max(range(n), key=lambda i: (math.dist(walls[i][0], walls[i][1]), -i))
    ordered = list(range(anchor, n)) + list(range(anchor))

    # OPT2-2:开口关联墙(窗墙标签供床/桌偏好)+ 门通道作为初始障碍(家具绕开)
    wall_window = [False] * n
    door_obstacles: list[tuple[float, float, float, float]] = []
    for op in _localize_openings(openings or [], origin_x, origin_y):
        wall_i = _nearest_wall(op["mid"], walls)
        if wall_i is None:
            continue
        if op["kind"] == "window":
            wall_window[wall_i] = True
        else:
            door_obstacles.append(_door_passage_aabb(op, walls[wall_i], centroid))

    # 所有用户钉住件从求解开始即作为障碍；不能依赖 catalog 遍历顺序再逐件加入。
    placed: list[tuple[float, float, float, float]] = [
        *door_obstacles,
        *[
            _item_aabb(
                item.x_mm,
                item.y_mm,
                item.width_mm,
                item.depth_mm,
                item.orientation_deg,
            )
            for item in fixed_by_slot.values()
        ],
    ]
    items: list[FurnitureItem] = []
    skipped: list[str] = []
    role_index: dict[str, int] = {}
    sofa_ref: FurnitureItem | None = None  # 客厅组锚:电视柜/茶几跟随
    table_ref: FurnitureItem | None = None  # 餐厅组锚:餐边柜跟随
    bed_ref: FurnitureItem | None = None  # 卧室组锚:床头柜必须贴床侧
    local_kitchen = (
        (kitchen_hint[0] - origin_x, kitchen_hint[1] - origin_y)
        if kitchen_hint is not None
        else None
    )
    living_anchor = (
        _living_zone_anchor(centroid, local_kitchen, room_box) if room_key == "客厅" else None
    )

    for name, role in catalog:
        category_code = _category_code_for_name(name)
        idx = role_index.get(role, 0)
        role_index[role] = idx + 1
        slot_id = f"{room.id}:{role}:{idx}"
        # LI-2:该槽位被用户钉住 → 位置/朝向不动 + 作障碍(仍作语义锚)；
        # 宽/深/高已在循环前按当前空间目录刷新，不让旧保存尺寸冻结自动缩放。
        pinned = fixed_by_slot.get(slot_id)
        if pinned is not None:
            items.append(pinned)
            if category_code == "sofa":
                sofa_ref = pinned
            elif category_code == "dining_table":
                table_ref = pinned
            elif category_code in {"bed", "children_bed"}:
                bed_ref = pinned
            continue

        # RULESET 9 语义组摆位；绑定模型比例与目录目标共同生成等比回退候选。
        placement = None
        selected_dimensions: tuple[int, int, int] | None = None
        for width, depth, height in _dimension_candidates(
            name,
            room_key,
            area_m2,
            area_scale=area_scale,
            model_dimensions=(model_dimensions_by_slot or {}).get(slot_id),
        ):
            item_width, item_depth, item_height = width, depth, height
            if category_code == "nightstand":
                # 床头柜不是独立墙柜：床不存在或两侧均无合法位置时继续尝试更小候选，
                # 最终记为 skipped，不能退化到房间另一端的任意墙边。
                if bed_ref is None:
                    continue
                placement = _place_beside_bed(
                    width,
                    depth,
                    bed_ref,
                    polygon,
                    room_box,
                    placed,
                )
                if placement is None:
                    continue
            elif category_code == "tv_stand" and sofa_ref is not None:
                aligned = _place_tv_cabinet_aligned(
                    width, depth, sofa_ref, walls, centroid, polygon, room_box, placed
                )
                if aligned is not None:
                    cx, cy, orientation, aabb, item_width = aligned
                    placement = (cx, cy, orientation, aabb)
            elif category_code == "coffee_table" and sofa_ref is not None:
                placement = _place_front_of_sofa(width, depth, sofa_ref, polygon, room_box, placed)
            elif category_code == "dining_table" and local_kitchen is not None:
                placement = _place_biased_central(
                    width, depth, centroid, local_kitchen, polygon, room_box, placed
                )
            elif category_code == "sideboard" and table_ref is not None:
                near_order = _walls_near_point(ordered, walls, (table_ref.x_mm, table_ref.y_mm))
                placement = _place_wall(
                    width,
                    depth,
                    near_order,
                    walls,
                    centroid,
                    polygon,
                    room_box,
                    placed,
                    preferred_point=(table_ref.x_mm, table_ref.y_mm),
                )

            if placement is None:
                if role in _WALL_ROLES:
                    wall_order = _wall_preference(role, ordered, wall_window)
                    preferred_point = None
                    if category_code == "sofa" and living_anchor is not None:
                        wall_rank = {wi: pos for pos, wi in enumerate(wall_order)}
                        wall_order = sorted(
                            wall_order,
                            key=lambda wi: (
                                wall_window[wi],
                                _point_segment_distance(living_anchor, walls[wi][0], walls[wi][1]),
                                wall_rank[wi],
                            ),
                        )
                        preferred_point = living_anchor
                    elif category_code in {"bed", "children_bed"}:
                        # 床优先沿床头墙居中，为两侧床头柜保留连续位置；门洞或其它
                        # 障碍存在时 _place_wall 仍会从中心向两侧确定性扫描。
                        preferred_point = centroid
                    placement = _place_wall(
                        width,
                        depth,
                        wall_order,
                        walls,
                        centroid,
                        polygon,
                        room_box,
                        placed,
                        preferred_point=preferred_point,
                    )
                else:
                    placement = _place_central(width, depth, centroid, polygon, room_box, placed)
            if placement is not None:
                selected_dimensions = (item_width, item_depth, item_height)
                break
        if placement is None:
            skipped.append(name)
            continue
        assert selected_dimensions is not None
        item_width, item_depth, item_height = selected_dimensions
        cx, cy, orientation, aabb = placement
        placed.append(aabb)
        item = FurnitureItem(
            slot_id=slot_id,
            name=name,
            role=role,
            required_category=category_code,
            x_mm=cx,
            y_mm=cy,
            width_mm=item_width,
            depth_mm=item_depth,
            height_mm=item_height,
            orientation_deg=orientation,
        )
        item = _resolve_layout_item_placement(
            item,
            room_id=room.id,
            placement_evidence_by_slot=placement_evidence_by_slot,
        )
        items.append(item)
        if category_code == "sofa":
            sofa_ref = item
        elif category_code == "dining_table":
            table_ref = item
        elif category_code in {"bed", "children_bed"}:
            bed_ref = item

    items = _annotate_layout_items(items, room)
    return FurnitureLayout(
        room_id=room.id,
        items=items,
        structure_hash=structure_hash,
        origin_world_x=origin_x,
        origin_world_y=origin_y,
        layout_revision=layout_revision,
        skipped=skipped,
    )


_CP_CANDIDATE_STEP_MM = 150
_CP_MAX_CANDIDATES_PER_DIMENSION = 36
_CP_MAX_CANDIDATES_PER_SLOT = 144
_CP_MAX_ANCHOR_CANDIDATES = 64
_CP_MAX_DEPENDENT_CANDIDATES = 240
_CP_MAX_WALL_SAMPLE_POSITIONS = 257
_CP_MAX_CENTRAL_RADII = 160
_CP_MAX_CANDIDATE_OPERATIONS = 3_000_000
# 等比模型、墙体内表面与厨房邻近餐区会增加 Shapely 筛选开销。用户选择
# 生成质量优先，复杂客餐厅在共享 CI/生产负载下允许 45 秒，避免同一确定性
# 候选集仅因机器瞬时繁忙被误判超时；整户型仍受 105 秒总截止。
_CP_MAX_CANDIDATE_GENERATION_SECONDS = 45.0
_CP_AREA_EPSILON = 1e-6
_LIVING_DINING_MIN_ZONE_DISTANCE_MM = 2500.0
_TV_MIN_CENTER_DISTANCE_MM = 1800.0
# 沙发改为沿墙后，大客餐厅的对向电视墙可能超过 4.5 m；允许到 7 m，评分仍会优先
# 选择接近 3.2 m 的组合，因此只在空间跨度确实较大时使用远端墙。
_TV_MAX_CENTER_DISTANCE_MM = 7000.0
_DINING_CLEARANCE_MM = 700.0
_COMPACT_BED_WARDROBE_CLEARANCE_MM = 300.0
_DINING_USE_CLEARANCE_MM = 450.0
# 整套已包含椅子占地；仅向外保留使用空间，不推断内部座位或桌腿。
_DINING_SET_PERIMETER_CLEARANCE_MM = _DINING_USE_CLEARANCE_MM
_DINING_ROOT_CATEGORIES = frozenset({"dining_table", "dining_set"})
# 候选点与门区/房间边界来自不同的离散采样和供应商浮点坐标。使用净空理论上
# 恰好贴边时，旋转误差或约 1 mm 的采样差会把合法方案误判为越界/占门。这里只
# 收缩“使用净空”2 mm；家具实体、墙体和家具间碰撞仍按原始几何严格校验。
_USE_CLEARANCE_LINEAR_TOLERANCE_MM = 2.0
# 厨房邻近是餐区的主功能目标；靠墙只作为次级偏好。餐桌每靠近厨房 1 m
# 获得 100 万分，足以避免求解器为了多放一件补充家具把餐区交换到会客区远端。
_DINING_KITCHEN_PROXIMITY_SCORE_PER_MM = 1000
# 完整餐组的厨房邻近优先于额外餐边柜数量；不改变历史独立组的评分。
_DINING_SET_KITCHEN_PROXIMITY_SCORE_PER_MM = 4000
_DINING_WALL_PREFERENCE_SCORE = 700_000
_DINING_ZONE_SEARCH_RADIUS_MM = 2400
_DINING_MAX_NEARBY_WALLS = 4
_DINING_SIDEBOARD_TARGET_GAP_MM = 900.0
_DINING_SIDEBOARD_MAX_GAP_MM = 1200.0
_DINING_SIDEBOARD_MIN_FACING_COSINE = 0.5
_DINING_SIDEBOARD_MIN_LATERAL_OVERLAP_RATIO = 0.60
_DINING_SIDEBOARD_GAP_SCORE_PER_MM = 800
_DINING_SIDEBOARD_ALIGNMENT_SCORE = 1_000_000
_DINING_TABLE_STANDARD_MIN_AREA_M2 = 20.0
# 餐边柜不是沙发边几：即使两者实体不碰撞，也必须留出独立的端部缓冲，避免求解器
# 把餐边柜塞进沙发扶手与墙角之间的零碎墙段。450 mm 可形成明确的功能分隔，
# 同时避免紧凑客餐厅为了强行满足更大间距而缩小主沙发。
_SOFA_SIDEBOARD_MIN_CLEARANCE_MM = 450.0
# 餐边柜和电视柜即使沿同一面墙均能放下，也不能拼成连续柜组；至少留出一段
# 清晰的功能分界，避免餐区收纳继续沿电视墙寻找局部最优解。
_TV_SIDEBOARD_MIN_CLEARANCE_MM = 600.0
_TV_SIDEBOARD_BOUNDARY_MIN_AREA_M2 = 20.0
_SIDEBOARD_FRONT_CLEARANCE_MM = 600.0
_WARDROBE_FRONT_CLEARANCE_MM = 500.0
_COMPACT_WARDROBE_FRONT_CLEARANCE_MM = 300.0
_COMPACT_BEDROOM_MAX_AREA_M2 = 7.5
_KITCHEN_FRONT_CLEARANCE_MM = 400.0
_BATH_FRONT_CLEARANCE_MM = 650.0
# 只为高于窗台的家具保留窗前近墙带；窗下低柜、桌面仍可使用这段墙面。
_WINDOW_FRONT_CLEARANCE_MM = 300.0
_COMPACT_WET_ROOM_MAX_AREA_M2 = {
    "厨房": 5.0,
    "卫生间": 4.5,
}
# 狭长厨卫即使总面积不小，门口仍必然与设备前操作区共用同一条通道。
# 仅按面积判定会把 1.8 m × 4 m 这类常见一字型厨房误判为宽敞空间，
# 导致所有核心厨具候选被门区净空排除。这里只允许“操作净空”共享，
# 家具实体仍由 base_obstacles 严格禁止进入门区。
_COMPACT_WET_ROOM_MAX_MINIMUM_SPAN_MM = {
    "厨房": 2200.0,
    "卫生间": 2000.0,
}
_SHARED_CIRCULATION_SCORE_PENALTY = 900_000
_KITCHEN_MAX_CLUSTER_DISTANCE_MM = 1300.0
_KITCHEN_MIN_SINK_STOVE_DISTANCE_MM = 450.0


@dataclass(frozen=True)
class _LayoutSlot:
    order: int
    slot_id: str
    name: str
    required_category: str | None
    role: str
    dimensions: tuple[tuple[int, int, int], ...]
    supplemental: bool
    required: bool
    zone: str
    sofa_geometry: SofaGeometry | None = None


@dataclass(frozen=True)
class _CandidateDraft:
    item: FurnitureItem
    footprint: BaseGeometry
    score: int
    requires_candidate_id: str | None = None
    wall_aligned: bool = False
    placement_evidence: PlacementEvidence | None = None
    dining_members: tuple[FurnitureItem, ...] = ()
    dining_clearance: BaseGeometry | None = None
    rear_clearance: BaseGeometry | None = None


@dataclass(frozen=True)
class _PlacementCandidate:
    option: CpSatPlacementCandidate
    item: FurnitureItem
    footprint: BaseGeometry
    use_clearance: BaseGeometry | None
    bounds: tuple[float, float, float, float]
    dining_members: tuple[FurnitureItem, ...] = ()
    free_standing_sofa: bool = False


@dataclass(frozen=True)
class _AnchorChoice:
    item: FurnitureItem
    footprint: BaseGeometry
    candidate_id: str | None


def _minimum_oriented_span_mm(room_geometry: BaseGeometry) -> float:
    """返回房间最小旋转外接矩形的短边，避免旋转户型被轴对齐 bbox 放大。"""

    hull = room_geometry.convex_hull
    if hull.is_empty or not hasattr(hull, "exterior"):
        return 0.0
    coordinates = list(hull.exterior.coords)[:-1]
    if len(coordinates) < 3:
        return 0.0
    best: tuple[float, float] | None = None
    for first, second in zip(
        coordinates,
        [*coordinates[1:], coordinates[0]],
        strict=True,
    ):
        edge_length = math.dist(first, second)
        if edge_length <= _CP_AREA_EPSILON:
            continue
        tx = (second[0] - first[0]) / edge_length
        ty = (second[1] - first[1]) / edge_length
        nx, ny = -ty, tx
        tangent_projections = [x * tx + y * ty for x, y in coordinates]
        normal_projections = [x * nx + y * ny for x, y in coordinates]
        tangent_span = max(tangent_projections) - min(tangent_projections)
        normal_span = max(normal_projections) - min(normal_projections)
        candidate = (tangent_span * normal_span, min(tangent_span, normal_span))
        if best is None or candidate < best:
            best = candidate
    return 0.0 if best is None else best[1]


def _shares_wet_room_circulation(
    room_key: str,
    area_m2: float,
    room_geometry: BaseGeometry,
) -> bool:
    """紧凑或狭长厨卫可分时共用门口通道与设备操作净空。"""

    maximum_area = _COMPACT_WET_ROOM_MAX_AREA_M2.get(room_key)
    maximum_span = _COMPACT_WET_ROOM_MAX_MINIMUM_SPAN_MM.get(room_key)
    if maximum_area is None or maximum_span is None:
        return False
    return area_m2 <= maximum_area or _minimum_oriented_span_mm(room_geometry) <= maximum_span


@dataclass
class _CandidateGenerationBudget:
    """候选生成的确定性操作上限、线程 CPU 兜底与请求墙钟截止。"""

    room_id: str
    cpu_deadline: float
    remaining_operations: int
    wall_deadline: float | None = None
    operations_since_clock_check: int = 0
    obstacle_bounds_cache: dict[
        int,
        tuple[BaseGeometry, tuple[float, float, float, float]],
    ] = field(default_factory=dict, repr=False)

    def consume(self, operations: int = 1) -> None:
        self.remaining_operations -= operations
        self.operations_since_clock_check += operations
        if self.remaining_operations < 0:
            self._raise_timeout()
        if self.operations_since_clock_check >= 256:
            self.operations_since_clock_check = 0
            self.ensure_not_expired()

    def ensure_not_expired(self) -> None:
        # thread_time 只计算当前求解线程真正占用的 CPU，CI worker 或生产线程被
        # 调度器暂停时不会误耗尽候选生成预算。生产入口另传 wall_deadline，继续
        # 保证整次请求不会越过反向代理的墙钟时限。
        if time.thread_time() >= self.cpu_deadline:
            self._raise_timeout()
        if self.wall_deadline is not None and time.monotonic() >= self.wall_deadline:
            self._raise_timeout()

    def obstacle_bounds(
        self,
        obstacle: BaseGeometry,
    ) -> tuple[float, float, float, float]:
        """缓存求解期间不可变障碍物的包围盒，避免每个候选重复跨 C 边界读取。"""

        cache_key = id(obstacle)
        cached = self.obstacle_bounds_cache.get(cache_key)
        if cached is None or cached[0] is not obstacle:
            cached = (obstacle, obstacle.bounds)
            self.obstacle_bounds_cache[cache_key] = cached
        return cached[1]

    def _raise_timeout(self) -> None:
        raise LayoutSolverError(
            "LAYOUT_SOLVER_TIMEOUT",
            "家具布局候选生成超时，请稍后重试",
            room_id=self.room_id,
            retryable=True,
        )


def _new_candidate_generation_budget(
    room_id: str,
    deadline_monotonic: float | None = None,
) -> _CandidateGenerationBudget:
    budget = _CandidateGenerationBudget(
        room_id=room_id,
        cpu_deadline=time.thread_time() + _CP_MAX_CANDIDATE_GENERATION_SECONDS,
        remaining_operations=_CP_MAX_CANDIDATE_OPERATIONS,
        wall_deadline=deadline_monotonic,
    )
    budget.ensure_not_expired()
    return budget


def _remaining_cp_sat_seconds(
    room_id: str,
    deadline_monotonic: float | None,
) -> float:
    if deadline_monotonic is None:
        return DEFAULT_SOLVE_TIMEOUT_SECONDS
    remaining = deadline_monotonic - time.monotonic()
    if remaining <= 0:
        raise LayoutSolverError(
            "LAYOUT_SOLVER_TIMEOUT",
            "整套户型的家具布局计算超时，请稍后重试",
            room_id=room_id,
            retryable=True,
        )
    return min(DEFAULT_SOLVE_TIMEOUT_SECONDS, remaining)


def _solve_room_layout_cp_sat(
    room: RoomGeometry,
    structure_hash: str,
    room_label: str | None = None,
    layout_revision: int = 0,
    openings: list | None = None,
    structural_walls: list | None = None,
    structural_elements: list | None = None,
    fixed_items: list[FurnitureItem] | None = None,
    kitchen_hint: tuple[float, float] | None = None,
    model_dimensions_by_slot: dict[str, FurnitureModelDimensions] | None = None,
    deadline_monotonic: float | None = None,
    placement_evidence_by_slot: Mapping[str, PlacementEvidence] | None = None,
    device_generation_by_slot: Mapping[str, DeviceGenerationInput] | None = None,
    dining_generation_by_slot: "Mapping[str, DiningGenerationInput] | None" = None,
    supplemental_generation_by_slot: Mapping[str, SupplementalFurnitureInput] | None = None,
    sofa_geometry_by_slot: Mapping[str, SofaGeometry] | None = None,
) -> FurnitureLayout:
    """Shapely 生成合法候选，CP-SAT 在全房间候选中选择总体最优组合。"""

    if len(room.polygon) < 3:
        raise LayoutSolverError(
            "LAYOUT_GEOMETRY_INVALID",
            "空间边界不完整，无法生成家具布局",
            room_id=room.id,
        )

    origin_x = min(point.x for point in room.polygon)
    origin_y = min(point.y for point in room.polygon)
    polygon = [(point.x - origin_x, point.y - origin_y) for point in room.polygon]
    room_geometry = Polygon(polygon)
    if not room_geometry.is_valid or room_geometry.area <= _CP_AREA_EPSILON:
        raise LayoutSolverError(
            "LAYOUT_GEOMETRY_INVALID",
            "空间边界存在自交或面积无效，无法生成家具布局",
            room_id=room.id,
        )

    room_box = _bbox(polygon)
    geometry_centroid = room_geometry.centroid
    if not room_geometry.covers(geometry_centroid):
        geometry_centroid = room_geometry.representative_point()
    centroid = (geometry_centroid.x, geometry_centroid.y)
    room_key, area_m2 = _layout_room_context(room, room_label)
    shared_wet_room_circulation = _shares_wet_room_circulation(
        room_key,
        area_m2,
        room_geometry,
    )
    catalog = _catalog_for_room(room_key, area_m2)
    area_scale = _adaptive_area_scale(room_key, area_m2)
    slots = _build_layout_slots(
        room,
        room_key,
        area_m2,
        area_scale,
        catalog,
        model_dimensions_by_slot or {},
    )
    shapes = dict(sofa_geometry_by_slot or {})
    for slot in slots:
        if slot.slot_id in shapes:
            if slot.required_category != "sofa":
                raise ValueError("沙发形状不能用于其他类别")
    slots = [replace(
        slot, sofa_geometry=shapes[slot.slot_id],
        dimensions=((math.ceil(shapes[slot.slot_id].width_mm),
                     math.ceil(shapes[slot.slot_id].depth_mm),
                     math.ceil(shapes[slot.slot_id].height_mm)),),
    ) if slot.slot_id in shapes else slot for slot in slots]
    supplemental = dict(supplemental_generation_by_slot or {})
    for slot_id, value in sorted(supplemental.items()):
        if slot_id != value.slot_id(room.id) or any(s.slot_id == slot_id for s in slots):
            raise LayoutSolverError(
                "LAYOUT_SUPPLEMENTAL_INVALID", "可选物品槽位无效", room_id=room.id
            )
        slots.append(
            _LayoutSlot(
                order=len(slots),
                slot_id=slot_id,
                name=registry_category(value.category_code).label,
                required_category=value.category_code,
                role=SUPPLEMENTAL_ROLES[value.category_code],
                dimensions=((value.width_mm, value.depth_mm, value.height_mm),),
                supplemental=True,
                required=False,
                zone=_slot_zone(room_key, "", value.category_code),
            )
        )
    if any(
        i.slot_id.startswith(f"{room.id}:optional:") and i.slot_id not in supplemental
        for i in fixed_items or []
    ):
        raise LayoutSolverError(
            "LAYOUT_SUPPLEMENTAL_UNRESOLVED", "固定可选物品缺少生成输入", room_id=room.id
        )
    dining = dict(dining_generation_by_slot or {})
    original_slots = {slot.slot_id: slot for slot in slots}
    for slot_id, descriptor in dining.items():
        original = original_slots.get(slot_id)
        if original is None or original.required_category != "dining_table":
            raise LayoutSolverError(
                "LAYOUT_DINING_UNRESOLVED",
                "餐组输入引用未知餐桌槽位",
                room_id=room.id,
            )
        slots = [slot for slot in slots if slot.slot_id != slot_id]
        if descriptor.mode == "unavailable":
            if any(item.slot_id == slot_id for item in fixed_items or []):
                raise LayoutSolverError(
                    "LAYOUT_DINING_UNRESOLVED",
                    "固定餐组的模型或审核资料已不可用",
                    room_id=room.id,
                )
            continue
        slots.append(
            replace(
                original,
                dimensions=(descriptor.table_dimensions,),
                required_category="dining_set"
                if descriptor.mode == "complete_set"
                else "dining_table",
                name="餐桌椅组合" if descriptor.mode == "complete_set" else "餐桌",
                zone="dining",
            )
        )
    slots.sort(key=lambda slot: slot.order)
    devices = dict(device_generation_by_slot or {})
    for slot_id, device in sorted(devices.items()):
        evidence = (placement_evidence_by_slot or {}).get(slot_id)
        if (
            slot_id != device.slot_id(room.id)
            or evidence is None
            or not evidence.installation_confirmed
        ):
            raise LayoutSolverError(
                "LAYOUT_PLACEMENT_UNRESOLVED",
                "设备槽位缺少明确安装输入",
                room_id=room.id,
            )
        original = next((slot for slot in slots if slot.slot_id == slot_id), None)
        if device.source_slot_id is None and any(
            slot.required_category == device.category_code for slot in slots
        ):
            raise LayoutSolverError(
                "LAYOUT_PLACEMENT_UNRESOLVED",
                "device_duplicate_request: 应复用既有类别槽位",
                room_id=room.id,
            )
        if device.source_slot_id is not None and (
            original is None or original.required_category != device.category_code
        ):
            raise LayoutSolverError(
                "LAYOUT_PLACEMENT_UNRESOLVED",
                "设备输入与既有目录槽位不匹配",
                room_id=room.id,
            )
        role = (
            "fixture"
            if evidence.mounting_mode == "wall"
            else "central"
            if evidence.mounting_mode in {"tabletop", "ceiling"}
            else original.role
            if original
            else "central"
            if device.category_code == "floor_lamp"
            else "fixture"
        )
        slots = [slot for slot in slots if slot.slot_id != slot_id]
        slots.append(
            _LayoutSlot(
                order=original.order if original else len(slots),
                slot_id=slot_id,
                name=registry_category(device.category_code).label,
                required_category=device.category_code,
                role=role,
                dimensions=((device.width_mm, device.depth_mm, device.height_mm),),
                supplemental=True,
                required=True,
                zone="general",
            )
        )
    if devices:
        ordered, pending = [], {slot.slot_id: slot for slot in sorted(slots, key=lambda s: s.order)}
        while pending:
            eligible = [
                slot
                for slot in pending.values()
                if (
                    (placement_evidence_by_slot or {}).get(slot.slot_id) is None
                    or (placement_evidence_by_slot[slot.slot_id].support_slot_id not in pending)
                )
            ]
            if not eligible:
                raise LayoutSolverError(
                    "LAYOUT_PLACEMENT_UNRESOLVED",
                    "support_dependency_cycle: 安装支撑存在循环",
                    room_id=room.id,
                )
            for slot in eligible:
                ordered.append(slot)
                del pending[slot.slot_id]
        slots = ordered
    slots_by_id = {slot.slot_id: slot for slot in slots}
    canonical_fixed_items = [
        replace(
            item,
            name=slots_by_id[item.slot_id].name,
            role=slots_by_id[item.slot_id].role,
        )
        for item in fixed_items or []
        if item.slot_id in slots_by_id
    ]

    source_wall_segments = _localize_wall_segments(
        structural_walls or [],
        origin_x,
        origin_y,
    )
    wall_vertices = _collapse_collinear_wall_vertices(polygon)
    wall_count = len(wall_vertices)
    walls = [
        (wall_vertices[index], wall_vertices[(index + 1) % wall_count])
        for index in range(wall_count)
    ]
    anchor_wall = max(
        range(wall_count),
        key=lambda index: (math.dist(walls[index][0], walls[index][1]), -index),
    )
    ordered_walls = list(range(anchor_wall, wall_count)) + list(range(anchor_wall))
    wall_surface_insets = _wall_surface_insets(
        walls,
        source_wall_segments,
        centroid,
        room_geometry,
    )
    wall_body_geometries = _interior_wall_body_geometries(
        walls,
        wall_surface_insets,
        centroid,
        room_geometry,
        source_wall_segments,
    )
    structural_geometries = _structural_floor_obstacle_geometries(
        structural_elements or [],
        origin_x,
        origin_y,
        room_geometry,
        room.id,
    )
    resized_fixed_items = _resize_fixed_items_to_current_catalog(
        [
            item
            for item in canonical_fixed_items
            if item.slot_id not in devices
            and item.slot_id not in dining
            and item.slot_id not in supplemental
        ],
        room_key,
        area_m2,
        polygon,
        model_dimensions_by_slot,
        forbidden_geometries=[*wall_body_geometries, *structural_geometries],
    )
    resized_fixed_items.extend(
        replace(
            item,
            width_mm=supplemental[item.slot_id].width_mm,
            depth_mm=supplemental[item.slot_id].depth_mm,
            height_mm=supplemental[item.slot_id].height_mm,
        )
        for item in canonical_fixed_items
        if item.slot_id in supplemental
    )
    resized_fixed_items.extend(
        replace(
            item,
            width_mm=devices[item.slot_id].width_mm,
            depth_mm=devices[item.slot_id].depth_mm,
            height_mm=devices[item.slot_id].height_mm,
        )
        for item in canonical_fixed_items
        if item.slot_id in devices
    )
    resized_fixed_items.extend(
        replace(
            item,
            width_mm=dining[item.slot_id].table_dimensions[0],
            depth_mm=dining[item.slot_id].table_dimensions[1],
            height_mm=dining[item.slot_id].table_dimensions[2],
            required_category=slots_by_id[item.slot_id].required_category,
            group_id=dining_group_id(room.id, item.slot_id),
            parent_slot_id=None,
            seat_index=None,
            dining_rule_version="dining-group-v1",
        )
        for item in canonical_fixed_items
        if item.slot_id in dining
    )
    fixed_input = {item.slot_id: item for item in resized_fixed_items}
    resolved_fixed = {}
    for slot in slots:
        if slot.slot_id not in fixed_input:
            continue
        item = replace(fixed_input[slot.slot_id], sofa_geometry=slot.sofa_geometry)
        if slot.sofa_geometry is not None:
            item = replace(item, width_mm=slot.dimensions[0][0],
                           depth_mm=slot.dimensions[0][1], height_mm=slot.dimensions[0][2])
        facts = (placement_evidence_by_slot or {}).get(slot.slot_id)
        if facts and facts.mounting_mode == "tabletop":
            support = resolved_fixed.get(facts.support_slot_id)
            if support is None:
                raise LayoutSolverError(
                    "LAYOUT_PLACEMENT_UNRESOLVED",
                    "固定台面设备必须同时固定已审核支撑",
                    room_id=room.id,
                )
            facts = replace(facts, support_top_elevation_mm=vertical_interval_mm(support)[1])
        resolved_fixed[slot.slot_id] = _resolve_layout_item_placement(
            item,
            room_id=room.id,
            placement_evidence_by_slot={slot.slot_id: facts} if facts else None,
        )
    resized_fixed_items = list(resolved_fixed.values())
    fixed_by_slot = {item.slot_id: item for item in resized_fixed_items}
    wall_window = [False] * wall_count
    door_geometries: list[BaseGeometry] = []
    door_midpoints: list[tuple[float, float]] = []
    window_obstacles: list[tuple[BaseGeometry, float]] = []
    room_openings = openings_for_room(room, openings or [])
    for opening in _localize_openings(room_openings, origin_x, origin_y):
        wall_index = _nearest_wall(opening["mid"], walls)
        if wall_index is None:
            continue
        if opening["kind"] == "window":
            wall_window[wall_index] = True
            window_obstacles.append(
                _window_obstacle_geometry(
                    opening,
                    walls[wall_index],
                    wall_surface_insets[wall_index],
                    centroid,
                    room_geometry,
                )
            )
            continue
        door_midpoints.append(opening["mid"])
        door_geometries.append(
            _door_clearance_geometry(
                opening,
                walls[wall_index],
                centroid,
                room_geometry,
            )
        )

    bedroom_entry_geometries = _bedroom_entry_turn_geometries(
        room_key,
        room_geometry,
        door_geometries,
    )

    generation_budget = _new_candidate_generation_budget(room.id, deadline_monotonic)
    fixed_geometries = {slot_id: _item_polygon(item) for slot_id, item in fixed_by_slot.items()}
    fixed_dining_members: dict[str, tuple[FurnitureItem, ...]] = {}
    fixed_dining_clearances: list[BaseGeometry] = []
    for slot_id, descriptor in dining.items():
        table = fixed_by_slot.get(slot_id)
        if table is None:
            continue
        obstacles = [
            *wall_body_geometries,
            *structural_geometries,
            *door_geometries,
            *bedroom_entry_geometries,
            *(geometry for key, geometry in fixed_geometries.items() if key != slot_id),
        ]
        drafts = _dining_candidate_drafts(
            [_CandidateDraft(table, _item_polygon(table), 1)],
            descriptor,
            room.id,
            room_geometry,
            obstacles,
            window_obstacles,
            generation_budget,
        )
        expected = {
            item.slot_id: item for item in fixed_items or [] if item.parent_slot_id == slot_id
        }
        if expected:
            drafts = [
                draft
                for draft in drafts
                if (
                    {member.slot_id for member in draft.dining_members} == expected.keys()
                    and all(
                        math.dist(
                            (member.x_mm, member.y_mm),
                            (expected[member.slot_id].x_mm, expected[member.slot_id].y_mm),
                        )
                        <= 0.15
                        and abs(
                            (
                                member.orientation_deg
                                - expected[member.slot_id].orientation_deg
                                + 180
                            )
                            % 360
                            - 180
                        )
                        <= 0.15
                        and member.group_id == expected[member.slot_id].group_id
                        and member.seat_index == expected[member.slot_id].seat_index
                        for member in draft.dining_members
                    )
                )
            ]
        if not drafts:
            raise LayoutSolverError(
                "LAYOUT_DINING_UNRESOLVED",
                "固定餐组不满足座位、拉椅净空或成员关系，请重新确认",
                room_id=room.id,
            )
        chosen = drafts[0]
        fixed_dining_members[slot_id] = chosen.dining_members
        fixed_geometries[slot_id] = chosen.footprint
        if chosen.dining_clearance is not None:
            fixed_dining_clearances.append(chosen.dining_clearance)
    known_fixed_chairs = {
        member.slot_id for members in fixed_dining_members.values() for member in members
    }
    if any(
        item.parent_slot_id is not None and item.slot_id not in known_fixed_chairs
        for item in fixed_items or []
    ):
        raise LayoutSolverError(
            "LAYOUT_DINING_UNRESOLVED",
            "固定餐椅缺少匹配餐组",
            room_id=room.id,
        )
    _validate_fixed_item_geometry(
        room.id,
        room_geometry,
        fixed_by_slot,
        fixed_geometries,
        wall_body_geometries,
        structural_geometries,
    )
    fixed_sideboard = next(
        (item for item in fixed_by_slot.values() if _category_is(item, "sideboard")),
        None,
    )
    fixed_use_clearances = [
        clearance
        for slot_id, item in fixed_by_slot.items()
        if (
            clearance := _item_use_clearance(
                item,
                fixed_geometries[slot_id],
                room_geometry=room_geometry,
                room_key=room_key,
                area_m2=area_m2,
            )
        )
        is not None
    ]
    fixed_use_clearances.extend(fixed_dining_clearances)
    for slot_id, item in fixed_by_slot.items():
        if _category_is(item, "dining_set") and any(
            _sofa_dining_pair_is_too_close(item, other, room_key=room_key)
            for other in fixed_by_slot.values() if other.slot_id != slot_id
        ):
            raise LayoutSolverError(
                "LAYOUT_DINING_UNRESOLVED", "固定餐组侵入会客区，请调整后重试", room_id=room.id,
            )
        if not _category_is(item, "desk"):
            continue
        clearance = _item_use_clearance(item, fixed_geometries[slot_id])
        validation_clearance = _use_clearance_for_validation(clearance)
        if not room_geometry.covers(validation_clearance) or any(
            _has_area_overlap(validation_clearance, other)
            for other in [
                *wall_body_geometries,
                *structural_geometries,
                *door_geometries,
                *(g for key, g in fixed_geometries.items() if key != slot_id),
            ]
        ):
            raise LayoutSolverError(
                "LAYOUT_GEOMETRY_VALIDATION_FAILED", "书桌固定摆位缺少必要使用净空", room_id=room.id
            )
    base_obstacles = [
        *wall_body_geometries,
        *structural_geometries,
        *door_geometries,
        *bedroom_entry_geometries,
        *(g for key, g in fixed_geometries.items() if not is_floor_covering(fixed_by_slot[key])),
        *fixed_use_clearances,
    ]
    use_clearance_obstacles = [
        *wall_body_geometries,
        *structural_geometries,
        *([] if shared_wet_room_circulation else door_geometries),
        *bedroom_entry_geometries,
        *(g for key, g in fixed_geometries.items() if not is_floor_covering(fixed_by_slot[key])),
    ]
    shared_circulation_obstacles = door_geometries if shared_wet_room_circulation else []
    local_kitchen = (
        (kitchen_hint[0] - origin_x, kitchen_hint[1] - origin_y)
        if kitchen_hint is not None
        else None
    )
    living_anchor = (
        _living_zone_anchor(centroid, local_kitchen, room_box)
        if room_key in {"客厅", "客餐厅"}
        else None
    )
    candidates_by_slot: dict[str, list[_PlacementCandidate]] = {}
    ordinary_obstacles = base_obstacles
    for slot in slots:
        if slot.slot_id in fixed_by_slot:
            candidates_by_slot[slot.slot_id] = []
            continue

        facts = (placement_evidence_by_slot or {}).get(slot.slot_id)
        probe = _new_candidate_item(slot, slot.dimensions[0], 0, 0, 0)
        base_obstacles = [
            *ordinary_obstacles,
            *(g for key, g in fixed_geometries.items()
              if is_floor_covering(fixed_by_slot[key])
              and _items_have_forbidden_collision(probe, fixed_by_slot[key])),
        ]
        if slot.required_category == "kitchen_wall_cabinet" and facts:
            probe = _resolve_layout_item_placement(
                _new_candidate_item(slot, slot.dimensions[0], 0, 0, 0),
                room_id=room.id, placement_evidence_by_slot={slot.slot_id: facts},
            )
            base_obstacles = [
                *wall_body_geometries, *structural_geometries, *door_geometries,
                *(g for key, g in fixed_geometries.items()
                  if _items_have_forbidden_collision(probe, fixed_by_slot[key])),
            ]
        if slot.slot_id in devices and facts and facts.mounting_mode == "tabletop":
            drafts = _tabletop_device_drafts(
                slot,
                facts,
                fixed_by_slot,
                candidates_by_slot,
                room_geometry,
                base_obstacles,
                generation_budget,
                room.id,
            )
            drafts = [
                draft
                for draft in drafts
                if not _item_blocks_window(draft.item, draft.footprint, window_obstacles)
            ]
            drafts = _filter_drafts_by_use_clearance(
                drafts,
                room_geometry,
                [
                    obstacle
                    for obstacle in use_clearance_obstacles
                    if obstacle is not fixed_geometries.get(facts.support_slot_id)
                ],
                generation_budget,
                room_key=room_key,
                area_m2=area_m2,
            )
            candidates_by_slot[slot.slot_id] = _finalize_slot_candidates(
                slot,
                drafts,
                room_key=room_key,
                area_m2=area_m2,
                room_id=room.id,
                placement_evidence_by_slot=placement_evidence_by_slot,
            )
            continue

        anchors = _dependent_anchor_choices(
            slot,
            slots,
            fixed_by_slot,
            fixed_geometries,
            candidates_by_slot,
        )
        if slot.required_category in {"nightstand", "tv_stand", "coffee_table", "sideboard"} or (
            slot.required_category == "chair" and slot.zone == "living"
        ):
            drafts = _dependent_candidate_drafts(
                slot,
                anchors,
                walls,
                wall_surface_insets,
                ordered_walls,
                wall_window,
                centroid,
                room_geometry,
                base_obstacles,
                generation_budget,
            )
        elif slot.required_category in _DINING_ROOT_CATEGORIES:
            preferred_point = _central_layout_anchor(
                centroid,
                local_kitchen,
                room_box,
            )
            dining_wall_point = local_kitchen or preferred_point
            dining_wall_order = sorted(
                ordered_walls,
                key=lambda wall_index: _point_segment_distance(
                    dining_wall_point,
                    walls[wall_index][0],
                    walls[wall_index][1],
                ),
            )[:_DINING_MAX_NEARBY_WALLS]
            wall_drafts = _wall_candidate_drafts(
                slot,
                walls,
                dining_wall_order,
                wall_window,
                centroid,
                room_geometry,
                base_obstacles,
                generation_budget,
                preferred_point=preferred_point,
                entrance_points=door_midpoints,
                wall_surface_insets=wall_surface_insets,
                proximity_point=local_kitchen,
            )
            central_drafts = (
                _central_candidate_drafts(
                    slot,
                    walls,
                    centroid,
                    preferred_point,
                    room_geometry,
                    base_obstacles,
                    generation_budget,
                    proximity_point=local_kitchen,
                    maximum_radius_mm=_DINING_ZONE_SEARCH_RADIUS_MM,
                )
                if local_kitchen is not None or slot.slot_id in dining
                else []
            )
            if slot.required_category == "dining_set" and not wall_drafts and not central_drafts:
                # 厨房邻近区域可能被多处门洞占满；在同一有界采样预算下扩大搜索，
                # 不因局部餐区无候选而遗漏房间其余合法位置，也不降低净空。
                central_drafts = _dining_set_grid_drafts(
                    slot, walls, centroid, centroid, room_geometry, base_obstacles,
                    generation_budget, proximity_point=local_kitchen,
                )
            drafts = _score_dining_zone_drafts(
                [*wall_drafts, *central_drafts],
                local_kitchen,
                fixed_sideboard=fixed_sideboard,
            )
        elif slot.role in _WALL_ROLES:
            if slot.required_category == "sofa":
                preferred_point = living_anchor or centroid
            else:
                preferred_point = centroid
            drafts = _wall_candidate_drafts(
                slot,
                walls,
                ordered_walls,
                wall_window,
                centroid,
                room_geometry,
                base_obstacles,
                generation_budget,
                preferred_point=preferred_point,
                entrance_points=door_midpoints,
                wall_surface_insets=wall_surface_insets,
            )
        else:
            central_anchor = _central_layout_anchor(
                centroid,
                None,
                room_box,
            )
            drafts = _central_candidate_drafts(
                slot,
                walls,
                centroid,
                central_anchor,
                room_geometry,
                ([*wall_body_geometries, *structural_geometries, *door_geometries,
                  *(g for key, g in fixed_geometries.items()
                    if _category_code_for_item(fixed_by_slot[key]) not in {
                        "sofa", "chair", "armchair", "lounge_chair", "coffee_table", "side_table",
                    })] if slot.required_category == "rug" else base_obstacles),
                generation_budget,
            )
        if slot.slot_id in dining:
            drafts = [
                replace(
                    draft,
                    item=replace(
                        draft.item,
                        group_id=dining_group_id(room.id, slot.slot_id),
                        dining_rule_version="dining-group-v1",
                    ),
                )
                for draft in drafts
            ]
        drafts = [
            draft
            for draft in drafts
            if not _item_blocks_window(draft.item, draft.footprint, window_obstacles)
        ]
        drafts = _filter_drafts_by_use_clearance(
            drafts,
            room_geometry,
            use_clearance_obstacles,
            generation_budget,
            room_key=room_key,
            area_m2=area_m2,
            shared_circulation_obstacles=shared_circulation_obstacles,
        )
        drafts = _filter_drafts_by_fixed_living_composition(
            drafts,
            fixed_by_slot,
            fixed_geometries,
            room_key=room_key,
            area_m2=area_m2,
        )
        if slot.slot_id in dining:
            drafts = _dining_candidate_drafts(
                drafts,
                dining[slot.slot_id],
                room.id,
                room_geometry,
                base_obstacles,
                window_obstacles,
                generation_budget,
            )
        candidates_by_slot[slot.slot_id] = _finalize_slot_candidates(
            slot,
            drafts,
            room_key=room_key,
            area_m2=area_m2,
            room_id=room.id,
            placement_evidence_by_slot=placement_evidence_by_slot,
        )

    all_candidates = [
        candidate for slot in slots for candidate in candidates_by_slot.get(slot.slot_id, [])
    ]
    conflicts = _candidate_conflicts(
        candidates_by_slot,
        generation_budget,
        room_key=room_key,
        area_m2=area_m2,
    )
    generation_budget.ensure_not_expired()
    required_slot_ids = {
        slot.slot_id for slot in slots if slot.required and slot.slot_id not in fixed_by_slot
    }
    dependent_slot_requirements: set[tuple[str, str]] = set()
    dining_group_requirement: tuple[str, str] | None = None
    dining_table_slot = next(
        (slot for slot in slots if slot.required_category in _DINING_ROOT_CATEGORIES), None
    )
    sideboard_slot = next((slot for slot in slots if slot.required_category == "sideboard"), None)
    if dining_table_slot is not None and sideboard_slot is not None:
        table_is_fixed = dining_table_slot.slot_id in fixed_by_slot
        sideboard_is_fixed = sideboard_slot.slot_id in fixed_by_slot
        if not table_is_fixed and not sideboard_is_fixed:
            dining_group_requirement = (
                dining_table_slot.slot_id,
                sideboard_slot.slot_id,
            )
            dependent_slot_requirements.add(dining_group_requirement)
    fixed_area_mm2 = sum(item.width_mm * item.depth_mm for item in fixed_by_slot.values())
    target_coverage = _resolved_target_coverage(
        room_key,
        room_geometry.area,
        slots,
        fixed_by_slot,
    )
    minimum_selected_area_mm2 = max(
        0,
        math.ceil(room_geometry.area * target_coverage) - fixed_area_mm2,
    )
    strict_dependent_requirements = frozenset(dependent_slot_requirements)

    def select_candidates(
        requirements: frozenset[tuple[str, str]],
        *,
        required_ids: frozenset[str],
        minimum_area_mm2: int = minimum_selected_area_mm2,
    ) -> set[str]:
        return select_layout_candidates(
            [candidate.option for candidate in all_candidates],
            conflicts,
            room_id=room.id,
            required_slot_ids=required_ids,
            dependent_slot_requirements=requirements,
            minimum_selected_area_mm2=minimum_area_mm2,
            timeout_seconds=_remaining_cp_sat_seconds(room.id, deadline_monotonic),
        )

    def select_with_dining_fallback(
        minimum_area_mm2: int,
        *,
        required_ids: frozenset[str],
    ) -> set[str]:
        try:
            return select_candidates(
                strict_dependent_requirements,
                required_ids=required_ids,
                minimum_area_mm2=minimum_area_mm2,
            )
        except LayoutSolverError as error:
            # 餐边柜是补充家具：优先求完整餐区，但不能因为整屋没有同时满足对齐、
            # 距离及全局碰撞的餐边柜组合，就丢弃仍然合法的餐桌和会客区。这里只在
            # 求解器已经证明“无解”时移除餐桌→餐边柜的反向完整约束；餐边柜候选自身
            # 的 requires_candidate_id 仍保留，因此它绝不会脱离匹配餐桌单独出现。
            if error.code != "LAYOUT_SOLVER_INFEASIBLE" or dining_group_requirement is None:
                raise
            relaxed_requirements = frozenset(
                requirement
                for requirement in strict_dependent_requirements
                if requirement != dining_group_requirement
            )
            return select_candidates(
                relaxed_requirements,
                required_ids=required_ids,
                minimum_area_mm2=minimum_area_mm2,
            )

    strict_required_ids = frozenset(required_slot_ids)
    # 先求完整功能与目标密度；无解时只降低“完整度”，不放宽家具出界、墙体、
    # 门区、使用净空及家具碰撞等安全约束。这样紧凑或异形空间仍能返回可用子集，
    # 不会因少一件核心家具或未达到统一占地率而让整户型进入部分失败状态。
    coverage_floor_relaxed = not any(slot.required for slot in slots)
    strict_minimum_area_mm2 = 0 if coverage_floor_relaxed else minimum_selected_area_mm2
    try:
        selected_ids = select_with_dining_fallback(
            strict_minimum_area_mm2,
            required_ids=strict_required_ids,
        )
    except LayoutSolverError as error:
        if error.code != "LAYOUT_SOLVER_INFEASIBLE":
            raise
        coverage_floor_relaxed = True
        required_layout_infeasible = strict_minimum_area_mm2 <= 0
        if strict_minimum_area_mm2 > 0:
            try:
                selected_ids = select_with_dining_fallback(
                    0,
                    required_ids=strict_required_ids,
                )
            except LayoutSolverError as density_error:
                if density_error.code != "LAYOUT_SOLVER_INFEASIBLE":
                    raise
                required_layout_infeasible = True
            else:
                required_layout_infeasible = False
        if required_layout_infeasible:
            selected_ids = select_with_dining_fallback(
                0,
                required_ids=frozenset(),
            )
    selected_by_slot = {
        candidate.item.slot_id: candidate
        for candidate in all_candidates
        if candidate.option.candidate_id in selected_ids
    }

    items: list[FurnitureItem] = []
    skipped: list[str] = []
    skipped_reasons: dict[str, str] = {}
    selected_candidates: list[_PlacementCandidate] = []
    for slot in slots:
        fixed = fixed_by_slot.get(slot.slot_id)
        if fixed is not None:
            items.append(fixed)
            items.extend(fixed_dining_members.get(slot.slot_id, ()))
            continue
        selected = selected_by_slot.get(slot.slot_id)
        if selected is None:
            skipped.append(slot.name)
            skipped_reasons[slot.slot_id] = (
                "no_feasible_candidate"
                if not candidates_by_slot.get(slot.slot_id)
                else "optional_module_not_selected"
            )
            continue
        items.append(selected.item)
        items.extend(selected.dining_members)
        selected_candidates.append(selected)

    for slot_id, descriptor in dining.items():
        if descriptor.mode == "unavailable":
            skipped.append("餐桌椅组合")
            skipped_reasons[slot_id] = descriptor.reason_code or "dining_evidence_missing"

    _validate_cp_sat_solution(
        room.id,
        room_geometry,
        [*door_geometries, *bedroom_entry_geometries],
        fixed_geometries,
        selected_candidates,
        walls,
        wall_surface_insets,
        wall_body_geometries,
        fixed_items=fixed_by_slot,
        structural_geometries=structural_geometries,
        window_obstacles=window_obstacles,
        allow_door_use_clearance_overlap=shared_wet_room_circulation,
    )
    actual_coverage = sum(item.width_mm * item.depth_mm for item in items) / room_geometry.area
    if not coverage_floor_relaxed and actual_coverage + 1e-9 < target_coverage:
        raise LayoutSolverError(
            "LAYOUT_GEOMETRY_VALIDATION_FAILED",
            "家具实际占地率低于空间功能要求，未生成过度空旷的布局",
            room_id=room.id,
        )
    items = _annotate_layout_items(items, room)
    return FurnitureLayout(
        room_id=room.id,
        items=items,
        structure_hash=structure_hash,
        origin_world_x=origin_x,
        origin_world_y=origin_y,
        layout_revision=layout_revision,
        skipped=skipped,
        skipped_reasons=skipped_reasons,
        actual_coverage=actual_coverage,
        target_coverage=target_coverage,
        quality_warnings=_layout_quality_warnings(
            room_key, area_m2, items, slots, fixed_by_slot, coverage_floor_relaxed,
        ),
    )


def _layout_quality_warnings(room_key, area_m2, items, slots, fixed_by_slot, relaxed):
    """目录容量不足和求解降级不能被降低后的占地率目标掩盖。"""
    warnings = []
    by_slot = {slot.slot_id: slot for slot in slots}
    for item in items:
        slot = by_slot.get(item.slot_id)
        if slot is None:
            continue
        if slot.required_category not in {"sofa", "coffee_table", "dining_table", "dining_set"}:
            continue
        catalog_name = "餐桌" if slot.required_category == "dining_set" else item.name
        preferred = _dimension_candidates(catalog_name, room_key, area_m2)[0]
        maximum = max((w * d for w, d, _ in slot.dimensions), default=0)
        if maximum < preferred[0] * preferred[1] * 0.75:
            warnings.append(f"{item.name}受当前模型比例限制，尺寸偏小，建议更换合适规格的模型")
        elif item.slot_id not in fixed_by_slot and item.width_mm * item.depth_mm < maximum * 0.75:
            warnings.append(f"{item.name}为保留通道已采用紧凑规格，可调整摆位后重新布局")
    if relaxed:
        warnings.append("当前家具组合未达到预期空间占用，已优先保留可用通道")
    return warnings


def _resolved_target_coverage(
    room_key: str,
    room_area_mm2: float,
    slots: list[_LayoutSlot],
    fixed_by_slot: dict[str, FurnitureItem],
) -> float:
    """把空间目标收敛到当前目录与绑定模型确实可能提供的家具足迹。"""

    desired = _MINIMUM_SELECTED_COVERAGE.get(room_key, 0.0)
    if desired <= 0 or room_area_mm2 <= 0:
        return 0.0
    if any(slot.required_category == "dining_set" for slot in slots):
        # 成套餐区以完整功能为底线，不把额外餐边柜的面积变成硬填充指标，
        # 否则厨房附近的合法餐区会为容纳第二只柜子而被迫让位到房间中央。
        slots = [slot for slot in slots if slot.required or slot.slot_id in fixed_by_slot]
    theoretical_area_mm2 = 0
    for slot in slots:
        fixed = fixed_by_slot.get(slot.slot_id)
        if fixed is not None:
            theoretical_area_mm2 += fixed.width_mm * fixed.depth_mm
            continue
        theoretical_area_mm2 += max(
            (width * depth for width, depth, _height in slot.dimensions),
            default=0,
        )
    catalog_target = theoretical_area_mm2 / room_area_mm2 * _CATALOG_CAPACITY_TARGET_RATIO
    return min(desired, catalog_target)


def _build_layout_slots(
    room: RoomGeometry,
    room_key: str,
    area_m2: float,
    area_scale: float,
    catalog: list[tuple[str, str]],
    model_dimensions_by_slot: dict[str, FurnitureModelDimensions],
) -> list[_LayoutSlot]:
    role_index: dict[str, int] = {}
    base_count = len(FURNITURE_CATALOG.get(room_key, DEFAULT_FURNITURE))
    slots: list[_LayoutSlot] = []
    for order, (name, role) in enumerate(catalog):
        index = role_index.get(role, 0)
        role_index[role] = index + 1
        slot_id = f"{room.id}:{role}:{index}"
        dimensions = tuple(
            _dimension_candidates(
                name,
                room_key,
                area_m2,
                area_scale=area_scale,
                model_dimensions=model_dimensions_by_slot.get(slot_id),
            )
        )
        supplemental = order >= base_count
        slots.append(
            _LayoutSlot(
                order=order,
                slot_id=slot_id,
                name=name,
                required_category=_category_code_for_name(name),
                role=role,
                dimensions=dimensions,
                supplemental=supplemental,
                required=(
                    not supplemental
                    and _category_code_for_name(name)
                    in _required_furniture_categories(room_key, area_m2)
                ),
                zone=_slot_zone(room_key, name, _category_code_for_name(name)),
            )
        )
    return slots


def layout_generation_catalog(
    room: RoomGeometry,
    room_label: str | None = None,
) -> dict[str, _LayoutSlot]:
    """读取完整稳定槽位目录，包含几何暂未选中的槽位；不额外运行求解器。"""
    room_key = _normalize_room_key(room_label or room.name)
    area = max(float(room.area or 0), 0) or _polygon_area_m2([(p.x, p.y) for p in room.polygon])
    slots = _build_layout_slots(
        room,
        room_key,
        area,
        _adaptive_area_scale(room_key, area),
        _catalog_for_room(room_key, area),
        {},
    )
    return {slot.slot_id: slot for slot in slots}


def _required_furniture_categories(room_key: str, area_m2: float) -> frozenset[str]:
    required_by_room: dict[str, frozenset[str]] = {
        "客厅": frozenset({"sofa", "tv_stand", "coffee_table"}),
        "客餐厅": frozenset({"sofa", "tv_stand", "coffee_table", "dining_table"}),
        "卧室": frozenset({"bed", "wardrobe"}),
        "主卧": frozenset({"bed", "wardrobe"}),
        "次卧": frozenset({"bed", "wardrobe"}),
        "儿童房": frozenset({"children_bed", "wardrobe"}),
        "书房": frozenset({"desk"}),
        "餐厅": frozenset({"dining_table"}),
        "厨房": frozenset({"kitchen_cabinet", "cooktop", "kitchen_sink"}),
        "卫生间": frozenset({"toilet", "washbasin"}),
        "玄关": frozenset({"shoe_cabinet"}),
        "衣帽间": frozenset({"clothes_rack", "storage_cabinet"}),
        "储物间": frozenset({"storage_cabinet"}),
        "其他": frozenset({"storage_cabinet"}),
    }
    required = set(required_by_room.get(room_key, ()))
    if room_key == "卫生间" and area_m2 >= 3.5:
        required.add("shower")
    return frozenset(required)


def _slot_zone(room_key: str, name: str, category_code: str | None = None) -> str:
    category = category_code or _category_code_for_name(name)
    if room_key in {"客厅", "客餐厅"}:
        if category in {"sofa", "tv_stand", "coffee_table", "chair"}:
            return "living"
        if category in {"dining_table", "dining_chair", "dining_set", "sideboard"}:
            return "dining"
    if category in {"dining_table", "dining_chair", "dining_set"}:
        return "dining"
    if category in {"bed", "children_bed", "nightstand", "wardrobe"}:
        return "sleeping"
    if room_key == "厨房":
        return "kitchen"
    if room_key == "卫生间":
        return "bath"
    return "general"


def _annotate_layout_items(items: list[FurnitureItem], room: RoomGeometry) -> list[FurnitureItem]:
    """在布局边界一次性补齐标准类别与有效空间上下文。

    ``name`` 只作为历史布局的转换输入；补齐后的运行时匹配只消费
    ``required_category`` 和规范化上下文，不再重新猜测名称。
    """

    room_label = getattr(room, "room_type", None) or getattr(room, "name", None) or ""
    room_key = _normalize_room_key(room_label)
    result: list[FurnitureItem] = []
    for item in items:
        category_code = _category_code_for_item(item)
        zone_type = _slot_zone(room_key, item.name, category_code)
        context = normalize_spatial_context(
            room_id=room.id,
            room_type=room_label,
            zone_type=zone_type,
            condition_source="structure_snapshot",
            condition_version="unknown",
        )
        result.append(
            replace(
                item,
                required_category=(category_code),
                room_type_code=item.room_type_code or context.room_type_code,
                zone_id=item.zone_id or context.zone_id,
                zone_type_code=item.zone_type_code or context.zone_type_code,
                spatial_context_hash=item.spatial_context_hash or context.content_hash,
            )
        )
    return result


def _item_polygon(item: FurnitureItem) -> Polygon:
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


def _dining_sideboard_lateral_overlap_ratio(
    table: FurnitureItem,
    sideboard: FurnitureItem,
) -> float:
    """返回餐桌与餐边柜在柜体沿墙方向上的有效投影重叠比例。"""

    sideboard_theta = math.radians(sideboard.orientation_deg)
    sideboard_forward = (math.cos(sideboard_theta), math.sin(sideboard_theta))
    sideboard_tangent = (-sideboard_forward[1], sideboard_forward[0])
    delta_x = table.x_mm - sideboard.x_mm
    delta_y = table.y_mm - sideboard.y_mm
    lateral_distance = abs(delta_x * sideboard_tangent[0] + delta_y * sideboard_tangent[1])
    table_theta = math.radians(table.orientation_deg)
    table_forward = (math.cos(table_theta), math.sin(table_theta))
    table_tangent = (-table_forward[1], table_forward[0])
    table_half_projection = (
        abs(table_tangent[0] * sideboard_tangent[0] + table_tangent[1] * sideboard_tangent[1])
        * table.width_mm
        / 2
        + abs(table_forward[0] * sideboard_tangent[0] + table_forward[1] * sideboard_tangent[1])
        * table.depth_mm
        / 2
    )
    sideboard_span = sideboard.width_mm
    table_span = table_half_projection * 2
    minimum_span = min(sideboard_span, table_span)
    if minimum_span <= _CP_AREA_EPSILON:
        return 0.0
    overlap = max(
        0.0,
        min(
            minimum_span,
            sideboard.width_mm / 2 + table_half_projection - lateral_distance,
        ),
    )
    return overlap / minimum_span


def _dining_sideboard_pair_score(
    table: FurnitureItem,
    table_footprint: BaseGeometry,
    sideboard: FurnitureItem,
    sideboard_footprint: BaseGeometry,
) -> int | None:
    """餐桌位于餐边柜正面、充分对齐且保持可使用间距时返回组合质量分。"""

    delta_x = table.x_mm - sideboard.x_mm
    delta_y = table.y_mm - sideboard.y_mm
    center_distance = math.hypot(delta_x, delta_y)
    if center_distance <= _CP_AREA_EPSILON:
        return None
    sideboard_theta = math.radians(sideboard.orientation_deg)
    forward_distance = delta_x * math.cos(sideboard_theta) + delta_y * math.sin(sideboard_theta)
    facing_cosine = forward_distance / center_distance
    lateral_overlap_ratio = _dining_sideboard_lateral_overlap_ratio(table, sideboard)
    footprint_gap = table_footprint.distance(sideboard_footprint)
    if (
        facing_cosine < _DINING_SIDEBOARD_MIN_FACING_COSINE
        or footprint_gap > _DINING_SIDEBOARD_MAX_GAP_MM
        or lateral_overlap_ratio < _DINING_SIDEBOARD_MIN_LATERAL_OVERLAP_RATIO
    ):
        return None
    return int(facing_cosine * _DINING_SIDEBOARD_ALIGNMENT_SCORE) - int(
        abs(footprint_gap - _DINING_SIDEBOARD_TARGET_GAP_MM) * _DINING_SIDEBOARD_GAP_SCORE_PER_MM
    )


def _front_clearance_polygon(
    item: FurnitureItem,
    distance_mm: float,
    *,
    lateral_margin_mm: float = 0.0,
) -> Polygon:
    """家具正面向房内延伸的操作净空，不把靠墙一侧错误计入通道。"""

    theta = math.radians(item.orientation_deg)
    nx, ny = math.cos(theta), math.sin(theta)
    tx, ty = -ny, nx
    half_width = item.width_mm / 2 + lateral_margin_mm
    center_x = item.x_mm + nx * (item.depth_mm / 2 + distance_mm / 2)
    center_y = item.y_mm + ny * (item.depth_mm / 2 + distance_mm / 2)
    half_depth = distance_mm / 2
    return Polygon(
        [
            (
                center_x + tx * half_width + nx * half_depth,
                center_y + ty * half_width + ny * half_depth,
            ),
            (
                center_x - tx * half_width + nx * half_depth,
                center_y - ty * half_width + ny * half_depth,
            ),
            (
                center_x - tx * half_width - nx * half_depth,
                center_y - ty * half_width - ny * half_depth,
            ),
            (
                center_x + tx * half_width - nx * half_depth,
                center_y + ty * half_width - ny * half_depth,
            ),
        ]
    )


def _dining_use_clearance_polygon(item: FurnitureItem) -> Polygon:
    """餐桌保留前方与两侧拉椅区，靠墙一侧由组合占地本身表达。"""

    theta = math.radians(item.orientation_deg)
    nx, ny = math.cos(theta), math.sin(theta)
    tx, ty = -ny, nx
    half_width = item.width_mm / 2 + _DINING_USE_CLEARANCE_MM
    half_depth = item.depth_mm / 2 + _DINING_USE_CLEARANCE_MM / 2
    center_x = item.x_mm + nx * _DINING_USE_CLEARANCE_MM / 2
    center_y = item.y_mm + ny * _DINING_USE_CLEARANCE_MM / 2
    return Polygon(
        [
            (
                center_x + tx * half_width + nx * half_depth,
                center_y + ty * half_width + ny * half_depth,
            ),
            (
                center_x - tx * half_width + nx * half_depth,
                center_y - ty * half_width + ny * half_depth,
            ),
            (
                center_x - tx * half_width - nx * half_depth,
                center_y - ty * half_width - ny * half_depth,
            ),
            (
                center_x + tx * half_width - nx * half_depth,
                center_y + ty * half_width - ny * half_depth,
            ),
        ]
    )


def _item_use_clearance(
    item: FurnitureItem,
    footprint: BaseGeometry,
    *,
    room_key: str | None = None,
    area_m2: float | None = None,
    room_geometry: BaseGeometry | None = None,
) -> BaseGeometry | None:
    """返回不允许其它家具侵入的使用净空；不同净空之间允许共享通道。"""

    category_code = _category_code_for_item(item)
    if category_code == "sofa" and room_geometry is not None:
        rear = _sofa_rear_clearance(item)
        return rear if room_geometry.covers(rear) else None
    if category_code == "dining_set":
        return footprint.buffer(_DINING_SET_PERIMETER_CLEARANCE_MM, join_style="mitre")
    if category_code == "desk":
        # 复用既有通行深度作为保守软件基线，不宣称实模人体工学验收。
        return _front_clearance_polygon(item, _DOOR_CLEARANCE_MM)
    if item.group_id and category_code in {"dining_table", "dining_chair"}:
        # 独立成员的净空由已审核座位几何产生，不沿用旧整组占地的固定净空。
        return None
    if category_code == "dining_table":
        return _dining_use_clearance_polygon(item)
    if category_code == "sideboard":
        return _front_clearance_polygon(item, _SIDEBOARD_FRONT_CLEARANCE_MM)
    if category_code == "wardrobe":
        compact_bedroom = (
            room_key in {"卧室", "主卧", "次卧", "儿童房"}
            and area_m2 is not None
            and area_m2 <= _COMPACT_BEDROOM_MAX_AREA_M2
        )
        return _front_clearance_polygon(
            item,
            (
                _COMPACT_WARDROBE_FRONT_CLEARANCE_MM
                if compact_bedroom
                else _WARDROBE_FRONT_CLEARANCE_MM
            ),
        )
    if category_code in {"kitchen_cabinet", "cooktop", "kitchen_sink"}:
        return _front_clearance_polygon(item, _KITCHEN_FRONT_CLEARANCE_MM)
    if category_code in {"toilet", "washbasin", "vanity"}:
        # 洁具的操作净空沿正面保留 650 mm 即可。此前两侧再各扩 100 mm，
        # 会让约 2 m × 2 m 的标准小卫生间即使家具本体互不碰撞也直接无解。
        return _front_clearance_polygon(item, _BATH_FRONT_CLEARANCE_MM)
    return None


def _use_clearance_for_validation(clearance: BaseGeometry) -> BaseGeometry:
    """返回仅用于边界/固定障碍校验的毫米级容差净空。"""

    contracted = clearance.buffer(
        -_USE_CLEARANCE_LINEAR_TOLERANCE_MM,
        join_style="mitre",
    )
    return contracted if not contracted.is_empty else clearance


def _has_area_overlap_with_bounds(
    first: BaseGeometry,
    first_bounds: tuple[float, float, float, float],
    second: BaseGeometry,
    second_bounds: tuple[float, float, float, float],
) -> bool:
    if not first_bounds or not second_bounds:
        return False
    if not _bounds_have_area_overlap(first_bounds, second_bounds):
        return False
    return first.intersection(second).area > _CP_AREA_EPSILON


def _has_area_overlap(first: BaseGeometry, second: BaseGeometry) -> bool:
    return _has_area_overlap_with_bounds(
        first,
        first.bounds,
        second,
        second.bounds,
    )


def _has_vertical_collision(first: FurnitureItem, second: FurnitureItem) -> bool:
    first_bottom, first_top = vertical_interval_mm(first)
    second_bottom, second_top = vertical_interval_mm(second)
    return min(first_top, second_top) - max(first_bottom, second_bottom) > 1.0


def _items_have_forbidden_collision(first: FurnitureItem, second: FurnitureItem) -> bool:
    """水平足迹与竖直区间共同判断；明确台面支撑接触时允许相交。"""

    if is_floor_covering(first) != is_floor_covering(second):
        other = second if is_floor_covering(first) else first
        if _category_is(
            other, "sofa", "chair", "armchair", "lounge_chair", "coffee_table", "side_table",
        ):
            return False
    return _has_vertical_collision(first, second) and not allows_support_contact(first, second)


def is_floor_covering(item: FurnitureItem) -> bool:
    return (
        _category_is(item, "rug") and 0 < item.height_mm <= 30
        and (item.base_elevation_mm or 0) == 0
    )


def _clearance_can_block(owner: FurnitureItem, other: FurnitureItem) -> bool:
    if is_floor_covering(other):
        return False
    if _category_is(other, "kitchen_wall_cabinet"):
        return _has_vertical_collision(owner, other)
    return True


def _bounds_have_area_overlap(
    first: tuple[float, float, float, float],
    second: tuple[float, float, float, float],
) -> bool:
    return not (
        first[2] <= second[0]
        or second[2] <= first[0]
        or first[3] <= second[1]
        or second[3] <= first[1]
    )


def _sofa_sideboard_pair_is_too_close(
    first_item: FurnitureItem,
    first_footprint: BaseGeometry,
    second_item: FurnitureItem,
    second_footprint: BaseGeometry,
    *,
    room_key: str,
) -> bool:
    """餐区收纳不得占用沙发扶手外侧的独立使用缓冲。"""

    if room_key not in {"客厅", "客餐厅"}:
        return False
    if {_category_code_for_item(first_item), _category_code_for_item(second_item)} != {
        "sofa",
        "sideboard",
    }:
        return False
    return first_footprint.distance(second_footprint) < _SOFA_SIDEBOARD_MIN_CLEARANCE_MM


def _tv_sideboard_pair_is_too_close(
    first_item: FurnitureItem,
    first_footprint: BaseGeometry,
    second_item: FurnitureItem,
    second_footprint: BaseGeometry,
    *,
    room_key: str,
    area_m2: float,
) -> bool:
    """餐边柜不得贴着电视柜形成连续的客厅柜组。"""

    if room_key not in {"客厅", "客餐厅"}:
        return False
    # 约 16 ㎡的紧凑客餐厅可能只有一段完整柜墙；此时强制分柜会反而缩小主沙发、
    # 放大餐桌。20 ㎡起才要求明确的电视区/餐区边界。
    if area_m2 < _TV_SIDEBOARD_BOUNDARY_MIN_AREA_M2:
        return False
    if {_category_code_for_item(first_item), _category_code_for_item(second_item)} != {
        "tv_stand",
        "sideboard",
    }:
        return False
    return first_footprint.distance(second_footprint) < _TV_SIDEBOARD_MIN_CLEARANCE_MM


def _sofa_dining_pair_is_too_close(
    first: FurnitureItem, second: FurnitureItem, *, room_key: str,
) -> bool:
    categories = {_category_code_for_item(first), _category_code_for_item(second)}
    if room_key != "客餐厅" or "sofa" not in categories or not categories & _DINING_ROOT_CATEGORIES:
        return False
    minimum_distance = max(
        _LIVING_DINING_MIN_ZONE_DISTANCE_MM,
        first.depth_mm / 2 + second.depth_mm / 2 + _DINING_CLEARANCE_MM,
    )
    return math.dist((first.x_mm, first.y_mm), (second.x_mm, second.y_mm)) < minimum_distance


def _living_composition_pair_is_invalid(
    first_item: FurnitureItem,
    first_footprint: BaseGeometry,
    second_item: FurnitureItem,
    second_footprint: BaseGeometry,
    *,
    room_key: str,
    area_m2: float,
) -> bool:
    if (
        "dining_set" in {_category_code_for_item(first_item), _category_code_for_item(second_item)}
        and _sofa_dining_pair_is_too_close(first_item, second_item, room_key=room_key)
    ):
        return True
    return _sofa_sideboard_pair_is_too_close(
        first_item,
        first_footprint,
        second_item,
        second_footprint,
        room_key=room_key,
    ) or _tv_sideboard_pair_is_too_close(
        first_item,
        first_footprint,
        second_item,
        second_footprint,
        room_key=room_key,
        area_m2=area_m2,
    )


def _filter_drafts_by_fixed_living_composition(
    drafts: list[_CandidateDraft],
    fixed_by_slot: dict[str, FurnitureItem],
    fixed_geometries: dict[str, BaseGeometry],
    *,
    room_key: str,
    area_m2: float,
) -> list[_CandidateDraft]:
    """自动候选避开已固定的会客家具；两件都固定时尊重用户摆位。"""

    if room_key not in {"客厅", "客餐厅"} or not fixed_by_slot:
        return drafts
    return [
        draft
        for draft in drafts
        if not any(
            _living_composition_pair_is_invalid(
                draft.item,
                draft.footprint,
                fixed_item,
                fixed_geometries[slot_id],
                room_key=room_key,
                area_m2=area_m2,
            )
            for slot_id, fixed_item in fixed_by_slot.items()
        )
    ]


def _candidates_violate_functional_relation(
    first: _PlacementCandidate,
    second: _PlacementCandidate,
    *,
    room_key: str,
    area_m2: float,
) -> bool:
    categories = {
        _category_code_for_item(first.item),
        _category_code_for_item(second.item),
    }
    if _living_composition_pair_is_invalid(
        first.item,
        first.footprint,
        second.item,
        second.footprint,
        room_key=room_key,
        area_m2=area_m2,
    ):
        return True
    if _sofa_dining_pair_is_too_close(first.item, second.item, room_key=room_key):
        return True
    if categories in ({"bed", "wardrobe"}, {"children_bed", "wardrobe"}):
        # 约 7.5 ㎡以下的小卧室采用 300 mm 紧凑通道；标准卧室仍由衣柜
        # 500 mm 正面操作净空约束。这里不允许实体相交，仅降低紧凑房的通道下限。
        if area_m2 <= _COMPACT_BEDROOM_MAX_AREA_M2:
            return first.footprint.distance(second.footprint) < _COMPACT_BED_WARDROBE_CLEARANCE_MM
    if len(categories) == 2 and categories.issubset({"kitchen_cabinet", "cooktop", "kitchen_sink"}):
        distance = first.footprint.distance(second.footprint)
        if distance > _KITCHEN_MAX_CLUSTER_DISTANCE_MM:
            return True
        if (
            categories == {"cooktop", "kitchen_sink"}
            and distance < _KITCHEN_MIN_SINK_STOVE_DISTANCE_MM
        ):
            return True
    if "shower" in categories and categories.intersection({"toilet", "washbasin"}):
        return first.footprint.distance(second.footprint) < 200.0
    return False


def _candidate_geometry_is_valid(
    footprint: BaseGeometry,
    room_geometry: BaseGeometry,
    obstacles: list[BaseGeometry],
    budget: _CandidateGenerationBudget,
) -> bool:
    budget.consume()
    if not room_geometry.covers(footprint):
        return False
    footprint_bounds = footprint.bounds
    return not any(
        _has_area_overlap_with_bounds(
            footprint,
            footprint_bounds,
            obstacle,
            budget.obstacle_bounds(obstacle),
        )
        for obstacle in obstacles
    )


def _generation_footprint(item: FurnitureItem, footprint: BaseGeometry) -> BaseGeometry:
    # 在有界候选池截断之前排除缺净空的整套方案，避免它们挤掉真正可用的餐区位置。
    if _category_is(item, "dining_set"):
        return _use_clearance_for_validation(_item_use_clearance(item, footprint))
    return footprint


def _filter_drafts_by_use_clearance(
    drafts: list[_CandidateDraft],
    room_geometry: BaseGeometry,
    obstacles: list[BaseGeometry],
    budget: _CandidateGenerationBudget,
    *,
    room_key: str,
    area_m2: float,
    shared_circulation_obstacles: list[BaseGeometry] | None = None,
) -> list[_CandidateDraft]:
    """校验使用净空；紧凑厨卫允许操作区与门口通道分时共享。"""

    filtered: list[_CandidateDraft] = []
    shared_obstacles = shared_circulation_obstacles or []
    for draft in drafts:
        clearance = _item_use_clearance(
            draft.item,
            draft.footprint,
            room_key=room_key,
            area_m2=area_m2,
        )
        if clearance is None:
            filtered.append(draft)
            continue
        budget.consume()
        validation_clearance = _use_clearance_for_validation(clearance)
        if not room_geometry.covers(validation_clearance):
            continue
        if any(_has_area_overlap(validation_clearance, obstacle) for obstacle in obstacles):
            continue
        shared_overlap_count = sum(
            _has_area_overlap(validation_clearance, obstacle) for obstacle in shared_obstacles
        )
        filtered.append(
            replace(
                draft,
                score=(draft.score - shared_overlap_count * _SHARED_CIRCULATION_SCORE_PENALTY),
            )
        )
    return filtered


def _slot_presence_score(slot: _LayoutSlot) -> int:
    if slot.role == "primary":
        return 8_000_000
    if slot.order == 0:
        return 7_000_000
    if slot.required_category == "tv_stand":
        return 5_000_000
    if slot.required_category in {"coffee_table", "nightstand"}:
        return 4_500_000
    if slot.supplemental:
        return 2_000_000
    return 4_000_000


def _dimension_score(slot: _LayoutSlot, dimension_rank: int) -> int:
    # 核心家具的尺寸质量必须高于“多塞一件补充家具”的收益，否则求解器会为了
    # 第二张小沙发/装饰椅把主沙发、床降到紧凑回退尺寸，形成家具很多但都很小的
    # 反直觉结果。可选基础件仍优先较大尺寸，补充件则把组合完整度放在尺寸之前。
    if slot.required:
        step = 1_500_000
    elif slot.supplemental:
        step = 100_000
    else:
        step = 350_000
    return (len(slot.dimensions) - dimension_rank) * step


def _new_candidate_item(
    slot: _LayoutSlot,
    dimensions: tuple[int, int, int],
    x_mm: float,
    y_mm: float,
    orientation_deg: float,
) -> FurnitureItem:
    return FurnitureItem(
        slot_id=slot.slot_id,
        name=slot.name,
        role=slot.role,
        required_category=slot.required_category,
        x_mm=x_mm,
        y_mm=y_mm,
        width_mm=dimensions[0],
        depth_mm=dimensions[1],
        height_mm=dimensions[2],
        orientation_deg=orientation_deg,
        sofa_geometry=slot.sofa_geometry,
    )


def _symmetric_along_candidates(
    segment_length: float,
    width: float,
    preferred_along: float,
    *,
    end_clearance_mm: float = 0.0,
) -> list[float]:
    half_width = width / 2
    available_clearance = max(0.0, (segment_length - width) / 2)
    end_clearance = min(max(end_clearance_mm, 0.0), available_clearance)
    minimum_along = half_width + end_clearance
    maximum_along = segment_length - half_width - end_clearance
    preferred = min(max(preferred_along, minimum_along), maximum_along)
    result: list[float] = []
    seen: set[float] = set()
    maximum_offset = max(
        preferred - minimum_along,
        maximum_along - preferred,
    )
    required_steps = max(1, math.ceil(maximum_offset / _CP_CANDIDATE_STEP_MM))
    maximum_steps = max(1, (_CP_MAX_WALL_SAMPLE_POSITIONS - 1) // 2)
    step_count = min(required_steps, maximum_steps)
    offset_step = (
        _CP_CANDIDATE_STEP_MM if required_steps <= maximum_steps else maximum_offset / step_count
    )
    for offset_index in range(step_count + 1):
        offset = offset_index * offset_step
        for signed in (0.0,) if offset == 0 else (offset, -offset):
            along = min(max(preferred + signed, minimum_along), maximum_along)
            rounded = round(along, 6)
            if rounded not in seen:
                seen.add(rounded)
                result.append(along)
    return result


def _central_candidate_radii(maximum_radius: int) -> list[int]:
    stop = maximum_radius + _CP_CANDIDATE_STEP_MM
    radius_count = max(1, (stop - 1) // _CP_CANDIDATE_STEP_MM + 1)
    if radius_count <= _CP_MAX_CENTRAL_RADII:
        return list(range(0, stop, _CP_CANDIDATE_STEP_MM))

    last_radius = (radius_count - 1) * _CP_CANDIDATE_STEP_MM
    return [
        round(index * last_radius / (_CP_MAX_CENTRAL_RADII - 1))
        for index in range(_CP_MAX_CENTRAL_RADII)
    ]


def _resolved_wall_surface_inset(
    category_code: str | None,
    measured_inset: float | None,
) -> float:
    if measured_inset is not None:
        return measured_inset
    if category_code in {"bed", "children_bed"}:
        return _BED_HEADBOARD_GAP_MM
    if category_code == "sofa":
        return _SOFA_BACK_GAP_MM
    return _WALL_GAP_MM


def _wall_candidate_drafts(
    slot: _LayoutSlot,
    walls: list,
    ordered_walls: list[int],
    wall_window: list[bool],
    centroid: tuple[float, float],
    room_geometry: BaseGeometry,
    obstacles: list[BaseGeometry],
    budget: _CandidateGenerationBudget,
    *,
    preferred_point: tuple[float, float],
    entrance_points: list[tuple[float, float]] | None = None,
    wall_surface_insets: list[float | None] | None = None,
    proximity_point: tuple[float, float] | None = None,
) -> list[_CandidateDraft]:
    wall_order = _wall_preference(slot.role, ordered_walls, wall_window)
    if slot.required_category in {"bed", "children_bed"} and entrance_points:
        # 床头墙先选离入口更远的完整实墙：不仅“床本体不压门”，
        # 还要避免床沿入口侧长墙横向封住凹房的窄口。
        rank = {wall_index: index for index, wall_index in enumerate(wall_order)}
        wall_order = sorted(
            wall_order,
            key=lambda wall_index: (
                wall_window[wall_index],
                -min(
                    _point_segment_distance(
                        entrance,
                        walls[wall_index][0],
                        walls[wall_index][1],
                    )
                    for entrance in entrance_points
                ),
                rank[wall_index],
            ),
        )
    elif slot.required_category == "sofa":
        rank = {wall_index: index for index, wall_index in enumerate(wall_order)}
        wall_order = sorted(
            wall_order,
            key=lambda wall_index: (
                wall_window[wall_index],
                _point_segment_distance(
                    preferred_point,
                    walls[wall_index][0],
                    walls[wall_index][1],
                ),
                rank[wall_index],
            ),
        )
    elif slot.required_category in _DINING_ROOT_CATEGORIES:
        rank = {wall_index: index for index, wall_index in enumerate(wall_order)}
        wall_order = sorted(
            wall_order,
            key=lambda wall_index: (
                _point_segment_distance(
                    preferred_point,
                    walls[wall_index][0],
                    walls[wall_index][1],
                ),
                rank[wall_index],
            ),
        )

    drafts: list[_CandidateDraft] = []
    for dimension_rank, dimensions in enumerate(slot.dimensions):
        width, depth, _height = dimensions
        dimension_drafts: list[_CandidateDraft] = []
        for wall_rank, wall_index in enumerate(wall_order):
            a, b = walls[wall_index]
            segment_length = math.dist(a, b)
            if segment_length + 1e-6 < width:
                continue
            dx = (b[0] - a[0]) / segment_length
            dy = (b[1] - a[1]) / segment_length
            nx, ny = _inward_normal(a, b, centroid, room_geometry)
            surface_inset = (
                wall_surface_insets[wall_index] if wall_surface_insets is not None else None
            )
            wall_gap_mm = _resolved_wall_surface_inset(slot.required_category, surface_inset)
            if slot.required_category == "dining_set":
                wall_gap_mm += _DINING_SET_PERIMETER_CLEARANCE_MM
            orientation = math.degrees(math.atan2(ny, nx))
            projected = (preferred_point[0] - a[0]) * dx + (preferred_point[1] - a[1]) * dy
            for along_rank, along in enumerate(
                _symmetric_along_candidates(
                    segment_length,
                    width,
                    projected,
                    # 紧凑厨卫设备常需贴角组合；墙端余量用于床、沙发和柜体，
                    # 防止其线稿/实体压到相邻墙转角，不挤占设备位。
                    end_clearance_mm=(
                        _DINING_SET_PERIMETER_CLEARANCE_MM + _WALL_END_CLEARANCE_MM
                        if slot.required_category == "dining_set"
                        else (0.0 if slot.role == "fixture" else _WALL_END_CLEARANCE_MM)
                    ),
                )
            ):
                wall_point = (a[0] + dx * along, a[1] + dy * along)
                item = _new_candidate_item(
                    slot,
                    dimensions,
                    wall_point[0] + nx * (depth / 2 + wall_gap_mm),
                    wall_point[1] + ny * (depth / 2 + wall_gap_mm),
                    orientation,
                )
                footprint = _item_polygon(item)
                if not _candidate_geometry_is_valid(
                    _generation_footprint(item, footprint),
                    room_geometry,
                    obstacles,
                    budget,
                ):
                    continue
                window_penalty = 0
                if slot.role == "primary" and wall_window[wall_index]:
                    window_penalty = 300_000
                elif slot.role == "desk" and not wall_window[wall_index]:
                    window_penalty = 220_000
                score = (
                    _slot_presence_score(slot)
                    + _dimension_score(slot, dimension_rank)
                    - wall_rank * 25_000
                    - along_rank * 700
                    - window_penalty
                    - (
                        int(
                            math.dist(
                                (item.x_mm, item.y_mm),
                                proximity_point,
                            )
                            * 10
                        )
                        if proximity_point is not None
                        else 0
                    )
                )
                dimension_drafts.append(
                    _CandidateDraft(
                        item=item,
                        footprint=footprint,
                        score=score,
                        wall_aligned=True,
                    )
                )
        if slot.required_category == "sofa":
            dimension_drafts.extend(_floating_sofa_drafts(
                dimension_drafts, room_geometry, obstacles, budget,
            ))
        drafts.extend(
            _spatially_diverse_drafts(
                dimension_drafts,
                _CP_MAX_CANDIDATES_PER_DIMENSION,
            )
        )
    return drafts


def _sofa_rear_clearance(item: FurnitureItem) -> BaseGeometry:
    theta = math.radians(item.orientation_deg)
    return _item_polygon(replace(
        item,
        x_mm=item.x_mm - math.cos(theta) * (item.depth_mm / 2 + 450),
        y_mm=item.y_mm - math.sin(theta) * (item.depth_mm / 2 + 450),
        depth_mm=900, sofa_geometry=None,
    ))


def _floating_sofa_drafts(
    wall_drafts: list[_CandidateDraft],
    room_geometry: BaseGeometry,
    obstacles: list[BaseGeometry],
    budget: _CandidateGenerationBudget,
) -> list[_CandidateDraft]:
    """宽会客区可离墙成组摆放；保留靠墙候选，不移动已固定家具。"""
    drafts = []
    for draft in _spatially_diverse_drafts(wall_drafts, 12):
        item = draft.item
        theta = math.radians(item.orientation_deg)
        nx, ny = math.cos(theta), math.sin(theta)
        start = (item.x_mm, item.y_mm)
        ray = LineString([start, (start[0] + nx * 20000, start[1] + ny * 20000)])
        distances = [
            (x - start[0]) * nx + (y - start[1]) * ny
            for x, y in get_coordinates(ray.intersection(room_geometry.boundary))
            if (x - start[0]) * nx + (y - start[1]) * ny > 1
        ]
        if not distances:
            continue
        # 按最近边界保留约 3.2 m 观看距离及电视柜半深；凹形空间不跨越房外。
        shift = min(distances) - 325 - 3200
        if shift < 900 or shift > 4000:
            continue
        floated = replace(item, x_mm=start[0] + nx * shift, y_mm=start[1] + ny * shift)
        footprint = _item_polygon(floated)
        # 沙发背后连续 900 mm 走道也必须在房内且不压门区、结构或固定家具。
        rear = _sofa_rear_clearance(floated)
        if not _candidate_geometry_is_valid(
            _generation_footprint(floated, footprint).union(rear),
            room_geometry, obstacles, budget,
        ):
            continue
        drafts.append(_CandidateDraft(floated, footprint, draft.score + 300_000,
            rear_clearance=rear,
        ))
    return drafts


def _central_layout_anchor(
    centroid: tuple[float, float],
    kitchen_local: tuple[float, float] | None,
    room_box: tuple[float, float, float, float],
) -> tuple[float, float]:
    if kitchen_local is None:
        return centroid
    dx = kitchen_local[0] - centroid[0]
    dy = kitchen_local[1] - centroid[1]
    distance = math.hypot(dx, dy)
    if distance <= 1e-6:
        return centroid
    span = min(room_box[2] - room_box[0], room_box[3] - room_box[1])
    pull = min(distance, span * 0.3)
    return centroid[0] + dx / distance * pull, centroid[1] + dy / distance * pull


def _central_candidate_drafts(
    slot: _LayoutSlot,
    walls: list,
    centroid: tuple[float, float],
    anchor: tuple[float, float],
    room_geometry: BaseGeometry,
    obstacles: list[BaseGeometry],
    budget: _CandidateGenerationBudget,
    *,
    proximity_point: tuple[float, float] | None = None,
    maximum_radius_mm: int | None = None,
) -> list[_CandidateDraft]:
    longest_wall = max(walls, key=lambda wall: math.dist(wall[0], wall[1]))
    nx, ny = _inward_normal(
        longest_wall[0],
        longest_wall[1],
        centroid,
        room_geometry,
    )
    base_orientation = math.degrees(math.atan2(ny, nx))
    orientations = (base_orientation, base_orientation + 90.0)
    minx, miny, maxx, maxy = room_geometry.bounds
    maximum_radius = int(math.hypot(maxx - minx, maxy - miny))
    if maximum_radius_mm is not None:
        maximum_radius = min(maximum_radius, maximum_radius_mm)
    drafts: list[_CandidateDraft] = []
    for dimension_rank, dimensions in enumerate(slot.dimensions):
        dimension_drafts: list[_CandidateDraft] = []
        position_rank = 0
        for radius in _central_candidate_radii(maximum_radius):
            angles = (0,) if radius == 0 else range(0, 360, 45)
            for angle in angles:
                x_mm = anchor[0] + radius * math.cos(math.radians(angle))
                y_mm = anchor[1] + radius * math.sin(math.radians(angle))
                for orientation_rank, orientation in enumerate(orientations):
                    item = _new_candidate_item(
                        slot,
                        dimensions,
                        x_mm,
                        y_mm,
                        orientation,
                    )
                    footprint = _item_polygon(item)
                    if not _candidate_geometry_is_valid(
                        _generation_footprint(item, footprint),
                        room_geometry,
                        obstacles,
                        budget,
                    ):
                        continue
                    score = (
                        _slot_presence_score(slot)
                        + _dimension_score(slot, dimension_rank)
                        - position_rank * 600
                        - orientation_rank * 80
                        - (
                            int(
                                math.dist(
                                    (item.x_mm, item.y_mm),
                                    proximity_point,
                                )
                                * 10
                            )
                            if proximity_point is not None
                            else 0
                        )
                    )
                    dimension_drafts.append(
                        _CandidateDraft(item=item, footprint=footprint, score=score)
                    )
                position_rank += 1
        drafts.extend(
            _spatially_diverse_drafts(
                dimension_drafts,
                _CP_MAX_CANDIDATES_PER_DIMENSION,
            )
        )
    return drafts


def _dining_set_grid_drafts(
    slot: _LayoutSlot,
    walls: list,
    centroid: tuple[float, float],
    anchor: tuple[float, float],
    room_geometry: BaseGeometry,
    obstacles: list[BaseGeometry],
    budget: _CandidateGenerationBudget,
    *,
    proximity_point: tuple[float, float] | None,
) -> list[_CandidateDraft]:
    """墙向网格结合边界接触点，覆盖窄于步长的空隙，最多 64×64×2 个候选。"""
    a, b = max(walls, key=lambda wall: math.dist(*wall))
    length = math.dist(a, b)
    tx, ty = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    nx, ny = -ty, tx
    coordinates = get_coordinates(room_geometry)
    us = [x * tx + y * ty for x, y in coordinates]
    vs = [x * nx + y * ny for x, y in coordinates]
    # 包含凹多边形及内环顶点，不能用凸包抹掉障碍物之间的可用空间。
    boundaries = get_coordinates([room_geometry, *obstacles])
    boundary_us = [x * tx + y * ty for x, y in boundaries]
    boundary_vs = [x * nx + y * ny for x, y in boundaries]
    preferred = proximity_point or anchor

    def samples(values, boundary_values, half_extent, preferred_value):
        low, high = min(values) + half_extent, max(values) - half_extent
        if low > high:
            return []
        contacts = {
            round(value + offset, 6)
            for value in boundary_values
            for offset in (-half_extent, half_extent)
            if low <= value + offset <= high
        }
        contacts.update((low, high, max(low, min(high, preferred_value))))
        contacts = sorted(contacts, key=lambda value: (abs(value - preferred_value), value))[:64]
        remaining = 64 - len(contacts)
        count = min(remaining, max(2, math.ceil((high - low) / _CP_CANDIDATE_STEP_MM) + 1))
        uniform = (
            [low + (high - low) * index / (count - 1) for index in range(count)]
            if count > 1 else [(low + high) / 2] if count else []
        )
        return sorted(set(contacts).union(uniform))

    theta = math.degrees(math.atan2(ny, nx))
    drafts = []
    width, depth, _height = slot.dimensions[0]
    for orientation, u_span, v_span in ((theta, width, depth), (theta + 90, depth, width)):
        u_samples = samples(
            us, boundary_us, u_span / 2 + _DINING_SET_PERIMETER_CLEARANCE_MM,
            preferred[0] * tx + preferred[1] * ty,
        )
        v_samples = samples(
            vs, boundary_vs, v_span / 2 + _DINING_SET_PERIMETER_CLEARANCE_MM,
            preferred[0] * nx + preferred[1] * ny,
        )
        for u in u_samples:
            for v in v_samples:
                x, y = u * tx + v * nx, u * ty + v * ny
                item = _new_candidate_item(slot, slot.dimensions[0], x, y, orientation)
                footprint = _item_polygon(item)
                if not _candidate_geometry_is_valid(
                    _generation_footprint(item, footprint), room_geometry, obstacles, budget,
                ):
                    continue
                drafts.append(_CandidateDraft(
                    item, footprint,
                    _slot_presence_score(slot) + _dimension_score(slot, 0)
                    - int(math.dist((x, y), proximity_point or anchor) * 10),
                ))
    return _spatially_diverse_drafts(drafts, _CP_MAX_ANCHOR_CANDIDATES)


def _score_dining_zone_drafts(
    drafts: list[_CandidateDraft],
    kitchen_local: tuple[float, float] | None,
    *,
    fixed_sideboard: FurnitureItem | None = None,
) -> list[_CandidateDraft]:
    """餐桌以厨房邻近为主目标，并在餐边柜固定时保持完整组合。"""

    if not drafts:
        return []
    fixed_sideboard_footprint = (
        _item_polygon(fixed_sideboard) if fixed_sideboard is not None else None
    )
    eligible: list[tuple[_CandidateDraft, float, int]] = []
    for draft in drafts:
        pair_score = 0
        if fixed_sideboard is not None and fixed_sideboard_footprint is not None:
            resolved_pair_score = _dining_sideboard_pair_score(
                draft.item,
                draft.footprint,
                fixed_sideboard,
                fixed_sideboard_footprint,
            )
            if resolved_pair_score is None:
                continue
            pair_score = resolved_pair_score
        distance = (
            math.dist((draft.item.x_mm, draft.item.y_mm), kitchen_local)
            if kitchen_local is not None
            else 0.0
        )
        eligible.append((draft, distance, pair_score))
    if not eligible:
        return []
    farthest_distance = max(distance for _draft, distance, _pair_score in eligible)
    return [
        replace(
            draft,
            score=(
                draft.score
                + int((farthest_distance - distance) * (
                    _DINING_SET_KITCHEN_PROXIMITY_SCORE_PER_MM
                    if _category_is(draft.item, "dining_set")
                    else _DINING_KITCHEN_PROXIMITY_SCORE_PER_MM
                ))
                + (_DINING_WALL_PREFERENCE_SCORE if draft.wall_aligned else 0)
                + pair_score
            ),
        )
        for draft, distance, pair_score in eligible
    ]


def _dependent_anchor_choices(
    slot: _LayoutSlot,
    slots: list[_LayoutSlot],
    fixed_by_slot: dict[str, FurnitureItem],
    fixed_geometries: dict[str, BaseGeometry],
    candidates_by_slot: dict[str, list[_PlacementCandidate]],
) -> list[_AnchorChoice]:
    anchor_categories_by_dependent = {
        "nightstand": {"bed", "children_bed"},
        "tv_stand": {"sofa"},
        "coffee_table": {"sofa"},
        "sideboard": _DINING_ROOT_CATEGORIES,
        "chair": {"coffee_table"},
    }
    if slot.required_category == "chair" and slot.zone != "living":
        return []
    anchor_categories = anchor_categories_by_dependent.get(slot.required_category or "")
    if anchor_categories is None:
        return []
    anchor_slot = next(
        (
            candidate_slot
            for candidate_slot in slots
            if candidate_slot.order < slot.order
            and candidate_slot.required_category in anchor_categories
        ),
        None,
    )
    if anchor_slot is None:
        return []
    fixed = fixed_by_slot.get(anchor_slot.slot_id)
    if fixed is not None:
        return [
            _AnchorChoice(
                item=fixed,
                footprint=fixed_geometries[anchor_slot.slot_id],
                candidate_id=None,
            )
        ]
    return [
        _AnchorChoice(
            item=candidate.item,
            footprint=candidate.footprint,
            candidate_id=candidate.option.candidate_id,
        )
        # 茶几的候选数高于主家具；沿用锚点预算，避免新增依赖放大求解开销。
        for candidate in candidates_by_slot.get(anchor_slot.slot_id, [])[:_CP_MAX_ANCHOR_CANDIDATES]
    ]


def _dependent_candidate_drafts(
    slot: _LayoutSlot,
    anchors: list[_AnchorChoice],
    walls: list,
    wall_surface_insets: list[float | None],
    ordered_walls: list[int],
    wall_window: list[bool],
    centroid: tuple[float, float],
    room_geometry: BaseGeometry,
    base_obstacles: list[BaseGeometry],
    budget: _CandidateGenerationBudget,
) -> list[_CandidateDraft]:
    if not anchors:
        return []
    drafts: list[_CandidateDraft] = []
    for anchor_rank, anchor in enumerate(anchors):
        anchor_obstacles = [*base_obstacles]
        if anchor.candidate_id is not None:
            anchor_obstacles.append(anchor.footprint)
        if slot.required_category == "nightstand":
            generated = _bedside_candidate_drafts(
                slot,
                anchor,
                anchor_rank,
                room_geometry,
                anchor_obstacles,
                budget,
            )
        elif slot.required_category == "coffee_table":
            generated = _coffee_table_candidate_drafts(
                slot,
                anchor,
                anchor_rank,
                room_geometry,
                anchor_obstacles,
                budget,
            )
        elif slot.required_category == "tv_stand":
            generated = _tv_candidate_drafts(
                slot,
                anchor,
                anchor_rank,
                walls,
                wall_surface_insets,
                ordered_walls,
                wall_window,
                centroid,
                room_geometry,
                anchor_obstacles,
                budget,
            )
        elif slot.required_category == "chair":
            generated = _living_chair_candidate_drafts(
                slot,
                anchor,
                anchor_rank,
                room_geometry,
                anchor_obstacles,
                budget,
            )
        else:
            generated = _sideboard_candidate_drafts(
                slot,
                anchor,
                anchor_rank,
                walls,
                wall_surface_insets,
                ordered_walls,
                wall_window,
                centroid,
                room_geometry,
                anchor_obstacles,
                budget,
            )
        drafts.extend(generated)
    return drafts


def _living_chair_candidate_drafts(
    slot: _LayoutSlot,
    anchor: _AnchorChoice,
    anchor_rank: int,
    room_geometry: BaseGeometry,
    obstacles: list[BaseGeometry],
    budget: _CandidateGenerationBudget,
) -> list[_CandidateDraft]:
    """茶几作为会客中心，座椅依附同一茶几候选，茶几继续依附沙发。"""

    theta = math.radians(anchor.item.orientation_deg)
    forward = (math.cos(theta), math.sin(theta))
    tangent = (-forward[1], forward[0])
    target = (anchor.item.x_mm, anchor.item.y_mm)
    drafts: list[_CandidateDraft] = []
    for dimension_rank, dimensions in enumerate(slot.dimensions):
        width, depth, _height = dimensions
        # 面向茶几时，座椅进深沿桌面横向展开。预留使用空间后构成连续会客区，
        # 不再将沙发全宽叠加进距离，长沙发也不会把座椅推到房间两端。
        side_distance = anchor.item.width_mm / 2 + depth / 2 + 600.0
        for side_rank, side in enumerate((1.0, -1.0)):
            for forward_rank, forward_adjustment in enumerate((0.0, 180.0, -180.0)):
                x_mm = (
                    target[0] + tangent[0] * side_distance * side + forward[0] * forward_adjustment
                )
                y_mm = (
                    target[1] + tangent[1] * side_distance * side + forward[1] * forward_adjustment
                )
                orientation = math.degrees(math.atan2(target[1] - y_mm, target[0] - x_mm))
                item = _new_candidate_item(
                    slot,
                    dimensions,
                    x_mm,
                    y_mm,
                    orientation,
                )
                footprint = _item_polygon(item)
                if not _candidate_geometry_is_valid(
                    footprint,
                    room_geometry,
                    obstacles,
                    budget,
                ):
                    continue
                drafts.append(
                    _CandidateDraft(
                        item=item,
                        footprint=footprint,
                        score=(
                            _slot_presence_score(slot)
                            + _dimension_score(slot, dimension_rank)
                            - anchor_rank * 50_000
                            - side_rank * 100
                            - forward_rank * 50
                        ),
                        requires_candidate_id=anchor.candidate_id,
                    )
                )
    return drafts


def _bedside_candidate_drafts(
    slot: _LayoutSlot,
    anchor: _AnchorChoice,
    anchor_rank: int,
    room_geometry: BaseGeometry,
    obstacles: list[BaseGeometry],
    budget: _CandidateGenerationBudget,
) -> list[_CandidateDraft]:
    theta = math.radians(anchor.item.orientation_deg)
    forward = (math.cos(theta), math.sin(theta))
    tangent = (-forward[1], forward[0])
    drafts: list[_CandidateDraft] = []
    for dimension_rank, dimensions in enumerate(slot.dimensions):
        width, depth, _height = dimensions
        lateral_offset = anchor.item.width_mm / 2 + width / 2 + _WALL_GAP_MM
        forward_offset = (depth - anchor.item.depth_mm) / 2
        for side_rank, side in enumerate((1.0, -1.0)):
            item = _new_candidate_item(
                slot,
                dimensions,
                anchor.item.x_mm + tangent[0] * lateral_offset * side + forward[0] * forward_offset,
                anchor.item.y_mm + tangent[1] * lateral_offset * side + forward[1] * forward_offset,
                anchor.item.orientation_deg,
            )
            footprint = _item_polygon(item)
            if not _candidate_geometry_is_valid(
                footprint,
                room_geometry,
                obstacles,
                budget,
            ):
                continue
            drafts.append(
                _CandidateDraft(
                    item=item,
                    footprint=footprint,
                    score=(
                        _slot_presence_score(slot)
                        + _dimension_score(slot, dimension_rank)
                        - anchor_rank * 50_000
                        - side_rank * 20
                    ),
                    requires_candidate_id=anchor.candidate_id,
                )
            )
    return drafts


def _coffee_table_candidate_drafts(
    slot: _LayoutSlot,
    anchor: _AnchorChoice,
    anchor_rank: int,
    room_geometry: BaseGeometry,
    obstacles: list[BaseGeometry],
    budget: _CandidateGenerationBudget,
) -> list[_CandidateDraft]:
    theta = math.radians(anchor.item.orientation_deg)
    forward = (math.cos(theta), math.sin(theta))
    tangent = (-forward[1], forward[0])
    drafts: list[_CandidateDraft] = []
    for dimension_rank, dimensions in enumerate(slot.dimensions):
        width, depth, _height = dimensions
        # 大会客组先留出更宽的组内间距；紧凑户型仍可选择 300 mm 回退。
        preferred_gap = min(550.0, max(400.0, anchor.item.width_mm * 0.15))
        base_distance = anchor.item.depth_mm / 2 + depth / 2 + preferred_gap
        sofa_shape = anchor.item.sofa_geometry
        lateral_center = 0.0
        if sofa_shape is not None:
            base_distance = (
                -sofa_shape.depth_mm / 2 + sofa_shape.main_depth_mm + depth / 2 + preferred_gap
            )
            lateral_center = (
                -sofa_shape.chaise_width_mm / 2
                if sofa_shape.chaise_side == "left" else sofa_shape.chaise_width_mm / 2
            )
        extra_distances = (0.0, 200.0, 300.0 - preferred_gap)
        if sofa_shape is not None:
            extra_distances += (sofa_shape.depth_mm - sofa_shape.main_depth_mm,)
        for extra_rank, extra in enumerate(extra_distances):
            for lateral_rank, lateral in enumerate((0.0, 200.0, -200.0)):
                lateral += lateral_center
                item = _new_candidate_item(
                    slot,
                    dimensions,
                    anchor.item.x_mm + forward[0] * (base_distance + extra) + tangent[0] * lateral,
                    anchor.item.y_mm + forward[1] * (base_distance + extra) + tangent[1] * lateral,
                    anchor.item.orientation_deg,
                )
                footprint = _item_polygon(item)
                if sofa_shape is not None and footprint.distance(anchor.footprint) < 299.0:
                    continue
                if not _candidate_geometry_is_valid(
                    footprint,
                    room_geometry,
                    obstacles,
                    budget,
                ):
                    continue
                drafts.append(
                    _CandidateDraft(
                        item=item,
                        footprint=footprint,
                        score=(
                            _slot_presence_score(slot)
                            + _dimension_score(slot, dimension_rank)
                            - anchor_rank * 50_000
                            - extra_rank * 2_000
                            - lateral_rank * 500
                        ),
                        requires_candidate_id=anchor.candidate_id,
                    )
                )
    return drafts


def _tv_candidate_drafts(
    slot: _LayoutSlot,
    anchor: _AnchorChoice,
    anchor_rank: int,
    walls: list,
    wall_surface_insets: list[float | None],
    ordered_walls: list[int],
    wall_window: list[bool],
    centroid: tuple[float, float],
    room_geometry: BaseGeometry,
    obstacles: list[BaseGeometry],
    budget: _CandidateGenerationBudget,
) -> list[_CandidateDraft]:
    sofa_theta = math.radians(anchor.item.orientation_deg)
    sofa_forward = (math.cos(sofa_theta), math.sin(sofa_theta))
    tv_wall_order = sorted(
        ordered_walls,
        key=lambda wall_index: (
            sofa_forward[0]
            * _inward_normal(
                walls[wall_index][0],
                walls[wall_index][1],
                centroid,
                room_geometry,
            )[0]
            + sofa_forward[1]
            * _inward_normal(
                walls[wall_index][0],
                walls[wall_index][1],
                centroid,
                room_geometry,
            )[1],
            _point_segment_distance(
                (anchor.item.x_mm, anchor.item.y_mm),
                walls[wall_index][0],
                walls[wall_index][1],
            ),
        ),
    )
    raw_drafts = _wall_candidate_drafts(
        slot,
        walls,
        tv_wall_order,
        wall_window,
        centroid,
        room_geometry,
        obstacles,
        budget,
        preferred_point=(anchor.item.x_mm, anchor.item.y_mm),
        wall_surface_insets=wall_surface_insets,
    )
    sofa_tangent = (-sofa_forward[1], sofa_forward[0])
    drafts: list[_CandidateDraft] = []
    for draft in raw_drafts:
        tv_theta = math.radians(draft.item.orientation_deg)
        tv_forward = (math.cos(tv_theta), math.sin(tv_theta))
        if sofa_forward[0] * tv_forward[0] + sofa_forward[1] * tv_forward[1] > -0.5:
            continue
        delta = (
            draft.item.x_mm - anchor.item.x_mm,
            draft.item.y_mm - anchor.item.y_mm,
        )
        forward_distance = delta[0] * sofa_forward[0] + delta[1] * sofa_forward[1]
        lateral_distance = abs(delta[0] * sofa_tangent[0] + delta[1] * sofa_tangent[1])
        # 用户已固定沙发时不应因为中心点距电视墙只差几十毫米就让整个保存失败；
        # 自动候选仍坚持 1.8m，固定锚点允许到 1.5m 的紧凑观看距离。
        minimum_forward_distance = max(
            1500.0 if anchor.candidate_id is None else _TV_MIN_CENTER_DISTANCE_MM,
            anchor.item.depth_mm / 2 + draft.item.depth_mm / 2 + 900.0,
        )
        if (
            forward_distance < minimum_forward_distance
            or forward_distance > _TV_MAX_CENTER_DISTANCE_MM
            # 凹形客餐厅的可用电视墙可能与沙发中心错开；保留“尽量同轴”的高额
            # 评分惩罚，但只在偏移超过半个沙发宽后判无效，避免规则本身制造无解。
            or lateral_distance > max(600.0, anchor.item.width_mm * 0.55)
        ):
            continue
        drafts.append(
            replace(
                draft,
                score=(
                    draft.score
                    - anchor_rank * 50_000
                    - int(lateral_distance * 20)
                    - int(abs(forward_distance - 3200.0) * 80)
                ),
                requires_candidate_id=anchor.candidate_id,
            )
        )
    return drafts


def _sideboard_candidate_drafts(
    slot: _LayoutSlot,
    anchor: _AnchorChoice,
    anchor_rank: int,
    walls: list,
    wall_surface_insets: list[float | None],
    ordered_walls: list[int],
    wall_window: list[bool],
    centroid: tuple[float, float],
    room_geometry: BaseGeometry,
    obstacles: list[BaseGeometry],
    budget: _CandidateGenerationBudget,
) -> list[_CandidateDraft]:
    near_wall_order = _walls_near_point(
        ordered_walls,
        walls,
        (anchor.item.x_mm, anchor.item.y_mm),
    )
    raw_drafts = _wall_candidate_drafts(
        slot,
        walls,
        near_wall_order,
        wall_window,
        centroid,
        room_geometry,
        obstacles,
        budget,
        preferred_point=(anchor.item.x_mm, anchor.item.y_mm),
        wall_surface_insets=wall_surface_insets,
    )
    drafts: list[_CandidateDraft] = []
    for draft in raw_drafts:
        pair_score = _dining_sideboard_pair_score(
            anchor.item,
            anchor.footprint,
            draft.item,
            draft.footprint,
        )
        if pair_score is None:
            continue
        drafts.append(
            replace(
                draft,
                score=draft.score - anchor_rank * 50_000 + pair_score,
                requires_candidate_id=anchor.candidate_id,
            )
        )
    return drafts


def _draft_sort_key(draft: _CandidateDraft) -> tuple:
    item = draft.item
    return (
        -draft.score,
        item.width_mm,
        item.depth_mm,
        round(item.orientation_deg, 6),
        round(item.x_mm, 6),
        round(item.y_mm, 6),
        draft.requires_candidate_id or "",
    )


def _spatially_diverse_drafts(
    drafts: list[_CandidateDraft],
    limit: int,
) -> list[_CandidateDraft]:
    """高分候选与最远点采样结合，避免截断后只剩中心或同一面墙。"""

    ordered = sorted(drafts, key=_draft_sort_key)
    best_by_cell: dict[tuple[int, int], _CandidateDraft] = {}
    for draft in ordered:
        item = draft.item
        cell = (
            int(math.floor(item.x_mm / 500.0)),
            int(math.floor(item.y_mm / 500.0)),
        )
        best_by_cell.setdefault(cell, draft)

    cell_drafts = list(best_by_cell.values())
    if len(cell_drafts) <= limit:
        return sorted(cell_drafts, key=_draft_sort_key)

    high_score_count = max(1, limit // 4)
    selected = sorted(cell_drafts, key=_draft_sort_key)[:high_score_count]
    selected_ids = {id(draft) for draft in selected}
    remaining = [draft for draft in cell_drafts if id(draft) not in selected_ids]
    while remaining and len(selected) < limit:
        next_draft = max(
            remaining,
            key=lambda draft: (
                min(
                    math.dist(
                        (draft.item.x_mm, draft.item.y_mm),
                        (chosen.item.x_mm, chosen.item.y_mm),
                    )
                    for chosen in selected
                ),
                draft.score,
                -draft.item.x_mm,
                -draft.item.y_mm,
            ),
        )
        selected.append(next_draft)
        remaining = [draft for draft in remaining if draft is not next_draft]
    return selected


def _tabletop_device_drafts(
    slot,
    facts,
    fixed,
    candidates,
    room_geometry,
    obstacles,
    budget,
    room_id,
):
    """每个真实支撑候选生成有限台面位置，并携带该候选的依赖和支撑高度。"""
    parent_id = facts.support_slot_id
    anchors = [
        (candidate.item, candidate.option.candidate_id)
        for candidate in candidates.get(parent_id, [])
    ]
    if parent_id in fixed:
        anchors.append((fixed[parent_id], None))
    drafts = []
    for support, candidate_id in anchors:
        try:
            validate_resolved_placement(
                support.required_category,
                mounting_mode=support.mounting_mode,
                base_elevation_mm=support.base_elevation_mm,
                height_mm=support.height_mm,
                support_slot_id=support.support_slot_id,
                placement_profile=support.placement_profile,
                placement_rule_version=support.placement_rule_version,
            )
        except PlacementResolutionError as exc:
            raise LayoutSolverError(
                "LAYOUT_PLACEMENT_UNRESOLVED",
                f"支撑未确认: {exc.message}",
                room_id=room_id,
            ) from exc
        evidence = replace(facts, support_top_elevation_mm=vertical_interval_mm(support)[1])
        support_footprint = _item_polygon(support)
        # 仅排除明确的支撑自身，墙、门、结构和其他固定家具继续参与检查。
        effective_obstacles = [
            o for o in obstacles if not (parent_id in fixed and o.equals(support_footprint))
        ]
        width, depth, height = slot.dimensions[0]
        for yaw in (support.orientation_deg, support.orientation_deg + 90):
            sideways = yaw != support.orientation_deg
            span_w, span_d = (depth, width) if sideways else (width, depth)
            if span_w > support.width_mm or span_d > support.depth_mm:
                continue
            edge_w = (support.width_mm - span_w) / 2
            edge_d = (support.depth_mm - span_d) / 2
            theta = math.radians(support.orientation_deg)
            nx, ny = math.cos(theta), math.sin(theta)
            for u, v in (
                (0, 0),
                (-edge_w, -edge_d),
                (-edge_w, edge_d),
                (edge_w, -edge_d),
                (edge_w, edge_d),
            ):
                item = _new_candidate_item(
                    slot,
                    (width, depth, height),
                    support.x_mm - ny * u + nx * v,
                    support.y_mm + nx * u + ny * v,
                    yaw,
                )
                try:
                    item = resolve_item_placement(item, evidence)
                except PlacementResolutionError as exc:
                    if exc.code == "ceiling_clearance_exceeded":
                        continue  # 其他较低的真实支撑候选仍可能可行。
                    raise LayoutSolverError(
                        "LAYOUT_PLACEMENT_UNRESOLVED",
                        f"{exc.code}: {exc.message}",
                        room_id=room_id,
                    ) from exc
                footprint = _item_polygon(item)
                if _candidate_geometry_is_valid(
                    footprint, room_geometry, effective_obstacles, budget
                ) and support_contact_is_valid(item, {parent_id: support}):
                    drafts.append(
                        _CandidateDraft(
                            item,
                            footprint,
                            _slot_presence_score(slot),
                            candidate_id,
                            placement_evidence=evidence,
                        )
                    )
    return drafts


def _finalize_slot_candidates(
    slot: _LayoutSlot,
    drafts: list[_CandidateDraft],
    *,
    room_key: str,
    area_m2: float,
    room_id: str,
    placement_evidence_by_slot: Mapping[str, PlacementEvidence] | None,
) -> list[_PlacementCandidate]:
    unique: dict[tuple, _CandidateDraft] = {}
    for draft in drafts:
        item = draft.item
        key = (
            round(item.x_mm, 3),
            round(item.y_mm, 3),
            item.width_mm,
            item.depth_mm,
            round(item.orientation_deg % 360.0, 3),
            draft.requires_candidate_id,
            tuple(member.slot_id for member in draft.dining_members),
        )
        existing = unique.get(key)
        if existing is None or draft.score > existing.score:
            unique[key] = draft
    if slot.required_category in {"sofa", "bed", "children_bed", *_DINING_ROOT_CATEGORIES}:
        limit = _CP_MAX_ANCHOR_CANDIDATES
    elif slot.required_category in {"nightstand", "tv_stand", "coffee_table", "sideboard", "chair"}:
        limit = _CP_MAX_DEPENDENT_CANDIDATES
    else:
        limit = _CP_MAX_CANDIDATES_PER_SLOT
    if any(draft.dining_members for draft in unique.values()):
        # 为每个座位数保留空间候选，不能让满座高分候选挤掉紧凑组的全部预算。
        seat_counts = sorted({len(d.dining_members) for d in unique.values()}, reverse=True)
        quota = max(1, limit // len(seat_counts))
        ordered = sorted(
            [
                draft
                for count in seat_counts
                for draft in _spatially_diverse_drafts(
                    [d for d in unique.values() if len(d.dining_members) == count],
                    quota,
                )
            ],
            key=_draft_sort_key,
        )[:limit]
    elif any(draft.placement_evidence is not None for draft in unique.values()):
        ordered = _round_robin_dependent_drafts(list(unique.values()), limit)
    elif slot.required_category in {"nightstand", "tv_stand", "coffee_table", "sideboard", "chair"}:
        ordered = _round_robin_dependent_drafts(list(unique.values()), limit)
    elif slot.required_category == "dining_set":
        ordered = _spatially_diverse_drafts(list(unique.values()), limit)
    elif slot.required and len(slot.dimensions) > 1:
        ordered = _dimension_diverse_drafts(
            slot,
            list(unique.values()),
            limit,
        )
    else:
        ordered = sorted(unique.values(), key=_draft_sort_key)[:limit]
    return [
        _placement_candidate_from_draft(
            slot,
            draft,
            index,
            room_key=room_key,
            area_m2=area_m2,
            room_id=room_id,
            placement_evidence_by_slot=placement_evidence_by_slot,
        )
        for index, draft in enumerate(ordered)
    ]


def _dining_candidate_drafts(
    drafts: list[_CandidateDraft],
    descriptor: "DiningGenerationInput",
    room_id: str,
    room_geometry: BaseGeometry,
    obstacles: list[BaseGeometry],
    window_obstacles: list[tuple[BaseGeometry, float]],
    budget: _CandidateGenerationBudget,
) -> list[_CandidateDraft]:
    """一个候选即完整餐组；净空与组外物体碰撞，绝不留下孤立椅子。"""
    from app.domains.rendering.dining_seating import seating_variants

    if descriptor.mode == "complete_set":
        result = []
        for draft in drafts:
            clearance = _item_use_clearance(draft.item, draft.footprint)
            if (
                clearance is not None
                and _candidate_geometry_is_valid(draft.footprint, room_geometry, obstacles, budget)
                and _candidate_geometry_is_valid(
                    _use_clearance_for_validation(clearance), room_geometry, obstacles, budget,
                )
                and not _item_blocks_window(draft.item, draft.footprint, window_obstacles)
            ):
                result.append(replace(draft, dining_clearance=clearance))
        return result
    if descriptor.mode == "unavailable":
        return []
    result = []
    # 与现有锚点上限同源，不在每个模型/座位数量上无限放大候选池。
    for draft in _spatially_diverse_drafts(drafts, _CP_MAX_ANCHOR_CANDIDATES):
        budget.consume()
        try:
            variants = seating_variants(
                draft.item,
                descriptor.chair_dimensions,
                descriptor.geometry,
                room_id=room_id,
            )
        except ValueError as exc:
            raise LayoutSolverError("LAYOUT_DINING_UNRESOLVED", str(exc), room_id=room_id) from exc
        for variant in variants:
            budget.consume(len(variant.chairs) + 1)
            members = tuple(
                replace(
                    member,
                    group_id=draft.item.group_id,
                    parent_slot_id=draft.item.slot_id,
                    seat_index=index,
                    dining_rule_version="dining-group-v1",
                )
                for member, index in zip(variant.chairs, variant.seat_indices, strict=True)
            )
            body = unary_union([draft.footprint, *(_item_polygon(m) for m in members)])
            clearance = unary_union(variant.pullback_footprints)
            if not _candidate_geometry_is_valid(body, room_geometry, obstacles, budget):
                continue
            if not clearance.is_empty and not _candidate_geometry_is_valid(
                clearance,
                room_geometry,
                obstacles,
                budget,
            ):
                continue
            if any(_item_blocks_window(m, _item_polygon(m), window_obstacles) for m in members):
                continue
            result.append(
                replace(
                    draft,
                    footprint=body,
                    dining_members=members,
                    dining_clearance=clearance,
                    score=draft.score + len(members) * 100_000,
                )
            )
    return result


def _dimension_diverse_drafts(
    slot: _LayoutSlot,
    drafts: list[_CandidateDraft],
    limit: int,
) -> list[_CandidateDraft]:
    """给每个等比尺寸档保底，同时把多数名额留给全局高质量候选。"""

    grouped: dict[tuple[int, int, int], list[_CandidateDraft]] = {
        dimensions: [] for dimensions in slot.dimensions
    }
    for draft in drafts:
        dimensions = (
            draft.item.width_mm,
            draft.item.depth_mm,
            draft.item.height_mm,
        )
        grouped.setdefault(dimensions, []).append(draft)
    groups = [grouped[dimensions] for dimensions in slot.dimensions if grouped.get(dimensions)]
    reserved_per_group = max(1, min(4, limit // max(1, len(groups))))
    reserved = [
        draft
        for values in groups
        for draft in _spatially_diverse_drafts(values, reserved_per_group)
    ]
    reserved_ids = {id(draft) for draft in reserved}
    remaining = sorted(
        (draft for draft in drafts if id(draft) not in reserved_ids),
        key=_draft_sort_key,
    )
    return sorted(
        [*reserved, *remaining[: max(0, limit - len(reserved))]],
        key=_draft_sort_key,
    )


def _placement_candidate_from_draft(
    slot: _LayoutSlot,
    draft: _CandidateDraft,
    index: int,
    *,
    room_key: str,
    area_m2: float,
    room_id: str,
    placement_evidence_by_slot: Mapping[str, PlacementEvidence] | None,
) -> _PlacementCandidate:
    item = _resolve_layout_item_placement(
        draft.item,
        room_id=room_id,
        placement_evidence_by_slot=(
            {slot.slot_id: draft.placement_evidence}
            if draft.placement_evidence is not None
            else placement_evidence_by_slot
        ),
    )
    use_clearance = (
        draft.dining_clearance
        if draft.dining_clearance is not None
        else _item_use_clearance(
            item,
            draft.footprint,
            room_key=room_key,
            area_m2=area_m2,
        )
    )
    if draft.rear_clearance is not None:
        use_clearance = (
            use_clearance.union(draft.rear_clearance)
            if use_clearance is not None else draft.rear_clearance
        )
    collision_geometry = (
        draft.footprint.union(use_clearance) if use_clearance is not None else draft.footprint
    )
    return _PlacementCandidate(
        free_standing_sofa=draft.rear_clearance is not None,
        option=CpSatPlacementCandidate(
            candidate_id=f"{slot.slot_id}@{index}",
            slot_id=slot.slot_id,
            score=max(1, draft.score - index),
            area_mm2=round(draft.footprint.area),
            requires_candidate_id=draft.requires_candidate_id,
        ),
        item=item,
        footprint=draft.footprint,
        use_clearance=use_clearance,
        bounds=collision_geometry.bounds,
        dining_members=draft.dining_members,
    )


def _round_robin_dependent_drafts(
    drafts: list[_CandidateDraft],
    limit: int,
) -> list[_CandidateDraft]:
    """每个锚点轮流保留候选，避免全被少数高分锚点占满。"""

    grouped: dict[str, list[_CandidateDraft]] = {}
    for draft in drafts:
        grouped.setdefault(draft.requires_candidate_id or "__fixed__", []).append(draft)
    for values in grouped.values():
        values.sort(key=_draft_sort_key)
    group_order = sorted(
        grouped,
        key=lambda key: (_draft_sort_key(grouped[key][0]), key),
    )
    selected: list[_CandidateDraft] = []
    rank = 0
    while len(selected) < limit:
        added = False
        for key in group_order:
            values = grouped[key]
            if rank >= len(values):
                continue
            selected.append(values[rank])
            added = True
            if len(selected) >= limit:
                break
        if not added:
            break
        rank += 1
    return selected


def _candidate_conflicts(
    candidates_by_slot: dict[str, list[_PlacementCandidate]],
    budget: _CandidateGenerationBudget,
    *,
    room_key: str,
    area_m2: float,
) -> set[tuple[str, str]]:
    conflicts: set[tuple[str, str]] = set()
    slot_ids = list(candidates_by_slot)
    for first_index, first_slot_id in enumerate(slot_ids):
        for second_slot_id in slot_ids[first_index + 1 :]:
            for first in candidates_by_slot[first_slot_id]:
                for second in candidates_by_slot[second_slot_id]:
                    budget.consume()
                    ids = sorted((first.option.candidate_id, second.option.candidate_id))
                    if _candidates_violate_functional_relation(
                        first,
                        second,
                        room_key=room_key,
                        area_m2=area_m2,
                    ):
                        conflicts.add((ids[0], ids[1]))
                        continue
                    # 候选冲突是热路径；缓存 bbox 先做纯 Python 排除，只有 bbox
                    # 真正相交时才进入 Shapely 精确面积计算。
                    if not _bounds_have_area_overlap(first.bounds, second.bounds):
                        continue
                    if (
                        first.use_clearance is not None
                        and _clearance_can_block(first.item, second.item)
                        and _has_area_overlap(first.use_clearance, second.footprint)
                    ) or (
                        second.use_clearance is not None
                        and _clearance_can_block(second.item, first.item)
                        and _has_area_overlap(second.use_clearance, first.footprint)
                    ):
                        conflicts.add((ids[0], ids[1]))
                        continue
                    if first.footprint.intersection(second.footprint).area <= _CP_AREA_EPSILON:
                        continue
                    if not _candidate_bodies_collide(first, second):
                        continue
                    conflicts.add((ids[0], ids[1]))
    return conflicts


def _candidate_bodies_collide(first: _PlacementCandidate, second: _PlacementCandidate) -> bool:
    if not first.dining_members and not second.dining_members:
        return _items_have_forbidden_collision(first.item, second.item)
    return any(
        _items_have_forbidden_collision(a, b)
        and _has_area_overlap(_item_polygon(a), _item_polygon(b))
        for a in (first.item, *first.dining_members)
        for b in (second.item, *second.dining_members)
    )


def _item_is_attached_to_wall_surface(
    item: FurnitureItem,
    walls: list[tuple[tuple[float, float], tuple[float, float]]],
    wall_surface_insets: list[float | None],
    room_geometry: BaseGeometry,
) -> bool:
    """终检家具后沿是否贴在墙体内表面，而不是墙中心线或墙体内部。"""

    theta = math.radians(item.orientation_deg)
    forward = (math.cos(theta), math.sin(theta))
    rear_center = (
        item.x_mm - forward[0] * item.depth_mm / 2,
        item.y_mm - forward[1] * item.depth_mm / 2,
    )
    centroid_geometry = room_geometry.centroid
    if not room_geometry.covers(centroid_geometry):
        centroid_geometry = room_geometry.representative_point()
    centroid = (centroid_geometry.x, centroid_geometry.y)
    for wall_index, (first, second) in enumerate(walls):
        length = math.dist(first, second)
        if length <= 1e-6:
            continue
        inward = _inward_normal(first, second, centroid, room_geometry)
        if forward[0] * inward[0] + forward[1] * inward[1] < 0.999:
            continue
        tangent = (
            (second[0] - first[0]) / length,
            (second[1] - first[1]) / length,
        )
        along = (rear_center[0] - first[0]) * tangent[0] + (rear_center[1] - first[1]) * tangent[1]
        if along < -0.1 or along > length + 0.1:
            continue
        actual_inset = (rear_center[0] - first[0]) * inward[0] + (
            rear_center[1] - first[1]
        ) * inward[1]
        expected_inset = _resolved_wall_surface_inset(
            _category_code_for_item(item),
            wall_surface_insets[wall_index],
        )
        if abs(actual_inset - expected_inset) <= 0.1:
            return True
    return False


def _validate_fixed_item_geometry(
    room_id: str,
    room_geometry: BaseGeometry,
    fixed_items: dict[str, FurnitureItem],
    fixed_geometries: dict[str, BaseGeometry],
    wall_body_geometries: list[BaseGeometry],
    structural_geometries: list[BaseGeometry] | None = None,
) -> None:
    """固定家具也必须经过终态几何校验。

    固定项允许用户保留门区和家具之间的重叠意图，但不能越界或穿墙。
    """

    for slot_id, footprint in fixed_geometries.items():
        item = fixed_items[slot_id]
        if not room_geometry.covers(footprint):
            raise LayoutSolverError(
                "LAYOUT_GEOMETRY_VALIDATION_FAILED",
                f"{item.name}固定摆位超出空间边界，请调整后重试",
                room_id=room_id,
            )
        if any(_has_area_overlap(footprint, wall_body) for wall_body in wall_body_geometries):
            raise LayoutSolverError(
                "LAYOUT_GEOMETRY_VALIDATION_FAILED",
                f"{item.name}固定摆位进入墙体范围，请调整后重试",
                room_id=room_id,
            )
        if any(_has_area_overlap(footprint, obstacle) for obstacle in structural_geometries or []):
            raise LayoutSolverError(
                "LAYOUT_GEOMETRY_VALIDATION_FAILED",
                f"{item.name}固定摆位进入柱子或楼板洞范围，请调整后重试",
                room_id=room_id,
            )


def _validate_cp_sat_solution(
    room_id: str,
    room_geometry: BaseGeometry,
    door_geometries: list[BaseGeometry],
    fixed_geometries: dict[str, BaseGeometry],
    selected: list[_PlacementCandidate],
    walls: list[tuple[tuple[float, float], tuple[float, float]]],
    wall_surface_insets: list[float | None],
    wall_body_geometries: list[BaseGeometry],
    *,
    fixed_items: dict[str, FurnitureItem] | None = None,
    structural_geometries: list[BaseGeometry] | None = None,
    window_obstacles: list[tuple[BaseGeometry, float]] | None = None,
    allow_door_use_clearance_overlap: bool = False,
) -> None:
    resolved_items = [*(fixed_items or {}).values(), *(candidate.item for candidate in selected)]
    items_by_slot = {item.slot_id: item for item in resolved_items}
    if any(not support_contact_is_valid(item, items_by_slot) for item in resolved_items):
        raise LayoutSolverError(
            "LAYOUT_GEOMETRY_VALIDATION_FAILED",
            "台面依附家具缺少有效支撑或处于悬空状态，未生成不安全结果",
            room_id=room_id,
        )
    for candidate in selected:
        if any(
            _has_area_overlap(candidate.footprint, obstacle)
            for obstacle in structural_geometries or []
        ):
            raise LayoutSolverError(
                "LAYOUT_GEOMETRY_VALIDATION_FAILED",
                f"{candidate.item.name}进入柱子或楼板洞范围，未生成不安全结果",
                room_id=room_id,
            )
        if _item_blocks_window(candidate.item, candidate.footprint, window_obstacles or []):
            raise LayoutSolverError(
                "LAYOUT_GEOMETRY_VALIDATION_FAILED",
                f"{candidate.item.name}遮挡窗户，未生成不可用结果",
                room_id=room_id,
            )
        if not room_geometry.covers(candidate.footprint):
            raise LayoutSolverError(
                "LAYOUT_GEOMETRY_VALIDATION_FAILED",
                "家具布局超出空间边界，未生成不安全结果",
                room_id=room_id,
            )
        if any(
            _has_area_overlap(candidate.footprint, wall_body) for wall_body in wall_body_geometries
        ):
            raise LayoutSolverError(
                "LAYOUT_GEOMETRY_VALIDATION_FAILED",
                f"{candidate.item.name}进入墙体范围，未生成穿墙布局",
                room_id=room_id,
            )
        if any(_has_area_overlap(candidate.footprint, door) for door in door_geometries):
            raise LayoutSolverError(
                "LAYOUT_GEOMETRY_VALIDATION_FAILED",
                "家具布局占用了门口通道，未生成不安全结果",
                room_id=room_id,
            )
        if any(
            _has_area_overlap(candidate.footprint, fixed)
            and _items_have_forbidden_collision(
                candidate.item,
                (fixed_items or {}).get(slot_id, candidate.item),
            )
            for slot_id, fixed in fixed_geometries.items()
        ):
            raise LayoutSolverError(
                "LAYOUT_GEOMETRY_VALIDATION_FAILED",
                "自动布局与已固定家具冲突，请调整固定家具后重试",
                room_id=room_id,
            )
        if candidate.use_clearance is not None:
            validation_clearance = _use_clearance_for_validation(
                candidate.use_clearance,
            )
            if not room_geometry.covers(validation_clearance):
                raise LayoutSolverError(
                    "LAYOUT_GEOMETRY_VALIDATION_FAILED",
                    "家具使用净空超出空间边界，未生成不可用结果",
                    room_id=room_id,
                )
            overlaps_door = not allow_door_use_clearance_overlap and any(
                _has_area_overlap(validation_clearance, door) for door in door_geometries
            )
            overlaps_fixed = any(
                _has_area_overlap(validation_clearance, fixed)
                for fixed in fixed_geometries.values()
            )
            overlaps_structure = any(
                _has_area_overlap(validation_clearance, obstacle)
                for obstacle in [*wall_body_geometries, *(structural_geometries or [])]
            )
            if overlaps_door or overlaps_fixed or overlaps_structure:
                raise LayoutSolverError(
                    "LAYOUT_GEOMETRY_VALIDATION_FAILED",
                    "家具使用净空占用了门区、结构或固定家具，未生成不可用结果",
                    room_id=room_id,
                )
        if (
            candidate.item.role in _WALL_ROLES
            and not _category_is(candidate.item, "nightstand")
            and not (candidate.free_standing_sofa and _category_is(candidate.item, "sofa"))
            and not _item_is_attached_to_wall_surface(
                candidate.item,
                walls,
                wall_surface_insets,
                room_geometry,
            )
        ):
            raise LayoutSolverError(
                "LAYOUT_GEOMETRY_VALIDATION_FAILED",
                f"{candidate.item.name}未贴合墙体内表面，未生成悬空或穿墙布局",
                room_id=room_id,
            )
    for first_index, first in enumerate(selected):
        for second in selected[first_index + 1 :]:
            has_footprint_overlap = _has_area_overlap(first.footprint, second.footprint)
            if has_footprint_overlap and _candidate_bodies_collide(first, second):
                raise LayoutSolverError(
                    "LAYOUT_GEOMETRY_VALIDATION_FAILED",
                    "家具布局存在碰撞，未生成不安全结果",
                    room_id=room_id,
                )
            if (
                first.use_clearance is not None
                and _clearance_can_block(first.item, second.item)
                and _has_area_overlap(first.use_clearance, second.footprint)
            ) or (
                second.use_clearance is not None
                and _clearance_can_block(second.item, first.item)
                and _has_area_overlap(second.use_clearance, first.footprint)
            ):
                raise LayoutSolverError(
                    "LAYOUT_GEOMETRY_VALIDATION_FAILED",
                    "家具布局侵占了必要使用净空，未生成不可用结果",
                    room_id=room_id,
                )


def _fits(aabb: tuple[float, ...], polygon: list, room_box: tuple, placed: list) -> bool:
    """占位合法:在多边形内(凹房正确)+ 不与已放置/门通道重叠。"""
    return (
        _within(aabb, room_box)
        and _polygon_contains_aabb(aabb, polygon)
        and not any(_overlap(aabb, p) for p in placed)
    )


def _place_wall(
    width: int,
    depth: int,
    wall_order: list[int],
    walls: list,
    centroid: tuple[float, float],
    polygon: list,
    room_box: tuple[float, float, float, float],
    placed: list,
    preferred_point: tuple[float, float] | None = None,
) -> tuple[float, float, float, tuple] | None:
    """靠墙家具：可围绕功能区投影点双向扫描，避免总从墙端开始堆放。"""
    for wi in wall_order:
        a, b = walls[wi]
        seg_len = math.dist(a, b)
        if seg_len < width:
            continue
        dx, dy = (b[0] - a[0]) / seg_len, (b[1] - a[1]) / seg_len
        nx, ny = _inward_normal(a, b, centroid)
        orientation = math.degrees(math.atan2(ny, nx))
        if preferred_point is None:
            along_candidates = [
                width / 2 + offset
                for offset in range(0, int(seg_len - width) + 1, int(_SCAN_STEP_MM))
            ]
        else:
            projected = (preferred_point[0] - a[0]) * dx + (preferred_point[1] - a[1]) * dy
            preferred_along = min(max(projected, width / 2), seg_len - width / 2)
            along_candidates = []
            seen: set[float] = set()
            offset = 0.0
            while offset <= seg_len + 1e-6:
                for signed in (0.0,) if offset == 0 else (offset, -offset):
                    along = min(
                        max(preferred_along + signed, width / 2),
                        seg_len - width / 2,
                    )
                    rounded = round(along, 6)
                    if rounded not in seen:
                        seen.add(rounded)
                        along_candidates.append(along)
                offset += _SCAN_STEP_MM
        for along in along_candidates:
            wall_pt = (a[0] + dx * along, a[1] + dy * along)
            cx = wall_pt[0] + nx * (depth / 2 + _WALL_GAP_MM)
            cy = wall_pt[1] + ny * (depth / 2 + _WALL_GAP_MM)
            aabb = _item_aabb(cx, cy, width, depth, orientation)
            if _fits(aabb, polygon, room_box, placed):
                return cx, cy, orientation, aabb
    return None


def _place_central(
    width: int,
    depth: int,
    centroid: tuple[float, float],
    polygon: list,
    room_box: tuple[float, float, float, float],
    placed: list,
) -> tuple[float, float, float, tuple] | None:
    """central 家具(茶几/餐桌):置质心附近,螺旋找首个合法位。朝向 0。"""
    for radius in range(0, 3000, int(_SCAN_STEP_MM)):
        for angle in range(0, 360, 45) if radius else (0,):
            cx = centroid[0] + radius * math.cos(math.radians(angle))
            cy = centroid[1] + radius * math.sin(math.radians(angle))
            aabb = _item_aabb(cx, cy, width, depth, 0.0)
            if _fits(aabb, polygon, room_box, placed):
                return cx, cy, 0.0, aabb
    return None


# ---------------------------------------------------------------------------
# RULESET 9 语义组摆位:客厅组、餐厅组与卧室床组
# ---------------------------------------------------------------------------


def _place_against_wall(
    width: int,
    depth: int,
    a: tuple[float, float],
    b: tuple[float, float],
    along: float,
    centroid: tuple[float, float],
    polygon: list,
    room_box: tuple[float, float, float, float],
    placed: list,
) -> tuple[float, float, float, tuple] | None:
    """把靠墙件放到墙段 a→b 的 along 处(沿墙距离),背靠墙。"""
    seg_len = math.dist(a, b)
    if seg_len + 1e-6 < width:
        return None
    dxw, dyw = (b[0] - a[0]) / seg_len, (b[1] - a[1]) / seg_len
    nx, ny = _inward_normal(a, b, centroid)
    orientation = math.degrees(math.atan2(ny, nx))
    along = min(max(along, width / 2), seg_len - width / 2)
    wall_pt = (a[0] + dxw * along, a[1] + dyw * along)
    cx = wall_pt[0] + nx * (depth / 2 + _WALL_GAP_MM)
    cy = wall_pt[1] + ny * (depth / 2 + _WALL_GAP_MM)
    aabb = _item_aabb(cx, cy, width, depth, orientation)
    if _fits(aabb, polygon, room_box, placed):
        return cx, cy, orientation, aabb
    return None


def _facing_sofa_wall_candidates(
    sofa: FurnitureItem,
    walls: list,
    centroid: tuple[float, float],
) -> list[tuple[float, int, float]]:
    """沙发对面墙,按到沙发的距离排序。返回 (距离, 墙下标, 投影比例 t)。"""
    theta = math.radians(sofa.orientation_deg)
    fx, fy = math.cos(theta), math.sin(theta)
    candidates: list[tuple[float, int, float]] = []
    for wi, (a, b) in enumerate(walls):
        nx, ny = _inward_normal(a, b, centroid)
        if fx * nx + fy * ny > -0.5:
            continue
        dxw, dyw = b[0] - a[0], b[1] - a[1]
        seg2 = dxw * dxw + dyw * dyw
        if seg2 < 1e-9:
            continue
        t = max(0.0, min(1.0, ((sofa.x_mm - a[0]) * dxw + (sofa.y_mm - a[1]) * dyw) / seg2))
        proj = (a[0] + dxw * t, a[1] + dyw * t)
        candidates.append((math.dist((sofa.x_mm, sofa.y_mm), proj), wi, t))
    candidates.sort()
    return candidates


def _extend_collinear_wall(
    walls: list,
    wi: int,
    centroid: tuple[float, float],
) -> tuple[tuple[float, float], tuple[float, float]]:
    """把与墙 wi 共线、同内法向的相邻段并成一条视觉墙(户型轮廓常在门垛打断)。"""
    a, b = walls[wi]
    nx, ny = _inward_normal(a, b, centroid)
    n_walls = len(walls)

    def can_merge(p0: tuple[float, float], p1: tuple[float, float]) -> bool:
        mx, my = _inward_normal(p0, p1, centroid)
        if mx * nx + my * ny < 0.985:
            return False
        dist0 = abs((p0[0] - a[0]) * nx + (p0[1] - a[1]) * ny)
        dist1 = abs((p1[0] - a[0]) * nx + (p1[1] - a[1]) * ny)
        return dist0 <= 40.0 and dist1 <= 40.0

    start, end = a, b
    prev = (wi - 1) % n_walls
    for _ in range(n_walls - 1):
        p0, p1 = walls[prev]
        if math.dist(p1, start) > 1.0 or not can_merge(p0, p1):
            break
        start = p0
        prev = (prev - 1) % n_walls
    nxt = (wi + 1) % n_walls
    for _ in range(n_walls - 1):
        p0, p1 = walls[nxt]
        if math.dist(p0, end) > 1.0 or not can_merge(p0, p1):
            break
        end = p1
        nxt = (nxt + 1) % n_walls
    return start, end


def _blocked_along_wall(
    a: tuple[float, float],
    b: tuple[float, float],
    depth: int,
    centroid: tuple[float, float],
    placed: list,
) -> list[tuple[float, float]]:
    """门洞/已放件在电视柜贴墙条带上的沿墙占用区间。"""
    seg_len = math.dist(a, b)
    if seg_len < 1e-9:
        return []
    ux, uy = (b[0] - a[0]) / seg_len, (b[1] - a[1]) / seg_len
    nx, ny = _inward_normal(a, b, centroid)
    strip = depth + _WALL_GAP_MM + 1.0
    blocked: list[tuple[float, float]] = []
    for obs in placed:
        minx, miny, maxx, maxy = obs
        alongs: list[float] = []
        perps: list[float] = []
        for px, py in ((minx, miny), (maxx, miny), (maxx, maxy), (minx, maxy)):
            dx, dy = px - a[0], py - a[1]
            alongs.append(dx * ux + dy * uy)
            perps.append(dx * nx + dy * ny)
        if max(perps) < -1.0 or min(perps) > strip:
            continue
        start = max(0.0, min(alongs))
        end = min(seg_len, max(alongs))
        if end - start > 1.0:
            blocked.append((start, end))
    return blocked


def _free_spans_along_wall(
    seg_len: float,
    blocked: list[tuple[float, float]],
    inset: float,
) -> list[tuple[float, float]]:
    """从墙段去掉占用,返回按长度降序的可摆区间。"""
    lo, hi = inset, seg_len - inset
    if hi - lo < 400:
        lo, hi = 0.0, seg_len
    spans = [(lo, hi)]
    for b0, b1 in blocked:
        nxt: list[tuple[float, float]] = []
        for a0, a1 in spans:
            if b1 <= a0 or b0 >= a1:
                nxt.append((a0, a1))
                continue
            if b0 > a0:
                nxt.append((a0, min(b0, a1)))
            if b1 < a1:
                nxt.append((max(b1, a0), a1))
        spans = nxt
    usable = [(s0, s1) for s0, s1 in spans if s1 - s0 >= 400]
    usable.sort(key=lambda span: span[1] - span[0], reverse=True)
    return usable


def _place_tv_cabinet_aligned(
    min_width: int,
    depth: int,
    sofa: FurnitureItem,
    walls: list,
    centroid: tuple[float, float],
    polygon: list,
    room_box: tuple[float, float, float, float],
    placed: list,
) -> tuple[float, float, float, tuple, int] | None:
    """电视柜位于沙发对面并保持同轴；尺寸由等比候选统一决定。"""
    for _, wi, _t in _facing_sofa_wall_candidates(sofa, walls, centroid):
        a, b = _extend_collinear_wall(walls, wi, centroid)
        seg_len = math.dist(a, b)
        if seg_len < 400:
            continue
        ux, uy = (b[0] - a[0]) / seg_len, (b[1] - a[1]) / seg_len
        target_along = (sofa.x_mm - a[0]) * ux + (sofa.y_mm - a[1]) * uy
        blocked = _blocked_along_wall(a, b, depth, centroid, placed)
        for s0, s1 in _free_spans_along_wall(seg_len, blocked, _WALL_GAP_MM):
            available = int(s1 - s0)
            if available < min_width:
                continue
            along = min(
                max(target_along, s0 + min_width / 2),
                s1 - min_width / 2,
            )
            placed_item = _place_against_wall(
                min_width, depth, a, b, along, centroid, polygon, room_box, placed
            )
            if placed_item is not None:
                cx, cy, orientation, aabb = placed_item
                return cx, cy, orientation, aabb, min_width
    fallback = _place_facing_sofa(
        min_width, depth, sofa, walls, centroid, polygon, room_box, placed
    )
    if fallback is None:
        return None
    cx, cy, orientation, aabb = fallback
    return cx, cy, orientation, aabb, min_width


def _place_facing_sofa(
    width: int,
    depth: int,
    sofa: FurnitureItem,
    walls: list,
    centroid: tuple[float, float],
    polygon: list,
    room_box: tuple[float, float, float, float],
    placed: list,
) -> tuple[float, float, float, tuple] | None:
    """电视柜:沙发对面的墙(墙面朝向与沙发正面相对),正对沙发中心处优先,
    自投影点沿墙双向扫描。"""
    theta = math.radians(sofa.orientation_deg)
    fx, fy = math.cos(theta), math.sin(theta)
    candidates: list[tuple[float, int, float]] = []
    for wi, (a, b) in enumerate(walls):
        nx, ny = _inward_normal(a, b, centroid)
        if fx * nx + fy * ny > -0.5:  # 墙内法向须与沙发朝向相对
            continue
        dxw, dyw = b[0] - a[0], b[1] - a[1]
        seg2 = dxw * dxw + dyw * dyw
        if seg2 < 1e-9:
            continue
        t = max(0.0, min(1.0, ((sofa.x_mm - a[0]) * dxw + (sofa.y_mm - a[1]) * dyw) / seg2))
        proj = (a[0] + dxw * t, a[1] + dyw * t)
        candidates.append((math.dist((sofa.x_mm, sofa.y_mm), proj), wi, t))
    candidates.sort()

    for _, wi, t in candidates:
        a, b = walls[wi]
        seg_len = math.dist(a, b)
        if seg_len < width:
            continue
        dxw, dyw = (b[0] - a[0]) / seg_len, (b[1] - a[1]) / seg_len
        nx, ny = _inward_normal(a, b, centroid)
        orientation = math.degrees(math.atan2(ny, nx))
        half = width / 2
        center_along = t * seg_len
        offset = 0.0
        while offset <= seg_len:
            for signed in (offset,) if offset == 0 else (offset, -offset):
                along = min(max(center_along + signed, half), seg_len - half)
                wall_pt = (a[0] + dxw * along, a[1] + dyw * along)
                cx = wall_pt[0] + nx * (depth / 2 + _WALL_GAP_MM)
                cy = wall_pt[1] + ny * (depth / 2 + _WALL_GAP_MM)
                aabb = _item_aabb(cx, cy, width, depth, orientation)
                if _fits(aabb, polygon, room_box, placed):
                    return cx, cy, orientation, aabb
            offset += _SCAN_STEP_MM
    return None


def _place_front_of_sofa(
    width: int,
    depth: int,
    sofa: FurnitureItem,
    polygon: list,
    room_box: tuple[float, float, float, float],
    placed: list,
) -> tuple[float, float, float, tuple] | None:
    """茶几:沙发正前方(留过腿间距),放不下沿正面方向后退/横向微调。"""
    theta = math.radians(sofa.orientation_deg)
    fx, fy = math.cos(theta), math.sin(theta)
    tx, ty = -fy, fx
    base = sofa.depth_mm / 2 + depth / 2 + 300.0
    for extra in range(0, 1600, int(_SCAN_STEP_MM)):
        for lateral in (0.0, 150.0, -150.0, 300.0, -300.0):
            cx = sofa.x_mm + fx * (base + extra) + tx * lateral
            cy = sofa.y_mm + fy * (base + extra) + ty * lateral
            aabb = _item_aabb(cx, cy, width, depth, sofa.orientation_deg)
            if _fits(aabb, polygon, room_box, placed):
                return cx, cy, sofa.orientation_deg, aabb
    return None


def _place_beside_bed(
    width: int,
    depth: int,
    bed: FurnitureItem,
    polygon: list,
    room_box: tuple[float, float, float, float],
    placed: list,
) -> tuple[float, float, float, tuple] | None:
    """床头柜：与床共用床头墙，依次尝试床的两侧，不允许退化成孤立墙柜。"""

    theta = math.radians(bed.orientation_deg)
    fx, fy = math.cos(theta), math.sin(theta)
    tx, ty = -fy, fx
    lateral_offset = bed.width_mm / 2 + width / 2 + _WALL_GAP_MM
    # orientation 指向房间内部；按进深差修正中心后，床与柜的背面落在同一墙线上。
    forward_offset = (depth - bed.depth_mm) / 2
    for side in (1.0, -1.0):
        cx = bed.x_mm + tx * lateral_offset * side + fx * forward_offset
        cy = bed.y_mm + ty * lateral_offset * side + fy * forward_offset
        aabb = _item_aabb(cx, cy, width, depth, bed.orientation_deg)
        if _fits(aabb, polygon, room_box, placed):
            return cx, cy, bed.orientation_deg, aabb
    return None


def _place_biased_central(
    width: int,
    depth: int,
    centroid: tuple[float, float],
    kitchen_local: tuple[float, float],
    polygon: list,
    room_box: tuple[float, float, float, float],
    placed: list,
) -> tuple[float, float, float, tuple] | None:
    """餐桌:锚点自质心向厨房方向偏置(餐区靠近厨房),再走螺旋扫描。"""
    dx = kitchen_local[0] - centroid[0]
    dy = kitchen_local[1] - centroid[1]
    dist = math.hypot(dx, dy)
    anchor = centroid
    if dist > 1e-6:
        span = min(room_box[2] - room_box[0], room_box[3] - room_box[1])
        pull = min(dist, span * 0.3)
        anchor = (centroid[0] + dx / dist * pull, centroid[1] + dy / dist * pull)
    return _place_central(width, depth, anchor, polygon, room_box, placed)


def _walls_near_point(ordered: list[int], walls: list, point: tuple[float, float]) -> list[int]:
    """墙序按到给定点的距离重排(餐边柜就近餐桌)。"""
    return sorted(
        ordered,
        key=lambda wi: _point_segment_distance(point, walls[wi][0], walls[wi][1]),
    )


# ---------------------------------------------------------------------------
# OPT2-2 约束工具:开口关联墙、门通道、角色偏好、多边形内检测
# ---------------------------------------------------------------------------


def _localize_wall_segments(
    source_walls: list,
    ox: float,
    oy: float,
) -> list[tuple[tuple[float, float], tuple[float, float], float]]:
    """把结构墙中心线转为房间局部线段，并保留真实墙厚。"""

    segments: list[tuple[tuple[float, float], tuple[float, float], float]] = []
    for wall in source_walls:
        points = list(getattr(wall, "points", None) or [])
        raw_thickness = getattr(wall, "thickness", None)
        thickness = (
            float(raw_thickness)
            if raw_thickness is not None and float(raw_thickness) > 0
            else _DEFAULT_WALL_THICKNESS_MM
        )
        for first, second in zip(points, points[1:], strict=False):
            a = (float(first.x) - ox, float(first.y) - oy)
            b = (float(second.x) - ox, float(second.y) - oy)
            if math.dist(a, b) > 1e-6:
                segments.append((a, b, thickness))
    return segments


def _wall_surface_insets(
    room_walls: list[tuple[tuple[float, float], tuple[float, float]]],
    source_walls: list[tuple[tuple[float, float], tuple[float, float], float]],
    centroid: tuple[float, float],
    room_geometry: BaseGeometry,
) -> list[float | None]:
    """计算房间边界到墙体内表面的距离。

    房间轮廓有的落在墙中心线，有的已经落在墙内表面。用结构墙中心线相对
    房间边界的带符号距离判断：中心线重合时内缩半墙厚；中心线位于轮廓外侧
    半墙厚时不再重复内缩。没有可匹配结构墙时返回 ``None``，沿用旧兼容间距。
    """

    insets: list[float | None] = []
    for first, second in room_walls:
        length = math.dist(first, second)
        if length <= 1e-6:
            insets.append(None)
            continue
        tx = (second[0] - first[0]) / length
        ty = (second[1] - first[1]) / length
        nx, ny = _inward_normal(first, second, centroid, room_geometry)
        best: tuple[float, float] | None = None
        for source_first, source_second, thickness in source_walls:
            source_length = math.dist(source_first, source_second)
            if source_length <= 1e-6:
                continue
            source_tx = (source_second[0] - source_first[0]) / source_length
            source_ty = (source_second[1] - source_first[1]) / source_length
            if abs(tx * source_ty - ty * source_tx) > 0.08:
                continue
            projected = sorted(
                (
                    (source_first[0] - first[0]) * tx + (source_first[1] - first[1]) * ty,
                    (source_second[0] - first[0]) * tx + (source_second[1] - first[1]) * ty,
                )
            )
            overlap = min(length, projected[1]) - max(0.0, projected[0])
            if overlap <= 1.0:
                continue
            source_midpoint = (
                (source_first[0] + source_second[0]) / 2,
                (source_first[1] + source_second[1]) / 2,
            )
            signed_offset = (source_midpoint[0] - first[0]) * nx + (
                source_midpoint[1] - first[1]
            ) * ny
            if abs(signed_offset) > max(thickness, 400.0):
                continue
            match = (
                abs(signed_offset),
                min(thickness, max(0.0, signed_offset + thickness / 2)),
            )
            if best is None or match[0] < best[0]:
                best = match
        insets.append(None if best is None else best[1])
    return insets


def _interior_wall_body_geometries(
    room_walls: list[tuple[tuple[float, float], tuple[float, float]]],
    wall_surface_insets: list[float | None],
    centroid: tuple[float, float],
    room_geometry: BaseGeometry,
    source_walls: list[tuple[tuple[float, float], tuple[float, float], float]] | None = None,
) -> list[BaseGeometry]:
    """保留边界墙内侧判断，并加入真实结构墙在房间内的占用。"""

    geometries: list[BaseGeometry] = []
    for wall_index, (first, second) in enumerate(room_walls):
        inset = wall_surface_insets[wall_index]
        if inset is None or inset <= _CP_AREA_EPSILON:
            continue
        nx, ny = _inward_normal(first, second, centroid, room_geometry)
        wall_body = Polygon(
            [
                first,
                second,
                (second[0] + nx * inset, second[1] + ny * inset),
                (first[0] + nx * inset, first[1] + ny * inset),
            ]
        ).intersection(room_geometry)
        if wall_body.area > _CP_AREA_EPSILON:
            geometries.append(wall_body)
    # 房间轮廓不一定包含未闭合的内隔墙。真实中心线按半墙厚向两侧扩展，
    # 再裁剪进房间；轮廓已经在墙内表面时，墙外部分自然被剔除，不再累加 inset。
    for first, second, thickness in source_walls or []:
        wall_body = (
            LineString([first, second])
            .buffer(
                thickness / 2,
                cap_style="flat",
                join_style="mitre",
            )
            .intersection(room_geometry)
        )
        if wall_body.area > _CP_AREA_EPSILON and not any(
            existing.covers(wall_body) for existing in geometries
        ):
            geometries.append(wall_body)
    return geometries


def _structural_floor_obstacle_geometries(
    elements: list,
    origin_x: float,
    origin_y: float,
    room_geometry: BaseGeometry,
    room_id: str,
) -> list[BaseGeometry]:
    """柱子和楼板洞占用地面；梁缺少标高信息，不能直接按地面障碍处理。"""

    obstacles: list[BaseGeometry] = []
    for element in elements:
        if str(element.kind).casefold() not in {"pillar", "floorhole", "floor_hole"}:
            continue
        points = [(point.x - origin_x, point.y - origin_y) for point in element.polygon]
        geometry = Polygon(points) if len(points) >= 3 else Polygon()
        if not geometry.is_valid or geometry.area <= _CP_AREA_EPSILON:
            raise LayoutSolverError(
                "LAYOUT_GEOMETRY_INVALID",
                "柱子或楼板洞边界无效，无法安全生成家具布局",
                room_id=room_id,
            )
        clipped = geometry.intersection(room_geometry)
        if clipped.area > _CP_AREA_EPSILON:
            obstacles.append(clipped)
    return obstacles


def _window_obstacle_geometry(
    opening: dict,
    wall: tuple,
    surface_inset: float | None,
    centroid: tuple[float, float],
    room_geometry: BaseGeometry,
) -> tuple[BaseGeometry, float]:
    """按实际窗宽在墙内侧保留近墙带，记录可放置窗下家具的高度上限。"""

    first, second = wall
    length = math.dist(first, second)
    tangent = ((second[0] - first[0]) / length, (second[1] - first[1]) / length)
    inward = _inward_normal(first, second, centroid, room_geometry)
    projected = [
        (point[0] - first[0]) * tangent[0] + (point[1] - first[1]) * tangent[1]
        for point in (opening["a"], opening["b"])
    ]
    start, end = max(0.0, min(projected)), min(length, max(projected))
    depth = (surface_inset or 0.0) + _WINDOW_FRONT_CLEARANCE_MM
    geometry = Polygon(
        [
            (
                first[0] + tangent[0] * along + inward[0] * offset,
                first[1] + tangent[1] * along + inward[1] * offset,
            )
            for along, offset in ((start, 0), (end, 0), (end, depth), (start, depth))
        ]
    ).intersection(room_geometry)
    sill = opening["sill_mm"]
    # 与结构渲染的未知窗台默认值一致，避免缺失标高让高柜挡住整扇窗。
    return geometry, max(0.0, float(sill)) if sill is not None else 900.0


def _item_blocks_window(
    item: FurnitureItem,
    footprint: BaseGeometry,
    window_obstacles: list[tuple[BaseGeometry, float]],
) -> bool:
    top = (
        vertical_interval_mm(item)[1]
        if _category_is(item, "kitchen_wall_cabinet") else item.height_mm
    )
    return any(
        top > sill_mm and _has_area_overlap(footprint, geometry)
        for geometry, sill_mm in window_obstacles
    )


def _localize_openings(openings: list, ox: float, oy: float) -> list[dict]:
    """开口转房间局部坐标，并依据窗台高度识别地面通行口。"""
    result: list[dict] = []
    for op in openings:
        pts = getattr(op, "points", None)
        if not pts or len(pts) < 2:
            continue
        a = (pts[0].x - ox, pts[0].y - oy)
        b = (pts[-1].x - ox, pts[-1].y - oy)
        sill_mm = getattr(op, "sill_mm", None)
        kind = getattr(op, "kind", "door")
        # 部分户型源把落地推拉窗也标成 doorType=4。有明显窗台的
        # 开口不是人员地面通道：仍标记对应窗墙，但不生成 900 mm
        # 门扇回转区，避免窄阳台被外窗的“伪门区”全部吞掉。
        if (
            kind != "window"
            and sill_mm is not None
            and float(sill_mm) >= _NON_PASSAGE_OPENING_SILL_MM
        ):
            kind = "window"
        result.append(
            {
                "kind": kind,
                "subtype": getattr(op, "subtype", None),
                "sill_mm": sill_mm,
                "a": a,
                "b": b,
                "mid": ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2),
            }
        )
    return result


def _point_segment_distance(
    p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]
) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    seg2 = dx * dx + dy * dy
    if seg2 < 1e-9:
        return math.dist(p, a)
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / seg2))
    return math.dist(p, (a[0] + t * dx, a[1] + t * dy))


def _nearest_wall(point: tuple[float, float], walls: list) -> int | None:
    best_i, best_d = None, _OPENING_WALL_THRESHOLD_MM
    for i, (a, b) in enumerate(walls):
        d = _point_segment_distance(point, a, b)
        if d < best_d:
            best_i, best_d = i, d
    return best_i


def _door_clearance_geometry(
    op: dict,
    wall: tuple,
    centroid: tuple[float, float],
    room_geometry: BaseGeometry | None = None,
) -> BaseGeometry:
    """门洞局部坐标下的精确净空多边形，同时覆盖常见平开门扇范围。"""

    a, b = op["a"], op["b"]
    nx, ny = _inward_normal(wall[0], wall[1], centroid, room_geometry)
    if op.get("kind") == "opening" or op.get("subtype") == "door:4":
        # 与二维/三维开口类型合同一致：推拉门及无门扇开口没有平开回转半径。
        # 保留通行深度；侧向余量只沿开口切线增加，不能再次扩张进深。
        length = math.dist(a, b)
        if length > _CP_AREA_EPSILON:
            tx, ty = (b[0] - a[0]) / length, (b[1] - a[1]) / length
            start = (a[0] - tx * _DOOR_LATERAL_CLEARANCE_MM,
                     a[1] - ty * _DOOR_LATERAL_CLEARANCE_MM)
            end = (b[0] + tx * _DOOR_LATERAL_CLEARANCE_MM,
                   b[1] + ty * _DOOR_LATERAL_CLEARANCE_MM)
            return Polygon([
                start, end,
                (end[0] + nx * _DOOR_CLEARANCE_MM, end[1] + ny * _DOOR_CLEARANCE_MM),
                (start[0] + nx * _DOOR_CLEARANCE_MM, start[1] + ny * _DOOR_CLEARANCE_MM),
            ])
    # 门扇回转半径通常不会随双扇门或推拉门洞无限增长。若直接用整个开口宽度
    # 作为进深，客餐厅的大开口和窄阳台会被整块净空吞掉，继而产生伪无解。
    # 保留常见平开门的 900~1100 mm 回转范围，并对更宽开口按通行带处理。
    clearance_depth = max(_DOOR_CLEARANCE_MM, min(math.dist(a, b), 1100.0))
    clearance = Polygon(
        [
            a,
            b,
            (b[0] + nx * clearance_depth, b[1] + ny * clearance_depth),
            (a[0] + nx * clearance_depth, a[1] + ny * clearance_depth),
        ]
    )
    return clearance.buffer(
        _DOOR_LATERAL_CLEARANCE_MM,
        cap_style="square",
        join_style="mitre",
    )


def _bedroom_entry_turn_geometries(
    room_key: str,
    room_geometry: BaseGeometry,
    door_geometries: list[BaseGeometry],
) -> list[BaseGeometry]:
    """为凹形卧室入口增加转身区，避免床组在窄口处形成横向封堵。"""

    if room_key not in {"卧室", "主卧", "次卧", "儿童房"} or not door_geometries:
        return []
    concave_area = room_geometry.convex_hull.area - room_geometry.area
    if concave_area < _CONCAVE_ROOM_AREA_THRESHOLD_MM2:
        return []
    turn_clearance_mm = (
        _COMPACT_BEDROOM_ENTRY_TURN_CLEARANCE_MM
        if room_geometry.area <= _COMPACT_BEDROOM_MAX_AREA_MM2
        else _BEDROOM_ENTRY_TURN_CLEARANCE_MM
    )
    return [
        geometry.buffer(
            turn_clearance_mm,
            cap_style="square",
            join_style="mitre",
        )
        for geometry in door_geometries
    ]


def _door_passage_aabb(op: dict, wall: tuple, centroid: tuple[float, float]) -> tuple:
    """旧启发式对照路径使用的门区 AABB；生产 CP-SAT 使用精确多边形。"""

    return _door_clearance_geometry(op, wall, centroid).bounds


def _wall_preference(role: str, ordered: list[int], wall_window: list[bool]) -> list[int]:
    """角色墙偏好(稳定:原墙序为 tiebreak):床头避窗→非窗墙优先;书桌朝窗→窗墙优先。"""
    rank = {wi: pos for pos, wi in enumerate(ordered)}
    if role == "primary":
        return sorted(ordered, key=lambda i: (wall_window[i], rank[i]))
    if role == "desk":
        return sorted(ordered, key=lambda i: (not wall_window[i], rank[i]))
    return ordered


def _point_in_polygon(x: float, y: float, polygon: list) -> bool:
    inside = False
    n = len(polygon)
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _polygon_contains_aabb(aabb: tuple, polygon: list) -> bool:
    minx, miny, maxx, maxy = aabb
    return all(
        _point_in_polygon(cx, cy, polygon)
        for cx, cy in ((minx, miny), (maxx, miny), (maxx, maxy), (minx, maxy))
    )


def _dedup_counts(names: list[str]) -> list[str]:
    """去重保序,重复计数:['床头柜','床头柜'] → ['床头柜×2']。"""
    counts: dict[str, int] = {}
    for name in names:
        counts[name] = counts.get(name, 0) + 1
    return [f"{name}×{c}" if c > 1 else name for name, c in counts.items()]


def _layout_room_context(room: RoomGeometry, room_label: str | None = None) -> tuple[str, float]:
    """求解与保存共用用途回退及面积优先级，避免紧凑空间阈值漂移。"""
    label = room_label or room.name or room.room_type
    reported_area = max(float(getattr(room, "area", 0.0) or 0.0), 0.0)
    origin_x = min(p.x for p in room.polygon)
    origin_y = min(p.y for p in room.polygon)
    area = reported_area or _polygon_area_m2([
        (p.x - origin_x, p.y - origin_y) for p in room.polygon
    ])
    return _normalize_room_key(label), area


def validate_layout(
    items: list[FurnitureItem],
    room: RoomGeometry,
    walls: list | None = None,
    structural_elements: list | None = None,
    *,
    check_furniture_conflicts: bool = False,
    deferred_dining_pairs: frozenset[frozenset[str]] = frozenset(),
    openings: list | None = None,
) -> list[LayoutViolation]:
    """校验用户布局：家具不得出房间，也不得进入墙体、柱子或楼板洞范围。

    items 坐标为房间局部(与 solve/LI-1 输出一致)。压门/重叠不拦截——
    用户自由摆放优先；出界或进入墙体会破坏结构保真，必须拦截。
    门前通道/避重叠仍由求解器在自动摆位时遵守。
    完整布局保存开启 check_furniture_conflicts，避免二维未显示的补充物品被穿透。
    """
    origin_x = min(p.x for p in room.polygon)
    origin_y = min(p.y for p in room.polygon)
    polygon = [(p.x - origin_x, p.y - origin_y) for p in room.polygon]
    room_geometry = Polygon(polygon)
    geometry_centroid = room_geometry.centroid
    if not room_geometry.covers(geometry_centroid):
        geometry_centroid = room_geometry.representative_point()
    centroid = (geometry_centroid.x, geometry_centroid.y)
    wall_vertices = _collapse_collinear_wall_vertices(polygon)
    room_walls = [
        (wall_vertices[index], wall_vertices[(index + 1) % len(wall_vertices)])
        for index in range(len(wall_vertices))
    ]
    source_wall_segments = _localize_wall_segments(walls or [], origin_x, origin_y)
    wall_surface_insets = _wall_surface_insets(
        room_walls,
        source_wall_segments,
        centroid,
        room_geometry,
    )
    structural_geometries = _structural_floor_obstacle_geometries(
        structural_elements or [],
        origin_x,
        origin_y,
        room_geometry,
        room.id,
    )
    wall_body_geometries = _interior_wall_body_geometries(
        room_walls,
        wall_surface_insets,
        centroid,
        room_geometry,
        source_wall_segments,
    )
    violations: list[LayoutViolation] = []
    items_by_slot = {item.slot_id: item for item in items}
    for it in items:
        if any(
            value is not None
            for value in (
                it.mounting_mode,
                it.base_elevation_mm,
                it.support_slot_id,
                it.placement_profile,
                it.placement_rule_version,
            )
        ):
            try:
                validate_resolved_placement(
                    _category_code_for_item(it),
                    mounting_mode=it.mounting_mode,
                    base_elevation_mm=it.base_elevation_mm,
                    height_mm=it.height_mm,
                    support_slot_id=it.support_slot_id,
                    placement_profile=it.placement_profile,
                    placement_rule_version=it.placement_rule_version,
                )
            except PlacementResolutionError as exc:
                violations.append(
                    LayoutViolation(it.slot_id, "invalid_placement_contract", exc.message)
                )
                continue
        if not support_contact_is_valid(it, items_by_slot):
            violations.append(
                LayoutViolation(
                    it.slot_id,
                    "unsupported_mount",
                    f"{it.name}缺少有效支撑或处于悬空状态",
                )
            )
            continue
        # 与自动求解器使用同一套 Shapely 旋转占位。旧 AABB + 射线法会把
        # “边缘恰好落在墙内侧”的合法靠墙家具误判为出界，导致拖动任一家具时
        # 保存整个房间失败。
        footprint = _item_polygon(it)
        if not room_geometry.covers(footprint):
            violations.append(
                LayoutViolation(it.slot_id, "out_of_bounds", f"{it.name}超出房间范围")
            )
        elif any(_has_area_overlap(footprint, wall_body) for wall_body in wall_body_geometries):
            violations.append(LayoutViolation(it.slot_id, "wall_overlap", f"{it.name}进入墙体范围"))
        elif any(_has_area_overlap(footprint, obstacle) for obstacle in structural_geometries):
            violations.append(
                LayoutViolation(it.slot_id, "structural_overlap", f"{it.name}进入柱子或楼板洞范围")
            )
    if check_furniture_conflicts:
        footprints = {item.slot_id: _item_polygon(item) for item in items}
        room_key, area_m2 = _layout_room_context(room)
        # 整套餐组与离墙沙发通道均需检查门区，不依赖同房是否有餐组。
        strict_door_geometries = []
        if any(_category_code_for_item(item) in {"dining_set", "sofa"} for item in items):
            for opening in _localize_openings(
                openings_for_room(room, openings or []), origin_x, origin_y,
            ):
                wall_index = _nearest_wall(opening["mid"], room_walls)
                if wall_index is not None and opening["kind"] != "window":
                    strict_door_geometries.append(_door_clearance_geometry(
                        opening, room_walls[wall_index], centroid, room_geometry,
                    ))
        for index, first in enumerate(items):
            for second in items[index + 1:]:
                if (
                    "dining_set" in {
                        _category_code_for_item(first), _category_code_for_item(second),
                    }
                    and _sofa_dining_pair_is_too_close(first, second, room_key=room_key)
                ):
                    violations.append(LayoutViolation(
                        first.slot_id, "dining_zone_clearance", "餐组侵入会客区，请调整餐区位置",
                    ))
                if (
                    _items_have_forbidden_collision(first, second)
                    # 仅 service 从当前可信餐组传入；提交前固定餐组求解再次核验
                    # 收纳深度、桌腿、座位及净空，不是按客户端 group_id 放行。
                    and frozenset((first.slot_id, second.slot_id)) not in deferred_dining_pairs
                    and _has_area_overlap(footprints[first.slot_id], footprints[second.slot_id])
                ):
                    violations.append(LayoutViolation(
                        first.slot_id, "furniture_overlap",
                        "家具与完整三维布局中的物品重叠，请切换3D检查并调整",
                    ))
        for owner in items:
            clearance = _item_use_clearance(
                owner, footprints[owner.slot_id], room_key=room_key,
                area_m2=area_m2, room_geometry=room_geometry,
            )
            if clearance is None:
                continue
            clearance = _use_clearance_for_validation(clearance)
            if _category_is(owner, "sofa") and any(
                _has_area_overlap(clearance, obstacle) for obstacle in [
                    *wall_body_geometries, *structural_geometries, *strict_door_geometries,
                ]
            ):
                violations.append(LayoutViolation(
                    owner.slot_id, "use_clearance", "离墙沙发后方通道被结构或门区占用",
                ))
            if _category_is(owner, "dining_set") and (
                not room_geometry.covers(clearance)
                or any(_has_area_overlap(clearance, obstacle) for obstacle in [
                    *wall_body_geometries, *structural_geometries, *strict_door_geometries,
                ])
            ):
                violations.append(LayoutViolation(
                    owner.slot_id, "dining_clearance", "餐组外围使用空间不足或占用门口通道",
                ))
            if any(
                other.slot_id != owner.slot_id
                and _clearance_can_block(owner, other)
                and _has_vertical_collision(owner, other)
                and not allows_support_contact(owner, other)
                and _has_area_overlap(clearance, footprints[other.slot_id])
                for other in items
            ):
                violations.append(LayoutViolation(
                    owner.slot_id, "furniture_clearance",
                    "家具使用净空被占用，请切换3D检查并调整",
                ))
    return violations


def rebuild_fixed_items(overrides: dict | None) -> dict[str, list[FurnitureItem]]:
    """存储的用户覆盖(room_id → item dict list)重建为求解器 fixed_items(钉住重排)。

    LI-2 读取叠加与 LI-4 渲染消费共用同一重建路径,保证"存什么钉什么"一致。
    """
    return {
        room_id: [
            FurnitureItem(
                slot_id=it["slot_id"],
                name=it["name"],
                role=it["role"],
                asset_id=it.get("asset_id"),
                asset_content_version=it.get("asset_content_version"),
                required_category=it.get("required_category"),
                room_type_code=it.get("room_type_code"),
                zone_id=it.get("zone_id"),
                zone_type_code=it.get("zone_type_code"),
                spatial_context_hash=it.get("spatial_context_hash"),
                mounting_mode=it.get("mounting_mode"),
                base_elevation_mm=it.get("base_elevation_mm"),
                support_slot_id=it.get("support_slot_id"),
                placement_profile=it.get("placement_profile"),
                placement_rule_version=it.get("placement_rule_version"),
                group_id=it.get("group_id"),
                parent_slot_id=it.get("parent_slot_id"),
                seat_index=it.get("seat_index"),
                dining_rule_version=it.get("dining_rule_version"),
                sofa_geometry=(
                    SofaGeometry.model_validate(it["sofa_geometry"])
                    if it.get("sofa_geometry") else None
                ),
                x_mm=it["x_mm"],
                y_mm=it["y_mm"],
                width_mm=it["width_mm"],
                depth_mm=it["depth_mm"],
                height_mm=it["height_mm"],
                orientation_deg=it["orientation_deg"],
            )
            for it in items
        ]
        for room_id, items in (overrides or {}).items()
    }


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
