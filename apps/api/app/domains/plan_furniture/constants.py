"""2D 家具库受控类别、空间归组与约束常量。"""

from __future__ import annotations

from dataclasses import dataclass

PLAN_FURNITURE_CODE_PREFIX = "PF-"
PLAN_FURNITURE_CODE_RANDOM_LENGTH = 8
PLAN_FURNITURE_CODE_GENERATE_MAX_ATTEMPTS = 10

CUSTOM_PRESET_PREFIX = "custom:"
ASSET_PRESET_PREFIX = "asset:"
SOFT_DECOR_CATEGORY = "soft-decor"

SOURCE_KIND_BUILTIN = "builtin"
SOURCE_KIND_CUSTOM = "custom"
PLAN_FURNITURE_SOURCE_KINDS = frozenset({SOURCE_KIND_BUILTIN, SOURCE_KIND_CUSTOM})
BUILTIN_CODE_PREFIX = "BUILTIN-"
# 目录新增品类：不进入控制图，暂不开放 3D 模型绑定（编辑器按款式显示程序化模型）。
CATALOG_EXTRA_CATEGORIES = frozenset(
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
        "water-heater",
        "treadmill",
        "wall-air-conditioner",
    }
)
NO_3D_CATEGORIES = frozenset({SOFT_DECOR_CATEGORY, "rug"}) | CATALOG_EXTRA_CATEGORIES

STATUS_DRAFT = "draft"
STATUS_ACTIVE = "active"
STATUS_RETIRED = "retired"
PLAN_FURNITURE_STATUSES = frozenset({STATUS_DRAFT, STATUS_ACTIVE, STATUS_RETIRED})

RESIZE_MODE_PROPORTIONAL = "proportional"
RESIZE_MODE_FREE = "free"
RESIZE_MODES = frozenset({RESIZE_MODE_PROPORTIONAL, RESIZE_MODE_FREE})

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 4096 * 4096
TARGET_MAX_EDGE_PX = 768
SIGNED_URL_EXPIRES_SECONDS = 900

MIN_PLAN_DIMENSION_MM = 100
# 装饰画、挂镜等贴墙薄件只有几十毫米厚，深度下限单独放宽。
MIN_PLAN_DEPTH_MM = 10
MAX_PLAN_DIMENSION_MM = 10_000
MIN_HEIGHT_MM = 10
MAX_HEIGHT_MM = 4_000


@dataclass(frozen=True, slots=True)
class PlanFurnitureCategoryMeta:
    code: str
    label: str
    space_group: str
    default_width_mm: int
    default_depth_mm: int
    default_height_mm: int
    design_asset_category: str | None


# 对齐 scenes.document_layout.CATEGORY_MAPPINGS 的受控类别 + 软装 soft-decor
CATEGORY_META_LIST: tuple[PlanFurnitureCategoryMeta, ...] = (
    # 客厅
    PlanFurnitureCategoryMeta("sofa", "沙发", "客厅", 2400, 950, 850, "sofa"),
    PlanFurnitureCategoryMeta("coffee-table", "茶几", "客厅", 1100, 600, 450, "coffee_table"),
    PlanFurnitureCategoryMeta("tv-cabinet", "电视柜", "客厅", 1800, 400, 500, "tv_stand"),
    PlanFurnitureCategoryMeta("lounge-chair", "休闲椅", "客厅", 800, 850, 900, "lounge_chair"),
    PlanFurnitureCategoryMeta("side-table", "边几", "客厅", 500, 500, 550, "side_table"),
    PlanFurnitureCategoryMeta("rug", "地毯", "客厅", 2400, 1700, 10, None),
    PlanFurnitureCategoryMeta("curtain", "窗帘", "客厅", 1800, 180, 2600, "curtain"),
    # 卧室
    PlanFurnitureCategoryMeta("bed", "床", "卧室", 1800, 2000, 900, "bed"),
    PlanFurnitureCategoryMeta("kids-bed", "儿童床", "卧室", 1200, 2000, 900, "children_bed"),
    PlanFurnitureCategoryMeta("wardrobe", "衣柜", "卧室", 2400, 600, 2200, "wardrobe"),
    PlanFurnitureCategoryMeta("nightstand", "床头柜", "卧室", 500, 450, 500, "nightstand"),
    PlanFurnitureCategoryMeta("dresser", "梳妆台", "卧室", 1000, 450, 750, "dresser"),
    # 餐厅
    PlanFurnitureCategoryMeta("dining-set", "餐桌椅组", "餐厅", 1600, 1800, 850, "dining_set"),
    PlanFurnitureCategoryMeta("dining-table", "餐桌", "餐厅", 1400, 800, 750, "dining_table"),
    PlanFurnitureCategoryMeta("chair", "椅子", "餐厅", 450, 500, 850, "chair"),
    PlanFurnitureCategoryMeta("sideboard", "餐边柜", "餐厅", 1600, 400, 900, "sideboard"),
    # 书房
    PlanFurnitureCategoryMeta("desk", "书桌", "书房", 1400, 600, 750, "desk"),
    PlanFurnitureCategoryMeta("bookshelf", "书架", "书房", 1200, 350, 1800, "bookshelf"),
    # 厨房
    PlanFurnitureCategoryMeta("kitchen-cabinet", "橱柜", "厨房", 1200, 600, 850, "kitchen_cabinet"),
    PlanFurnitureCategoryMeta("stove", "灶台柜", "厨房", 800, 600, 850, "cooktop"),
    PlanFurnitureCategoryMeta("sink", "水槽柜", "厨房", 800, 600, 850, "kitchen_sink"),
    PlanFurnitureCategoryMeta("refrigerator", "冰箱", "厨房", 900, 700, 1800, "refrigerator"),
    # 卫浴
    PlanFurnitureCategoryMeta("toilet", "马桶", "卫浴", 700, 800, 800, "toilet"),
    PlanFurnitureCategoryMeta("washbasin", "洗手台", "卫浴", 800, 500, 850, "washbasin"),
    PlanFurnitureCategoryMeta("vanity", "浴室柜", "卫浴", 1000, 500, 850, "vanity"),
    PlanFurnitureCategoryMeta("shower", "淋浴区", "卫浴", 900, 900, 2100, "shower"),
    # 玄关阳台
    PlanFurnitureCategoryMeta(
        "washing-machine", "洗衣机", "玄关阳台", 600, 650, 850, "washing_machine"
    ),
    PlanFurnitureCategoryMeta("shoe-cabinet", "鞋柜", "玄关阳台", 1200, 350, 1000, "shoe_cabinet"),
    PlanFurnitureCategoryMeta(
        "storage-cabinet", "储物柜", "玄关阳台", 1200, 450, 1800, "storage_cabinet"
    ),
    PlanFurnitureCategoryMeta("coat-rack", "衣帽架", "玄关阳台", 500, 500, 1700, "clothes_rack"),
    # 墙面装饰（尺寸与 plan-editor 目录一致，离地高度由 plan-editor 目录提供）
    PlanFurnitureCategoryMeta("wall-art", "装饰画", "墙面装饰", 900, 40, 600, "wall_art"),
    PlanFurnitureCategoryMeta("wall-mirror", "挂镜", "墙面装饰", 600, 30, 900, "wall_mirror"),
    PlanFurnitureCategoryMeta("wall-tv", "壁挂电视", "墙面装饰", 1450, 60, 830, "wall_tv"),
    PlanFurnitureCategoryMeta("wall-shelf", "壁挂置物架", "墙面装饰", 1000, 250, 40, "wall_shelf"),
    PlanFurnitureCategoryMeta("wall-lamp", "壁灯", "墙面装饰", 200, 150, 300, "wall_lamp"),
    # 目录新增品类（尺寸与 plan-editor 目录一致；不进入 AI 控制图，不可绑定 3D 资产）
    PlanFurnitureCategoryMeta("floor-lamp", "落地灯", "客厅", 450, 450, 1580, None),
    PlanFurnitureCategoryMeta("plant", "绿植", "客厅", 500, 500, 1420, None),
    PlanFurnitureCategoryMeta("floor-air-conditioner", "柜机空调", "客厅", 500, 380, 1800, None),
    PlanFurnitureCategoryMeta("air-purifier", "空气净化器", "客厅", 400, 300, 720, None),
    PlanFurnitureCategoryMeta("piano", "立式钢琴", "客厅", 1500, 600, 1280, None),
    PlanFurnitureCategoryMeta("bay-cushion", "飘窗垫", "卧室", 1800, 520, 530, None),
    PlanFurnitureCategoryMeta("kitchen-island", "岛台", "厨房", 1800, 900, 890, None),
    PlanFurnitureCategoryMeta("dishwasher", "洗碗机", "厨房", 600, 600, 840, None),
    PlanFurnitureCategoryMeta("bathtub", "浴缸", "卫浴", 1600, 750, 560, None),
    PlanFurnitureCategoryMeta("water-heater", "电热水器", "卫浴", 800, 450, 880, None),
    PlanFurnitureCategoryMeta("treadmill", "跑步机", "玄关阳台", 800, 1800, 1290, None),
    PlanFurnitureCategoryMeta("wall-air-conditioner", "挂机空调", "墙面装饰", 900, 250, 330, None),
    # 软装（不进入 AI 控制图，不可绑定 3D 资产）
    PlanFurnitureCategoryMeta(
        SOFT_DECOR_CATEGORY, "软装 · 跳过控制图", "客厅", 600, 600, 1200, None
    ),
)

CATEGORY_META_BY_CODE: dict[str, PlanFurnitureCategoryMeta] = {
    item.code: item for item in CATEGORY_META_LIST
}

CATEGORY_META_BY_DESIGN_ASSET_CATEGORY: dict[str, PlanFurnitureCategoryMeta] = {
    item.design_asset_category: item
    for item in CATEGORY_META_LIST
    if item.design_asset_category is not None
}

# 没有同名编辑器类别、但外形用途相近的资产类别。灯具等其余类别没有可替代的编辑器类别。
SIMILAR_LAYOUT_CATEGORIES: dict[str, str] = {
    "armchair": "lounge-chair",
    "dining_chair": "chair",
    "stool": "chair",
    "rug": "rug",
}

BUILTIN_CATEGORY_META_LIST: tuple[PlanFurnitureCategoryMeta, ...] = tuple(
    item for item in CATEGORY_META_LIST if item.code != SOFT_DECOR_CATEGORY
)


def builtin_code_for_category(category_code: str) -> str:
    return f"{BUILTIN_CODE_PREFIX}{category_code.upper()}"
