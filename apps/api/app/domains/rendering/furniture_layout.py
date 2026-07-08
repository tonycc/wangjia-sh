"""家具布局求解器(OPT2-1 / L3 起点 / 方案 F1a)。

酷家乐 floorplanstructure 不返回家具(实测户型 elements 仅 pillar 等建筑构件),
家具布局是自研核心资产。本模块把 furniture_plan 的 catalog/role(文字规则)升级为
**几何求解**:输出每件家具的占位框 + 房间局部坐标 + 朝向,可 JSON 序列化、可覆盖
(为阶段五 LI 用户拖拽调整摆位预埋:稳定 slot_id + 版本 + 结构绑定防错套)。

求解 MVP(确定性):锚墙选最长墙 → 靠墙家具沿墙周贪心找不冲突位 → central 家具置质心。
完整约束集(床头避窗/书桌朝窗/动线连通)留 OPT2-2。
"""

import hashlib
import math
from dataclasses import dataclass, field

from app.domains.rendering.control_maps import RoomGeometry
from app.domains.rendering.furniture_plan import (
    DEFAULT_FURNITURE,
    FURNITURE_CATALOG,
    _normalize_room_key,
)

SCHEMA_VERSION = 1
CATALOG_VERSION = 1
RULESET_VERSION = 1  # MVP 规则集;OPT2-2 完整约束集升版

# 家具真实占位尺寸(mm):name -> (width 面宽, depth 进深, height 高)
FURNITURE_DIMENSIONS: dict[str, tuple[int, int, int]] = {
    "沙发": (2200, 900, 800), "茶几": (1200, 600, 450), "电视柜": (1800, 400, 500),
    "床": (1800, 2000, 500), "床头柜": (500, 400, 500), "衣柜": (1600, 600, 2200),
    "儿童床": (1200, 2000, 500), "书桌": (1200, 600, 750), "书架": (800, 300, 2000),
    "座椅": (500, 500, 900), "餐桌": (1400, 800, 750), "餐椅": (450, 450, 900),
    "餐边柜": (1200, 400, 800), "橱柜": (2000, 600, 850), "灶台": (700, 600, 850),
    "水槽": (800, 600, 850), "马桶": (700, 400, 750), "洗手台": (800, 500, 800),
    "淋浴": (900, 900, 2000), "休闲椅": (700, 700, 900), "洗衣机": (600, 600, 850),
    "鞋柜": (1000, 350, 1200), "挂衣架": (1000, 600, 1800), "储物柜": (800, 400, 1800),
}
_DEFAULT_DIM = (800, 400, 1000)

_WALL_ROLES = frozenset({"primary", "desk", "storage", "fixture"})  # 靠墙
_WALL_GAP_MM = 50.0  # 家具与墙间隙
_SCAN_STEP_MM = 100.0  # 沿墙扫描步长


@dataclass(frozen=True)
class FurnitureItem:
    slot_id: str          # room_id:role:index —— 稳定 ID(LI 覆盖用)
    name: str
    role: str
    x_mm: float           # 家具中心,房间局部坐标(相对 origin_world)
    y_mm: float
    width_mm: int         # 面宽(沿墙方向)
    depth_mm: int         # 进深(法向)
    height_mm: int
    orientation_deg: float  # 家具正面朝向(0=+x,逆时针);靠墙家具朝房间内(墙内法向)

    def to_dict(self) -> dict:
        return {
            "slot_id": self.slot_id, "name": self.name, "role": self.role,
            "x_mm": round(self.x_mm, 1), "y_mm": round(self.y_mm, 1),
            "width_mm": self.width_mm, "depth_mm": self.depth_mm,
            "height_mm": self.height_mm, "orientation_deg": round(self.orientation_deg, 1),
        }


@dataclass(frozen=True)
class FurnitureLayout:
    room_id: str
    items: list[FurnitureItem]
    structure_hash: str            # 绑定结构快照,防旧布局错套新结构(LI-2)
    origin_world_x: float          # 局部坐标原点的世界位置(bbox min)
    origin_world_y: float
    schema_version: int = SCHEMA_VERSION
    catalog_version: int = CATALOG_VERSION
    ruleset_version: int = RULESET_VERSION
    layout_revision: int = 0
    skipped: list[str] = field(default_factory=list)  # 放不下的家具名

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version, "room_id": self.room_id,
            "structure_hash": self.structure_hash,
            "coordinate_system": {
                "unit": "mm", "origin_world": [self.origin_world_x, self.origin_world_y],
                "x_axis": "world +x", "y_axis": "world +y",
                "orientation": "家具正面朝向角度,0=+x 逆时针为正",
            },
            "catalog_version": self.catalog_version,
            "ruleset_version": self.ruleset_version,
            "layout_revision": self.layout_revision,
            "items": [item.to_dict() for item in self.items],
            "skipped": list(self.skipped),
        }


# ---------------------------------------------------------------------------
# 几何工具
# ---------------------------------------------------------------------------


def _bbox(polygon: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in polygon]
    ys = [p[1] for p in polygon]
    return min(xs), min(ys), max(xs), max(ys)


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
    nx, ny = math.cos(theta), math.sin(theta)          # 法向(进深方向)
    tx, ty = -ny, nx                                    # 切向(面宽方向)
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
        inner[0] >= outer[0] - 1e-6 and inner[1] >= outer[1] - 1e-6
        and inner[2] <= outer[2] + 1e-6 and inner[3] <= outer[3] + 1e-6
    )


# ---------------------------------------------------------------------------
# 求解
# ---------------------------------------------------------------------------


def _dimensions(name: str) -> tuple[int, int, int]:
    return FURNITURE_DIMENSIONS.get(name, _DEFAULT_DIM)


def solve_room_layout(
    room: RoomGeometry,
    structure_hash: str,
    room_label: str | None = None,
    layout_revision: int = 0,
) -> FurnitureLayout:
    """求解单房间家具布局。确定性:同输入同输出(catalog 顺序 + 最长锚墙 + 固定扫描)。"""
    label = room_label or room.name
    origin_x = min(p.x for p in room.polygon)
    origin_y = min(p.y for p in room.polygon)
    polygon = [(p.x - origin_x, p.y - origin_y) for p in room.polygon]
    room_box = _bbox(polygon)
    centroid = _centroid(polygon)
    catalog = FURNITURE_CATALOG.get(_normalize_room_key(label), DEFAULT_FURNITURE)

    # 墙段从最长(锚墙)起顺序排列——确定性布局的基准
    n = len(polygon)
    walls = [(polygon[i], polygon[(i + 1) % n]) for i in range(n)]
    anchor = max(range(n), key=lambda i: (math.dist(walls[i][0], walls[i][1]), -i))
    ordered_walls = walls[anchor:] + walls[:anchor]

    placed: list[tuple[float, float, float, float]] = []
    items: list[FurnitureItem] = []
    skipped: list[str] = []
    role_index: dict[str, int] = {}

    for name, role in catalog:
        width, depth, height = _dimensions(name)
        idx = role_index.get(role, 0)
        role_index[role] = idx + 1
        slot_id = f"{room.id}:{role}:{idx}"
        placement = (
            _place_central(name, width, depth, centroid, room_box, placed)
            if role not in _WALL_ROLES
            else _place_wall(name, width, depth, ordered_walls, centroid, room_box, placed)
        )
        if placement is None:
            skipped.append(name)
            continue
        cx, cy, orientation, aabb = placement
        placed.append(aabb)
        items.append(FurnitureItem(
            slot_id=slot_id, name=name, role=role, x_mm=cx, y_mm=cy,
            width_mm=width, depth_mm=depth, height_mm=height, orientation_deg=orientation,
        ))

    return FurnitureLayout(
        room_id=room.id, items=items, structure_hash=structure_hash,
        origin_world_x=origin_x, origin_world_y=origin_y, layout_revision=layout_revision,
        skipped=skipped,
    )


def _place_wall(
    name: str, width: int, depth: int,
    ordered_walls: list, centroid: tuple[float, float],
    room_box: tuple[float, float, float, float],
    placed: list,
) -> tuple[float, float, float, tuple] | None:
    """靠墙家具:沿墙(从锚墙起)贪心扫描,取第一个不冲突且在界的位置。背靠墙、正面朝内。"""
    for a, b in ordered_walls:
        seg_len = math.dist(a, b)
        if seg_len < width:
            continue
        dx, dy = (b[0] - a[0]) / seg_len, (b[1] - a[1]) / seg_len
        nx, ny = _inward_normal(a, b, centroid)
        orientation = math.degrees(math.atan2(ny, nx))
        along = width / 2
        while along <= seg_len - width / 2 + 1e-6:
            wall_pt = (a[0] + dx * along, a[1] + dy * along)
            cx = wall_pt[0] + nx * (depth / 2 + _WALL_GAP_MM)
            cy = wall_pt[1] + ny * (depth / 2 + _WALL_GAP_MM)
            aabb = _item_aabb(cx, cy, width, depth, orientation)
            if _within(aabb, room_box) and not any(_overlap(aabb, p) for p in placed):
                return cx, cy, orientation, aabb
            along += _SCAN_STEP_MM
    return None


def _place_central(
    name: str, width: int, depth: int, centroid: tuple[float, float],
    room_box: tuple[float, float, float, float], placed: list,
) -> tuple[float, float, float, tuple] | None:
    """central 家具(茶几/餐桌):置质心附近,螺旋找不冲突位。朝向 0。"""
    for radius in range(0, 3000, int(_SCAN_STEP_MM)):
        for angle in range(0, 360, 45) if radius else (0,):
            cx = centroid[0] + radius * math.cos(math.radians(angle))
            cy = centroid[1] + radius * math.sin(math.radians(angle))
            aabb = _item_aabb(cx, cy, width, depth, 0.0)
            if _within(aabb, room_box) and not any(_overlap(aabb, p) for p in placed):
                return cx, cy, 0.0, aabb
    return None


def layout_structure_hash(rooms_payload: object) -> str:
    """结构快照内容 hash(绑定布局,防错套)。稳定序列化后 sha256 前 16 位。"""
    import json

    blob = json.dumps(rooms_payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
