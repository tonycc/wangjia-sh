"""户型方案文档家具 → 冻结布局（RENDER-DOC）。

方案文档的坐标与结构快照同为世界毫米，不做任何变换；家具位置、尺寸、朝向
逐件照搬用户在编辑器里看到的结果，服务端不重新求解布局。
"""

from __future__ import annotations

from dataclasses import dataclass

from shapely.geometry import Point, Polygon

from app.domains.plan_documents.schemas import PlanDocument, PlanFurniture
from app.domains.plan_furniture.service import is_explicit_preset
from app.domains.rendering.control_maps import RoomGeometry, SpatialModel
from app.domains.rendering.layout_model import FurnitureItem, FurnitureLayout

DOCUMENT_LAYOUT_RULE_VERSION = "plan-document-layout-v1"
DINING_RULE_VERSION = "dining-group-v1"


@dataclass(frozen=True)
class CategoryMapping:
    """编辑器类别在渲染链中的受控名称、摆位角色与标准类别。"""

    name: str  # 与语义色板、Prompt 同一受控词表
    role: str
    required_category: str | None


# 名称优先取语义色板已有词，避免多个未知类别都落到通用紫色（与床同色）。
CATEGORY_MAPPINGS: dict[str, CategoryMapping] = {
    "bed": CategoryMapping("床", "primary", "bed"),
    "kids-bed": CategoryMapping("儿童床", "primary", "children_bed"),
    "nightstand": CategoryMapping("床头柜", "storage", "nightstand"),
    "wardrobe": CategoryMapping("衣柜", "storage", "wardrobe"),
    "dresser": CategoryMapping("书桌", "desk", "dresser"),
    "sofa": CategoryMapping("沙发", "primary", "sofa"),
    "coffee-table": CategoryMapping("茶几", "central", "coffee_table"),
    "side-table": CategoryMapping("茶几", "central", "side_table"),
    "tv-cabinet": CategoryMapping("电视柜", "storage", "tv_stand"),
    "lounge-chair": CategoryMapping("座椅", "central", "lounge_chair"),
    "chair": CategoryMapping("座椅", "central", "chair"),
    "dining-set": CategoryMapping("餐桌", "central", "dining_set"),
    "dining-table": CategoryMapping("餐桌", "central", "dining_table"),
    "sideboard": CategoryMapping("餐边柜", "storage", "sideboard"),
    "desk": CategoryMapping("书桌", "desk", "desk"),
    "bookshelf": CategoryMapping("书架", "storage", "bookshelf"),
    "coat-rack": CategoryMapping("挂衣架", "central", "clothes_rack"),
    "shoe-cabinet": CategoryMapping("鞋柜", "storage", "shoe_cabinet"),
    "storage-cabinet": CategoryMapping("储物柜", "storage", "storage_cabinet"),
    "kitchen-cabinet": CategoryMapping("橱柜", "fixture", "kitchen_cabinet"),
    "stove": CategoryMapping("灶台", "fixture", "cooktop"),
    "sink": CategoryMapping("水槽", "fixture", "kitchen_sink"),
    "refrigerator": CategoryMapping("冰箱", "fixture", "refrigerator"),
    "washbasin": CategoryMapping("洗手台", "fixture", "washbasin"),
    "vanity": CategoryMapping("洗手台", "fixture", "vanity"),
    "toilet": CategoryMapping("马桶", "fixture", "toilet"),
    "shower": CategoryMapping("淋浴", "fixture", "shower"),
    "washing-machine": CategoryMapping("洗衣机", "fixture", "washing_machine"),
}
# 地毯、窗帘与自定义软装不进入控制图（避免被当成地台或体量）；交给风格自由发挥。
# 墙饰暂不进入控制图：布局项尚不携带离地高度，直接放行会变成落地体块。
SKIPPED_CATEGORIES = frozenset(
    {
        "rug",
        "curtain",
        "soft-decor",
        "wall-art",
        "wall-mirror",
        "wall-tv",
        "wall-shelf",
        "wall-lamp",
    }
)
# 目录新增品类暂不进入效果图：没有对应的控制图类别，摆了也不保证出现在图中。
UNRENDERED_CATEGORIES = frozenset(
    {
        "floor-lamp",
        "plant",
        "floor-air-conditioner",
        "air-purifier",
        "piano",
        "bay-cushion",
        "kitchen-island",
        "dishwasher",
        "bathtub",
        "treadmill",
        "water-heater",
        "wall-air-conditioner",
    }
)

# 编辑器房型 → 渲染场景房型名（与 semantic_expectation 别名表一致）。
ROOM_TYPE_LABELS: dict[str, str] = {
    "living_dining": "客餐厅",
    "living": "客厅",
    "dining": "餐厅",
    "bedroom": "卧室",
    "study": "书房",
    "kitchen": "厨房",
    "bathroom": "卫生间",
    "balcony": "阳台",
    "hallway": "玄关",
}
UNRENDERABLE_ROOM_TYPES = frozenset({"window_recess", "enclosed_recess", "unknown"})


class DocumentLayoutError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


def _polygon(room: RoomGeometry) -> Polygon:
    return Polygon([(point.x, point.y) for point in room.polygon]).buffer(0)


def match_document_room(
    document: PlanDocument,
    spatial_model: SpatialModel,
    document_room_id: str,
) -> RoomGeometry:
    """按房间锚点落在哪个结构房间内，把方案房间对应到结构快照房间。"""
    room = document.rooms.get(document_room_id)
    if room is None:
        raise DocumentLayoutError("document_room_missing", f"方案中没有房间 {document_room_id}")
    if room.type in UNRENDERABLE_ROOM_TYPES:
        raise DocumentLayoutError("document_room_unrenderable", f"房间类型 {room.type} 不支持出图")
    anchor = Point(room.anchor.x, room.anchor.y)
    matches = [r for r in spatial_model.rooms if len(r.polygon) >= 3 and _polygon(r).covers(anchor)]
    if not matches:
        raise DocumentLayoutError(
            "structure_room_missing", f"房间 {document_room_id} 的锚点不在任何结构房间内"
        )
    # 嵌套或贴边时取面积最小者，即最贴合锚点的房间。
    return min(matches, key=lambda r: _polygon(r).area)


def room_type_label(document: PlanDocument, document_room_id: str) -> str:
    room = document.rooms[document_room_id]
    return ROOM_TYPE_LABELS.get(room.type) or room.name or "空间"


def _item(
    room: RoomGeometry,
    furniture_id: str,
    furniture: PlanFurniture,
    mapping: CategoryMapping,
    origin: tuple[float, float],
    *,
    asset_id: str | None = None,
) -> FurnitureItem:
    slot_id = f"{room.id}:{furniture_id}"
    grouped = mapping.required_category in {"dining_set", "dining_table"}
    return FurnitureItem(
        slot_id=slot_id,
        name=mapping.name,
        role=mapping.role,
        x_mm=furniture.x - origin[0],
        y_mm=furniture.y - origin[1],
        width_mm=round(furniture.width),
        depth_mm=round(furniture.depth),
        height_mm=round(furniture.height),
        # 编辑器 rotation 是面宽方向，正面为其法向（+90°）；与渲染链 0=+x 逆时针同一坐标系。
        orientation_deg=(furniture.rotation + 90.0) % 360.0,
        asset_id=asset_id,
        required_category=mapping.required_category,
        group_id=f"{slot_id}:dining" if grouped else None,
        dining_rule_version=DINING_RULE_VERSION if grouped else None,
    )


def same_furniture_name(category_id: str, other_category_id: str) -> bool:
    """两个编辑器类别在控制图与 Prompt 中是否使用同一名称（例如椅子与休闲椅都是座椅）。"""
    if category_id == other_category_id:
        return True
    mapping = CATEGORY_MAPPINGS.get(category_id)
    other = CATEGORY_MAPPINGS.get(other_category_id)
    return mapping is not None and other is not None and mapping.name == other.name


def document_room_layout(
    document: PlanDocument,
    room: RoomGeometry,
    *,
    structure_hash: str,
    layout_revision: int = 0,
    custom_asset_bindings: dict[str, str] | None = None,
    builtin_asset_bindings: dict[str, str] | None = None,
    mismatched_presets: frozenset[tuple[str, str]] = frozenset(),
) -> FurnitureLayout:
    """取中心落在结构房间内的全部家具，原样转成冻结布局。

    mismatched_presets 为 (类别, presetId)，所指定的资产与家具类别不符，改为自动挑选。
    """
    polygon = _polygon(room)
    min_x, min_y, _, _ = polygon.bounds
    items: list[FurnitureItem] = []
    skipped: list[str] = []
    skipped_reasons: dict[str, str] = {}
    custom_map = custom_asset_bindings or {}
    builtin_map = builtin_asset_bindings or {}
    for furniture_id in sorted(document.furniture):
        furniture = document.furniture[furniture_id]
        if not polygon.covers(Point(furniture.x, furniture.y)):
            continue
        if furniture.categoryId in SKIPPED_CATEGORIES:
            skipped.append(furniture.categoryId)
            skipped_reasons[furniture.categoryId] = "软装与墙饰不进入控制图"
            continue
        if furniture.categoryId in UNRENDERED_CATEGORIES:
            skipped.append(furniture.categoryId)
            skipped_reasons[furniture.categoryId] = "该品类暂不进入效果图"
            continue
        mapping = CATEGORY_MAPPINGS.get(furniture.categoryId)
        if mapping is None:
            skipped.append(furniture.categoryId)
            skipped_reasons[furniture.categoryId] = "未登记的编辑器类别"
            continue
        if (furniture.categoryId, furniture.presetId) in mismatched_presets:
            explicit_asset_id = None
        elif is_explicit_preset(furniture.presetId):
            explicit_asset_id = custom_map.get(furniture.presetId)
        else:
            explicit_asset_id = builtin_map.get(furniture.categoryId)
        items.append(
            _item(
                room,
                furniture_id,
                furniture,
                mapping,
                (min_x, min_y),
                asset_id=explicit_asset_id,
            )
        )
    return FurnitureLayout(
        room_id=room.id,
        items=items,
        structure_hash=structure_hash,
        origin_world_x=min_x,
        origin_world_y=min_y,
        layout_revision=layout_revision,
        skipped=skipped,
        skipped_reasons=skipped_reasons,
        solver_type=DOCUMENT_LAYOUT_RULE_VERSION,
    )
