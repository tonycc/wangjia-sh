"""统一物品类别与空间策略的只读基线注册表。

这个模块只保存纯数据，不导入数据库、场景编译器或布局求解器。它是
SEM-LAYOUT-001 的盘点基线，不会自动替换当前 ``semantic_categories`` 的生产
投影。后续任务会在完成来源、迁移和契约验证后消费这里的稳定 code。

推荐空间是软偏好；``required_conditions`` 表示仍需由实际场景和模型证据确认的
硬条件。这里的示例关系不能被前端复制成另一份生产策略表。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

CATEGORY_REGISTRY_VERSION = "semantic-layout-category-registry-v2"
SPATIAL_VOCABULARY_VERSION = "semantic-layout-spatial-vocabulary-v1"

MountingMode = Literal["floor", "wall", "ceiling", "tabletop", "composite"]
AutoLayoutSupport = Literal["legacy_supported", "pending_evidence", "historical_only"]
CompositionRole = Literal["single", "dining_table", "dining_chair", "dining_set", "historical"]

PLACEMENT_PROFILES: dict[str, str] = {
    "seating_basic": "座椅基础规则",
    "dining_chair_around_table": "围桌座椅规则",
    "floor_table": "落地桌体规则",
    "wall_cabinet": "靠墙柜体规则",
    "floor_bed": "床体基础规则",
    "floor_fixture": "落地设备规则",
    "mountable_fixture": "设备安装形态规则",
    "ceiling_mount": "天花安装规则",
    "wall_mount": "壁面安装规则",
    "floor_support": "落地支架规则",
    "floor_covering": "地面铺设规则",
    "tabletop_support": "台面依附规则",
    "dining_set_footprint": "整组足迹规则",
    "legacy_unresolved": "历史类别待核对",
}

_VALID_MOUNTING_MODES = frozenset({"floor", "wall", "ceiling", "tabletop", "composite"})
_VALID_SUPPORT_STATES = frozenset({"legacy_supported", "pending_evidence", "historical_only"})
_VALID_COMPOSITION_ROLES = frozenset(
    {"single", "dining_table", "dining_chair", "dining_set", "historical"}
)


@dataclass(frozen=True)
class RoomTypeDefinition:
    code: str
    label: str
    legacy_aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class ZoneTypeDefinition:
    code: str
    label: str


@dataclass(frozen=True)
class SpatialRecommendation:
    room_type_code: str
    zone_type_code: str | None = None
    priority: int = 0


@dataclass(frozen=True)
class CategoryDefinition:
    code: str
    label: str
    placement_profile: str
    mounting_modes: tuple[MountingMode, ...]
    composition_role: CompositionRole = "single"
    auto_layout_support: AutoLayoutSupport = "pending_evidence"
    aliases: tuple[str, ...] = ()
    legacy_furniture_name: str | None = None
    recommended_contexts: tuple[SpatialRecommendation, ...] = ()
    required_conditions: tuple[str, ...] = ()


ROOM_TYPES: tuple[RoomTypeDefinition, ...] = (
    RoomTypeDefinition("living", "客厅", ("living_room", "起居室")),
    RoomTypeDefinition("living_dining", "客餐厅", ("living dining",)),
    RoomTypeDefinition("bedroom", "卧室"),
    RoomTypeDefinition("master_bedroom", "主卧"),
    RoomTypeDefinition("guest_bedroom", "次卧", ("客卧",)),
    RoomTypeDefinition("children_room", "儿童房", ("children",)),
    RoomTypeDefinition("study", "书房"),
    RoomTypeDefinition("dining", "餐厅"),
    RoomTypeDefinition("kitchen", "厨房"),
    RoomTypeDefinition("bathroom", "卫生间", ("洗手间",)),
    RoomTypeDefinition("balcony", "阳台"),
    RoomTypeDefinition("laundry", "洗衣房"),
    RoomTypeDefinition("entrance", "玄关", ("entry", "foyer")),
    RoomTypeDefinition("cloakroom", "衣帽间", ("closet",)),
    RoomTypeDefinition("storage", "储物间", ("utility",)),
    RoomTypeDefinition("corridor", "走廊"),
    RoomTypeDefinition("other", "其他", ("补充空间",)),
)

ZONE_TYPES: tuple[ZoneTypeDefinition, ...] = (
    ZoneTypeDefinition("study", "学习区"),
    ZoneTypeDefinition("office", "办公区"),
    ZoneTypeDefinition("meeting", "会客区"),
    ZoneTypeDefinition("reading", "阅读区"),
    ZoneTypeDefinition("dining", "就餐区"),
    ZoneTypeDefinition("storage", "储物区"),
    ZoneTypeDefinition("display", "展示区"),
    ZoneTypeDefinition("dressing", "更衣区"),
    ZoneTypeDefinition("sleep", "睡眠区"),
    ZoneTypeDefinition("cooking", "烹饪区"),
    ZoneTypeDefinition("preparation", "备餐区"),
    ZoneTypeDefinition("washing", "洗漱区"),
    ZoneTypeDefinition("toilet", "如厕区"),
    ZoneTypeDefinition("shower", "淋浴区"),
    ZoneTypeDefinition("laundry", "洗衣区"),
    ZoneTypeDefinition("entrance", "入户区"),
    ZoneTypeDefinition("lighting", "照明区"),
)


def _context(
    room_type_code: str,
    zone_type_code: str | None = None,
    priority: int = 0,
) -> SpatialRecommendation:
    return SpatialRecommendation(room_type_code, zone_type_code, priority)


def _category(
    code: str,
    label: str,
    placement_profile: str,
    mounting_modes: tuple[MountingMode, ...],
    *,
    composition_role: CompositionRole = "single",
    auto_layout_support: AutoLayoutSupport = "pending_evidence",
    aliases: tuple[str, ...] = (),
    legacy_furniture_name: str | None = None,
    contexts: tuple[SpatialRecommendation, ...] = (),
    conditions: tuple[str, ...] = (),
) -> CategoryDefinition:
    return CategoryDefinition(
        code=code,
        label=label,
        placement_profile=placement_profile,
        mounting_modes=mounting_modes,
        composition_role=composition_role,
        auto_layout_support=auto_layout_support,
        aliases=aliases,
        legacy_furniture_name=legacy_furniture_name,
        recommended_contexts=contexts,
        required_conditions=conditions,
    )


# 41 个目标条目 + 1 个需要保留识别但不启用新自动摆放的历史条目。
# 推荐关系是可复查的基线，任务 001 完成实际来源核对后才允许被后续任务消费。
CATEGORY_REGISTRY: tuple[CategoryDefinition, ...] = (
    _category(
        "sofa",
        "沙发",
        "seating_basic",
        ("floor",),
        auto_layout_support="legacy_supported",
        legacy_furniture_name="沙发",
        contexts=(_context("living", "meeting", 10), _context("living_dining", "meeting", 20)),
        conditions=("floor_support", "passage_clearance"),
    ),
    _category(
        "chair",
        "椅子",
        "seating_basic",
        ("floor",),
        auto_layout_support="legacy_supported",
        legacy_furniture_name="座椅",
        contexts=(_context("living", "meeting", 20), _context("study", "office", 30)),
        conditions=("floor_support", "passage_clearance"),
    ),
    _category(
        "armchair",
        "单人沙发椅",
        "seating_basic",
        ("floor",),
        contexts=(
            _context("living", "meeting"),
            _context("bedroom", "reading"),
            _context("study", "reading"),
        ),
        conditions=("floor_support", "passage_clearance"),
    ),
    _category(
        "lounge_chair",
        "休闲椅",
        "seating_basic",
        ("floor",),
        legacy_furniture_name="休闲椅",
        contexts=(
            _context("living", "reading"),
            _context("bedroom", "reading"),
            _context("study", "reading"),
        ),
        conditions=("floor_support", "passage_clearance"),
    ),
    _category(
        "dining_chair",
        "餐椅",
        "dining_chair_around_table",
        ("floor",),
        composition_role="dining_chair",
        legacy_furniture_name="餐椅",
        contexts=(_context("dining", "dining"), _context("living_dining", "dining")),
        conditions=("floor_support", "dining_table", "pull_out_clearance"),
    ),
    _category(
        "stool",
        "凳子",
        "seating_basic",
        ("floor",),
        contexts=(_context("kitchen", "preparation"), _context("dining", "dining")),
        conditions=("floor_support", "passage_clearance"),
    ),
    _category(
        "coffee_table",
        "茶几",
        "floor_table",
        ("floor",),
        auto_layout_support="legacy_supported",
        legacy_furniture_name="茶几",
        contexts=(_context("living", "meeting"), _context("living_dining", "meeting")),
        conditions=("floor_support", "passage_clearance"),
    ),
    _category(
        "table",
        "桌类（通用）",
        "floor_table",
        ("floor",),
        auto_layout_support="legacy_supported",
        conditions=("floor_support", "passage_clearance"),
    ),
    _category(
        "dining_table",
        "餐桌",
        "floor_table",
        ("floor",),
        composition_role="dining_table",
        legacy_furniture_name="餐桌",
        contexts=(_context("dining", "dining"), _context("living_dining", "dining")),
        conditions=("floor_support", "dining_zone", "passage_clearance"),
    ),
    _category(
        "desk",
        "书桌",
        "floor_table",
        ("floor",),
        legacy_furniture_name="书桌",
        contexts=(
            _context("study", "study", 10),
            _context("bedroom", "office", 20),
            _context("children_room", "study", 30),
        ),
        conditions=("floor_support", "user_clearance", "passage_clearance"),
    ),
    _category(
        "side_table",
        "边几",
        "floor_table",
        ("floor",),
        contexts=(_context("living", "reading"), _context("bedroom", "reading")),
        conditions=("floor_support", "passage_clearance"),
    ),
    _category(
        "console_table",
        "玄关台",
        "floor_table",
        ("floor",),
        contexts=(_context("entrance", "entrance"),),
        conditions=("floor_support", "passage_clearance"),
    ),
    _category(
        "tv_stand",
        "电视柜",
        "wall_cabinet",
        ("floor",),
        auto_layout_support="legacy_supported",
        legacy_furniture_name="电视柜",
        contexts=(_context("living", "meeting"), _context("living_dining", "meeting")),
        conditions=("floor_support", "wall_clearance", "passage_clearance"),
    ),
    _category(
        "sideboard",
        "餐边柜",
        "wall_cabinet",
        ("floor",),
        auto_layout_support="legacy_supported",
        legacy_furniture_name="餐边柜",
        contexts=(_context("dining", "dining"), _context("living_dining", "dining")),
        conditions=("floor_support", "wall_clearance", "passage_clearance"),
    ),
    _category(
        "bookshelf",
        "书架",
        "wall_cabinet",
        ("floor",),
        legacy_furniture_name="书架",
        contexts=(
            _context("study", "storage"),
            _context("bedroom", "study"),
            _context("children_room", "study"),
        ),
        conditions=("floor_support", "wall_support", "passage_clearance"),
    ),
    _category(
        "storage_cabinet",
        "储物柜",
        "wall_cabinet",
        ("floor",),
        legacy_furniture_name="储物柜",
        contexts=(_context("storage", "storage"), _context("cloakroom", "storage")),
        conditions=("floor_support", "wall_clearance", "passage_clearance"),
    ),
    _category(
        "shoe_cabinet",
        "鞋柜",
        "wall_cabinet",
        ("floor",),
        legacy_furniture_name="鞋柜",
        contexts=(_context("entrance", "entrance"),),
        conditions=("floor_support", "wall_clearance", "passage_clearance"),
    ),
    _category(
        "display_cabinet",
        "展示柜",
        "wall_cabinet",
        ("floor",),
        contexts=(_context("living", "display"), _context("study", "display")),
        conditions=("floor_support", "wall_clearance", "passage_clearance"),
    ),
    _category(
        "dresser",
        "斗柜",
        "wall_cabinet",
        ("floor",),
        contexts=(_context("bedroom", "storage"), _context("children_room", "storage")),
        conditions=("floor_support", "wall_clearance", "passage_clearance"),
    ),
    _category(
        "wardrobe",
        "衣柜",
        "wall_cabinet",
        ("floor",),
        auto_layout_support="legacy_supported",
        aliases=("closet",),
        legacy_furniture_name="衣柜",
        contexts=(_context("bedroom", "storage"), _context("cloakroom", "dressing")),
        conditions=("floor_support", "wall_clearance", "door_clearance", "passage_clearance"),
    ),
    _category(
        "clothes_rack",
        "挂衣架",
        "floor_support",
        ("floor",),
        legacy_furniture_name="挂衣架",
        contexts=(_context("cloakroom", "dressing"),),
        conditions=("floor_support", "passage_clearance"),
    ),
    _category(
        "bed",
        "床",
        "floor_bed",
        ("floor",),
        auto_layout_support="legacy_supported",
        legacy_furniture_name="床",
        contexts=(
            _context("bedroom", "sleep"),
            _context("master_bedroom", "sleep"),
            _context("guest_bedroom", "sleep"),
        ),
        conditions=("floor_support", "passage_clearance", "bedside_clearance"),
    ),
    _category(
        "children_bed",
        "儿童床",
        "floor_bed",
        ("floor",),
        legacy_furniture_name="儿童床",
        contexts=(_context("children_room", "sleep"),),
        conditions=("floor_support", "passage_clearance", "bedside_clearance"),
    ),
    _category(
        "nightstand",
        "床头柜",
        "wall_cabinet",
        ("floor",),
        auto_layout_support="legacy_supported",
        legacy_furniture_name="床头柜",
        contexts=(
            _context("bedroom", "sleep"),
            _context("master_bedroom", "sleep"),
            _context("guest_bedroom", "sleep"),
        ),
        conditions=("floor_support", "bedside_clearance", "passage_clearance"),
    ),
    _category(
        "kitchen_cabinet",
        "橱柜",
        "wall_cabinet",
        ("floor",),
        legacy_furniture_name="橱柜",
        contexts=(_context("kitchen", "cooking"), _context("kitchen", "preparation")),
        conditions=("floor_support", "wall_clearance", "installation_evidence"),
    ),
    _category(
        "cooktop",
        "灶台",
        "mountable_fixture",
        ("floor", "tabletop"),
        legacy_furniture_name="灶台",
        contexts=(_context("kitchen", "cooking"),),
        conditions=("support_slot", "installation_evidence", "passage_clearance"),
    ),
    _category(
        "kitchen_sink",
        "水槽",
        "mountable_fixture",
        ("floor", "tabletop"),
        legacy_furniture_name="水槽",
        contexts=(_context("kitchen", "preparation"),),
        conditions=("support_slot", "installation_evidence", "passage_clearance"),
    ),
    _category(
        "vanity",
        "浴室柜",
        "mountable_fixture",
        ("floor", "wall", "tabletop"),
        contexts=(_context("bathroom", "washing"),),
        conditions=("installation_evidence", "support_slot", "passage_clearance"),
    ),
    _category(
        "washbasin",
        "洗手台",
        "mountable_fixture",
        ("floor", "wall", "tabletop"),
        legacy_furniture_name="洗手台",
        contexts=(_context("bathroom", "washing"),),
        conditions=("installation_evidence", "support_slot", "passage_clearance"),
    ),
    _category(
        "toilet",
        "马桶",
        "floor_fixture",
        ("floor",),
        auto_layout_support="legacy_supported",
        aliases=("bathroom",),
        legacy_furniture_name="马桶",
        contexts=(_context("bathroom", "toilet"),),
        conditions=("floor_support", "installation_evidence", "passage_clearance"),
    ),
    _category(
        "shower",
        "淋浴",
        "mountable_fixture",
        ("floor", "wall"),
        legacy_furniture_name="淋浴",
        contexts=(_context("bathroom", "shower"),),
        conditions=("installation_evidence", "passage_clearance"),
    ),
    _category(
        "washing_machine",
        "洗衣机",
        "floor_fixture",
        ("floor",),
        legacy_furniture_name="洗衣机",
        contexts=(
            _context("balcony", "laundry"),
            _context("bathroom", "laundry"),
            _context("laundry", "laundry"),
        ),
        conditions=("floor_support", "installation_evidence", "passage_clearance"),
    ),
    _category(
        "lighting",
        "灯具（通用）",
        "mountable_fixture",
        ("floor", "wall", "ceiling", "tabletop"),
        auto_layout_support="pending_evidence",
        aliases=("lamp",),
        contexts=(
            _context("living", "lighting"),
            _context("bedroom", "lighting"),
            _context("study", "lighting"),
        ),
        conditions=("mounting_mode_evidence",),
    ),
    _category(
        "ceiling_lamp",
        "吸顶灯",
        "ceiling_mount",
        ("ceiling",),
        contexts=(
            _context("living", "lighting"),
            _context("bedroom", "lighting"),
            _context("study", "lighting"),
        ),
        conditions=("ceiling_support", "mounting_mode_evidence"),
    ),
    _category(
        "pendant_lamp",
        "吊灯",
        "ceiling_mount",
        ("ceiling",),
        contexts=(
            _context("living", "lighting"),
            _context("dining", "lighting"),
            _context("living_dining", "lighting"),
        ),
        conditions=("ceiling_support", "mounting_mode_evidence", "head_clearance"),
    ),
    _category(
        "floor_lamp",
        "落地灯",
        "floor_fixture",
        ("floor",),
        contexts=(
            _context("living", "reading"),
            _context("bedroom", "reading"),
            _context("study", "reading"),
        ),
        conditions=("floor_support", "passage_clearance"),
    ),
    _category(
        "table_lamp",
        "台灯",
        "tabletop_support",
        ("tabletop",),
        contexts=(_context("study", "office"), _context("bedroom", "reading")),
        conditions=("support_slot", "mounting_mode_evidence"),
    ),
    _category(
        "wall_lamp",
        "壁灯",
        "wall_mount",
        ("wall",),
        contexts=(_context("living", "lighting"), _context("bedroom", "lighting")),
        conditions=("wall_support", "mounting_mode_evidence"),
    ),
    _category(
        "dining_set",
        "餐桌椅组合",
        "dining_set_footprint",
        ("composite",),
        composition_role="dining_set",
        contexts=(_context("dining", "dining"), _context("living_dining", "dining")),
        conditions=("floor_support", "dining_zone", "passage_clearance", "complete_group_evidence"),
    ),
    _category(
        "dining",
        "餐桌椅（历史）",
        "legacy_unresolved",
        ("composite",),
        composition_role="historical",
        auto_layout_support="historical_only",
        aliases=("餐桌椅",),
        conditions=("historical_shape_evidence",),
    ),
    _category(
        "kitchen_wall_cabinet", "厨房吊柜", "wall_mount", ("wall",),
        legacy_furniture_name="厨房吊柜",
        contexts=(_context("kitchen", "storage"),),
        conditions=("wall_support", "wall_clearance", "passage_clearance"),
    ),
    _category(
        "rug", "地毯", "floor_covering", ("floor",),
        legacy_furniture_name="地毯",
        contexts=(_context("living", "meeting"), _context("living_dining", "meeting")),
        conditions=("floor_support", "passage_clearance"),
    ),
    _category(
        "curtain",
        "窗帘",
        "wall_mount",
        ("wall", "ceiling"),
        aliases=("布帘", "纱帘", "落地窗帘", "drape"),
        contexts=(
            _context("living"),
            _context("living_dining"),
            _context("bedroom"),
            _context("master_bedroom"),
            _context("guest_bedroom"),
            _context("study"),
            _context("balcony"),
        ),
        conditions=("wall_support", "mounting_mode_evidence"),
    ),
    _category(
        "wall_art",
        "装饰画",
        "wall_mount",
        ("wall",),
        aliases=("挂画", "墙画"),
        contexts=(
            _context("living", "display"),
            _context("living_dining", "display"),
            _context("bedroom", "display"),
        ),
        conditions=("wall_support", "wall_clearance"),
    ),
    _category(
        "wall_mirror",
        "挂镜",
        "wall_mount",
        ("wall",),
        aliases=("壁镜", "墙镜"),
        contexts=(
            _context("bathroom", "washing"),
            _context("bedroom", "dressing"),
            _context("entrance", "entrance"),
        ),
        conditions=("wall_support", "wall_clearance"),
    ),
    _category(
        "wall_tv",
        "壁挂电视",
        "wall_mount",
        ("wall",),
        aliases=("挂墙电视",),
        contexts=(
            _context("living", "meeting"),
            _context("living_dining", "meeting"),
            _context("bedroom", "sleep"),
        ),
        conditions=("wall_support", "wall_clearance"),
    ),
    _category(
        "wall_shelf",
        "壁挂置物架",
        "wall_mount",
        ("wall",),
        aliases=("墙面置物架",),
        contexts=(
            _context("study", "display"),
            _context("living", "display"),
            _context("kitchen", "storage"),
        ),
        conditions=("wall_support", "wall_clearance"),
    ),
)


ROOM_TYPE_BY_CODE = {item.code: item for item in ROOM_TYPES}
ZONE_TYPE_BY_CODE = {item.code: item for item in ZONE_TYPES}
CATEGORY_BY_CODE = {item.code: item for item in CATEGORY_REGISTRY}
CATEGORY_CODES = frozenset(CATEGORY_BY_CODE)
_CATEGORY_CODE_BY_ALIAS = {
    alias.strip().lower(): item.code for item in CATEGORY_REGISTRY for alias in item.aliases
}

# 历史资产 raw semantic_category 的一次性兼容投影。它们不是新的类别定义，
# 只在 typed slot 已确定标准类别后帮助旧资产完成读取迁移；新录入仍应使用标准 code。
LEGACY_RAW_CATEGORY_COMPATIBILITY: dict[str, tuple[str, ...]] = {
    "storage_cabinet": ("storage",),
}

# 当前 FURNITURE_CATALOG 的中文名称只在盘点和复现报告中使用；001 不把它接入运行时
# matcher。餐桌/座椅的独立组合语义由 005 冻结，当前名称映射不能视为生产切换。

LEGACY_CONTROLLED_CATEGORY_CODES = frozenset(
    {
        "sofa",
        "chair",
        "coffee_table",
        "table",
        "tv_stand",
        "bed",
        "nightstand",
        "wardrobe",
        "dining",
        "sideboard",
        "vanity",
        "lighting",
        "toilet",
    }
)

BASELINE_REVIEW_NOTES: tuple[str, ...] = (
    "推荐空间与功能区关系必须以结构化来源核对，设计稿示例不能直接变成生产枚举。",
    "当前餐桌仍是整组足迹语义；dining_table/dining_chair 的独立组合留给 SEM-LAYOUT-005。",
    "当前房间名称、room_type 和 zone 来源存在混用；规范化入口留给 SEM-LAYOUT-002。",
    "新增类别的模型形态、安装证据和真实尺寸尚未完成存量盘点，不能因注册表存在而宣称自动布局可用。",
)


def registry_category(code: str) -> CategoryDefinition | None:
    """返回标准类别定义；不会解析数据库中的租户自定义类别。"""

    return CATEGORY_BY_CODE.get(code.strip().lower())


def normalize_registry_category(value: str | None) -> str | None:
    """将标准类别 code/别名归一化为唯一注册表 code。"""

    normalized = str(value or "").strip().lower()
    if not normalized:
        return None
    if normalized in CATEGORY_BY_CODE:
        return normalized
    return _CATEGORY_CODE_BY_ALIAS.get(normalized)


def registry_codes() -> tuple[str, ...]:
    """按注册表稳定顺序返回标准类别编码。"""

    return tuple(item.code for item in CATEGORY_REGISTRY)


def registry_seed_rows() -> tuple[tuple[str, str, str, list[str], int], ...]:
    """返回数据库全局类别种子投影；layout_category 与标准 code 同码。"""

    return tuple(
        (item.code, item.label, item.code, list(item.aliases), (index + 1) * 10)
        for index, item in enumerate(CATEGORY_REGISTRY)
    )


def validate_compatibility_projection(codes: Iterable[str]) -> tuple[str, ...]:
    """校验旧 ``layout_categories`` 投影中的编码是否来自唯一注册表。"""

    errors: list[str] = []
    seen: set[str] = set()
    for raw_code in codes:
        code = str(raw_code).strip().lower()
        if code in seen:
            errors.append(f"duplicate compatibility code: {code}")
        seen.add(code)
        if code not in CATEGORY_CODES:
            errors.append(f"compatibility code is not registered: {code}")
    return tuple(errors)


def validate_category_registry() -> tuple[str, ...]:
    """返回注册表结构错误，不触碰数据库，也不修改运行时配置。"""

    errors: list[str] = []
    if len(CATEGORY_REGISTRY) != 47:
        errors.append(f"expected 47 categories, got {len(CATEGORY_REGISTRY)}")
    if len(CATEGORY_BY_CODE) != len(CATEGORY_REGISTRY):
        errors.append("category codes are not unique")

    known_names: dict[str, str] = {}
    for item in CATEGORY_REGISTRY:
        if not item.code or item.code != item.code.lower():
            errors.append(f"invalid category code: {item.code}")
        if item.placement_profile not in PLACEMENT_PROFILES:
            errors.append(f"unknown placement profile: {item.code}/{item.placement_profile}")
        if item.auto_layout_support not in _VALID_SUPPORT_STATES:
            errors.append(f"unknown auto-layout state: {item.code}/{item.auto_layout_support}")
        if item.composition_role not in _VALID_COMPOSITION_ROLES:
            errors.append(f"unknown composition role: {item.code}/{item.composition_role}")
        if not item.mounting_modes:
            errors.append(f"missing mounting mode: {item.code}")
        if any(mode not in _VALID_MOUNTING_MODES for mode in item.mounting_modes):
            errors.append(f"unknown mounting mode: {item.code}")
        if not item.required_conditions:
            errors.append(f"missing condition baseline: {item.code}")
        for value in (item.code, *item.aliases):
            normalized = value.strip().lower()
            owner = known_names.get(normalized)
            if owner is not None and owner != item.code:
                errors.append(f"code/alias collision: {normalized} ({owner}, {item.code})")
            known_names[normalized] = item.code
        for context in item.recommended_contexts:
            if context.room_type_code not in ROOM_TYPE_BY_CODE:
                errors.append(f"unknown room type: {item.code}/{context.room_type_code}")
            if context.zone_type_code and context.zone_type_code not in ZONE_TYPE_BY_CODE:
                errors.append(f"unknown zone type: {item.code}/{context.zone_type_code}")
        if item.composition_role == "dining_table" and item.code != "dining_table":
            errors.append(f"dining table role mismatch: {item.code}")
        if item.composition_role == "dining_chair" and item.code != "dining_chair":
            errors.append(f"dining chair role mismatch: {item.code}")
        if item.composition_role == "dining_set" and item.code != "dining_set":
            errors.append(f"dining set role mismatch: {item.code}")
    return tuple(errors)
