"""家具布局求解器(OPT2-1 / L3 起点 / 方案 F1a)。

酷家乐 floorplanstructure 不返回家具(实测户型 elements 仅 pillar 等建筑构件),
家具布局是自研核心资产。本模块维护 catalog/role 并执行**几何求解**：输出每件家具
的占位框 + 房间局部坐标 + 朝向,可 JSON 序列化、可覆盖
(为阶段五 LI 用户拖拽调整摆位预埋:稳定 slot_id + 版本 + 结构绑定防错套)。

求解保持确定性：先按房间面积计算家具模型目标尺寸，再按门窗、厨房方向和语义家具组完成
客餐分区、靠墙摆位与中心家具落位；任何大规格无解时回退标准规格。
"""

import hashlib
import math
from dataclasses import dataclass, field, replace

from app.domains.rendering.control_maps import RoomGeometry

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
    "卧室": [("床", "primary"), ("床头柜", "storage"), ("衣柜", "storage")],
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


def _normalize_room_key(label: str) -> str:
    text = (label or "").strip()
    normalized = text.lower()
    if "儿童" in text or "children" in normalized or "kid" in normalized:
        return "儿童房"
    if "客餐" in text or "客厅" in text or "起居" in text or "living" in normalized:
        return "客厅"
    if "餐" in text or "dining" in normalized:
        return "餐厅"
    if "书房" in text or "study" in normalized or "office" in normalized:
        return "书房"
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
CATALOG_VERSION = 12  # 绑定模型的真实长宽高比例进入布局尺寸与旧摆位迁移
RULESET_VERSION = 9  # 模型比例候选、等比回退、碰撞与卧室家具组统一求解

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
    "餐桌": (1400, 800, 750),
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
# 水平轴不得超过当前目录候选的 1.8 倍，避免浅柜/长凳在长墙空间被 cover 放大数倍。
_MAX_BOUND_MODEL_AXIS_OVERFLOW = 1.8

# 空间画像：(模型原始尺寸参考面积㎡, 最小/最大线性系数, 目标家具占地率)。
# 面积平方根给出连续线性系数；若预测占比低于目标，再在上限内二分增大。
# 目标是视觉密度而非真实 SKU；同一件家具的宽、深、高始终使用相同线性系数。
_ADAPTIVE_ROOM_PROFILES: dict[str, tuple[float, float, float, float]] = {
    "客厅": (12.0, 1.00, 2.40, 0.25),
    "卧室": (10.0, 1.00, 1.55, 0.30),
    "儿童房": (8.0, 1.00, 1.65, 0.28),
    "书房": (7.0, 1.00, 1.80, 0.18),
    "餐厅": (8.0, 1.00, 2.00, 0.24),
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
    "沙发": 1.55,
    "茶几": 1.65,
    "电视柜": 1.55,
    "床": 1.20,
    "床头柜": 1.30,
    "衣柜": 1.20,
    "儿童床": 1.20,
    "书桌": 1.35,
    "书架": 1.20,
    "座椅": 1.30,
    "餐桌": 1.45,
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

# 大空间达到单件合理尺度后，用现有模型补足组合密度；避免把一个模型无限拉长。
# 餐椅仍由餐桌组合模型/语义足迹表达，不新增独立 SKU 或契约类型。
_SUPPLEMENTAL_MODULES: dict[str, tuple[tuple[float, str, str], ...]] = {
    "客厅": (
        (30.0, "座椅", "central"),
        (48.0, "座椅", "central"),
        (48.0, "沙发", "primary"),
    ),
    "卧室": ((14.0, "床头柜", "storage"),),
    "书房": ((12.0, "书架", "storage"),),
    "餐厅": ((12.0, "餐边柜", "storage"),),
    "厨房": ((10.0, "橱柜", "fixture"),),
    "阳台": ((8.0, "休闲椅", "central"), (10.0, "休闲椅", "central")),
    "玄关": ((6.0, "鞋柜", "storage"),),
    "衣帽间": ((8.0, "储物柜", "storage"), (12.0, "储物柜", "storage")),
    "储物间": ((5.0, "储物柜", "storage"), (8.0, "储物柜", "storage")),
    "其他": ((8.0, "储物柜", "storage"), (12.0, "储物柜", "storage")),
}

_WALL_ROLES = frozenset({"primary", "desk", "storage", "fixture"})  # 靠墙
_WALL_GAP_MM = 50.0  # 家具与墙间隙
_SCAN_STEP_MM = 100.0  # 沿墙扫描步长
_DOOR_CLEARANCE_MM = 800.0  # 门洞前通道深(OPT2-2:≥0.8m 不压门)
_OPENING_WALL_THRESHOLD_MM = 300.0  # 开口归属墙的中点距离阈值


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

    def to_dict(self) -> dict:
        return {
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
            "layout_revision": self.layout_revision,
            "items": [item.to_dict() for item in self.items],
            "skipped": list(self.skipped),
        }


@dataclass(frozen=True)
class LayoutViolation:
    slot_id: str
    kind: str  # out_of_bounds(唯一拦截项:家具须在房间内)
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
    a: tuple[float, float], b: tuple[float, float], centroid: tuple[float, float]
) -> tuple[float, float]:
    """墙段 a→b 的单位法向,指向房间内侧(质心方向)。"""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 1e-9:
        return 0.0, 0.0
    nx, ny = -dy / length, dx / length
    mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    if nx * (centroid[0] - mid[0]) + ny * (centroid[1] - mid[1]) < 0:
        nx, ny = -nx, -ny
    return nx, ny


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
    resolved_scale = min(area_scale, _ADAPTIVE_ITEM_MAX_SCALES.get(name, 1.25))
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

    if model_dimensions is None or any(value <= 0 for value in model_dimensions):
        return catalog_candidates

    model_width, model_depth, model_height = model_dimensions
    maximum_model_scale = _MAX_BOUND_MODEL_HEIGHT_MM / model_height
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
    room_box: tuple[float, float, float, float],
    *,
    area_scale: float | None = None,
    model_dimensions: FurnitureModelDimensions | None = None,
) -> FurnitureItem:
    """保留用户摆位与朝向，但把不可编辑的模型尺寸升级到当前目录规则。"""
    if model_dimensions is None and (
        room_key not in _ADAPTIVE_ROOM_PROFILES or item.name not in FURNITURE_DIMENSIONS
    ):
        return item

    candidates = _dimension_candidates(
        item.name,
        room_key,
        area_m2,
        area_scale=area_scale,
        model_dimensions=model_dimensions,
    )
    for width, depth, height in candidates:
        aabb = _item_aabb(
            item.x_mm,
            item.y_mm,
            width,
            depth,
            item.orientation_deg,
        )
        if _within(aabb, room_box) and _polygon_contains_aabb(aabb, polygon):
            return replace(
                item,
                width_mm=width,
                depth_mm=depth,
                height_mm=height,
            )
    # 理论上旧覆盖已通过边界校验；若当前目标尺寸都放不下，保留原尺寸与位置。
    return item


def _resize_fixed_items_to_current_catalog(
    fixed_items: list[FurnitureItem],
    room_key: str,
    area_m2: float,
    polygon: list[tuple[float, float]],
    room_box: tuple[float, float, float, float],
    model_dimensions_by_slot: dict[str, FurnitureModelDimensions] | None = None,
) -> list[FurnitureItem]:
    """迁移旧保存布局：位置/朝向是用户意图，尺寸由当前空间规则统一决定。"""
    area_scale = _adaptive_area_scale(room_key, area_m2)
    return [
        _resize_fixed_item_to_current_catalog(
            item,
            room_key,
            area_m2,
            polygon,
            room_box,
            area_scale=area_scale,
            model_dimensions=(model_dimensions_by_slot or {}).get(item.slot_id),
        )
        for item in fixed_items
    ]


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
        if "厨" in (getattr(room, "name", "") or ""):
            polygon = getattr(room, "polygon", None) or []
            if polygon:
                return (
                    sum(p.x for p in polygon) / len(polygon),
                    sum(p.y for p in polygon) / len(polygon),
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
) -> FurnitureLayout:
    """求解单房间家具布局。确定性:同输入同输出(catalog 顺序 + 最长锚墙 + 固定扫描)。

    OPT2-2 约束:门洞前留 ≥0.8m 通道(家具不压门)、床头避窗、书桌朝窗、家具在多边形内
    (凹房正确);无解逐件降级(记 skipped 而非失败)。
    LI-2 钉住重排:fixed_items(用户拖定的家具,按 slot_id)位置/朝向不动并作障碍；
    全空间尺寸按当前目录自动升级，其余件绕开重排。
    RULESET 9 语义组:电视柜与沙发同轴、茶几放沙发正前;会客区远离厨房，餐桌向
    厨房方向锚定(kitchen_hint=厨房质心世界坐标)、餐边柜就近餐桌;床头柜只放床侧，
    避免在卧室任意墙边形成孤立家具;无解回退通用策略。
    按名称特判而非扩 role:slot_id 含 role,保持稳定以兼容已保存的用户覆盖。
    """
    label = room_label or room.name
    origin_x = min(p.x for p in room.polygon)
    origin_y = min(p.y for p in room.polygon)
    polygon = [(p.x - origin_x, p.y - origin_y) for p in room.polygon]
    room_box = _bbox(polygon)
    centroid = _centroid(polygon)
    room_key = _normalize_room_key(label)
    reported_area_m2 = max(float(getattr(room, "area", 0.0) or 0.0), 0.0)
    area_m2 = reported_area_m2 or _polygon_area_m2(polygon)
    catalog = _catalog_for_room(room_key, area_m2)
    area_scale = _adaptive_area_scale(room_key, area_m2)
    current_fixed_items = _resize_fixed_items_to_current_catalog(
        list(fixed_items or []),
        room_key,
        area_m2,
        polygon,
        room_box,
        model_dimensions_by_slot,
    )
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
        idx = role_index.get(role, 0)
        role_index[role] = idx + 1
        slot_id = f"{room.id}:{role}:{idx}"
        # LI-2:该槽位被用户钉住 → 位置/朝向不动 + 作障碍(仍作语义锚)；
        # 宽/深/高已在循环前按当前空间目录刷新，不让旧保存尺寸冻结自动缩放。
        pinned = fixed_by_slot.get(slot_id)
        if pinned is not None:
            items.append(pinned)
            if name == "沙发":
                sofa_ref = pinned
            elif name == "餐桌":
                table_ref = pinned
            elif name in {"床", "儿童床"}:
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
            if name == "床头柜":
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
            elif name == "电视柜" and sofa_ref is not None:
                aligned = _place_tv_cabinet_aligned(
                    width, depth, sofa_ref, walls, centroid, polygon, room_box, placed
                )
                if aligned is not None:
                    cx, cy, orientation, aabb, item_width = aligned
                    placement = (cx, cy, orientation, aabb)
            elif name == "茶几" and sofa_ref is not None:
                placement = _place_front_of_sofa(width, depth, sofa_ref, polygon, room_box, placed)
            elif name == "餐桌" and local_kitchen is not None:
                placement = _place_biased_central(
                    width, depth, centroid, local_kitchen, polygon, room_box, placed
                )
            elif name == "餐边柜" and table_ref is not None:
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
                    if name == "沙发" and living_anchor is not None:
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
                    elif name in {"床", "儿童床"}:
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
            x_mm=cx,
            y_mm=cy,
            width_mm=item_width,
            depth_mm=item_depth,
            height_mm=item_height,
            orientation_deg=orientation,
        )
        items.append(item)
        if name == "沙发":
            sofa_ref = item
        elif name == "餐桌":
            table_ref = item
        elif name in {"床", "儿童床"}:
            bed_ref = item

    return FurnitureLayout(
        room_id=room.id,
        items=items,
        structure_hash=structure_hash,
        origin_world_x=origin_x,
        origin_world_y=origin_y,
        layout_revision=layout_revision,
        skipped=skipped,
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


def _localize_openings(openings: list, ox: float, oy: float) -> list[dict]:
    """开口端点转房间局部坐标 + 记 kind/中点。duck-type 读 points/kind(OpeningGeometry)。"""
    result: list[dict] = []
    for op in openings:
        pts = getattr(op, "points", None)
        if not pts or len(pts) < 2:
            continue
        a = (pts[0].x - ox, pts[0].y - oy)
        b = (pts[-1].x - ox, pts[-1].y - oy)
        result.append(
            {
                "kind": getattr(op, "kind", "door"),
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


def _door_passage_aabb(op: dict, wall: tuple, centroid: tuple[float, float]) -> tuple:
    """门段前 0.8m 通道的 AABB 障碍:门区间沿内法向延伸,家具不得侵入。"""
    a, b = op["a"], op["b"]
    nx, ny = _inward_normal(wall[0], wall[1], centroid)
    corners = [
        a,
        b,
        (a[0] + nx * _DOOR_CLEARANCE_MM, a[1] + ny * _DOOR_CLEARANCE_MM),
        (b[0] + nx * _DOOR_CLEARANCE_MM, b[1] + ny * _DOOR_CLEARANCE_MM),
    ]
    xs = [c[0] for c in corners]
    ys = [c[1] for c in corners]
    return min(xs), min(ys), max(xs), max(ys)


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


def validate_layout(
    items: list[FurnitureItem],
    room: RoomGeometry,
) -> list[LayoutViolation]:
    """校验用户布局(LI-2 覆盖/LI-3 拖拽):唯一拦截项「家具不出房间」(空=合法)。

    items 坐标为房间局部(与 solve/LI-1 输出一致)。压门/重叠不拦截——
    用户自由摆放优先,后果只是渲染观感;出界必须拦:局部坐标跨房间后
    归属失效,且家具体块跨墙线会破坏 L4 控制图的结构保真(实锤失败模式)。
    门前通道/避重叠仍由求解器在自动摆位时遵守。
    """
    origin_x = min(p.x for p in room.polygon)
    origin_y = min(p.y for p in room.polygon)
    polygon = [(p.x - origin_x, p.y - origin_y) for p in room.polygon]
    room_box = _bbox(polygon)
    violations: list[LayoutViolation] = []
    for it in items:
        aabb = _item_aabb(it.x_mm, it.y_mm, it.width_mm, it.depth_mm, it.orientation_deg)
        if not (_within(aabb, room_box) and _polygon_contains_aabb(aabb, polygon)):
            violations.append(
                LayoutViolation(it.slot_id, "out_of_bounds", f"{it.name}超出房间范围")
            )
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
    central_names = [item.name for item in layout.items if item.role not in _WALL_ROLES]
    clauses: list[str] = []
    if wall_names:
        clauses.append("、".join(_dedup_counts(wall_names)) + "沿墙摆放")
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
