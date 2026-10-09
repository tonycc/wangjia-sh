"""SceneSpec V2 builder 使用的内部规范化契约。

该结构不允许持久化或进入生产回放。本模块只定义数据形状与来源语义，
不读写数据库、不调用外部服务。坐标单位统一为毫米；世界轴为
X=平面东、Y=高度向上、Z=平面北（与 perspective 嵌入 (x, height, y_plan) 一致）。
"""

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.floorplans.room_surfaces import RoomCeiling
from app.domains.rendering.sofa_geometry import SofaGeometry


class DiningIdentityFields(BaseModel):
    """可缺省的组合身份；旧单体不按名称或槽位字符串推断组合。"""

    group_id: str | None = Field(default=None, min_length=1)
    parent_slot_id: str | None = Field(default=None, min_length=1)
    seat_index: int | None = Field(default=None, ge=0, strict=True)
    dining_rule_version: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_dining_identity(self):
        values = (self.group_id, self.parent_slot_id, self.dining_rule_version)
        if any(value is not None and not value.strip() for value in values):
            raise ValueError("组合身份不得为空白")
        if self.group_id is None:
            if any(value is not None for value in (
                self.parent_slot_id, self.seat_index, self.dining_rule_version,
            )):
                raise ValueError("组合字段必须同时提供 group_id 和 dining_rule_version")
            return self
        if self.dining_rule_version is None:
            raise ValueError("组合缺少 dining_rule_version")
        if (self.parent_slot_id is None) != (self.seat_index is None):
            raise ValueError("父槽位与座位索引必须同时提供，根成员均为空")
        slot_id = getattr(self, "slot_id", getattr(self, "semantic_id", None))
        if self.parent_slot_id == slot_id and self.parent_slot_id:
            raise ValueError("成员不得引用自身")
        category = getattr(self, "required_category", None)
        if hasattr(self, "required_category"):
            expected = (
                ("dining_table", "dining_set")
                if self.parent_slot_id is None else ("dining_chair",)
            )
            if category not in expected:
                raise ValueError("组合成员类别与根/座位身份不匹配")
        return self

def validate_dining_members(items) -> None:
    """完整布局中拒绝孤立、跨组、重复座位和不一致空间引用。"""
    groups = {}
    for item in items:
        if item.group_id is not None:
            groups.setdefault(item.group_id, []).append(item)
    for members in groups.values():
        roots = [item for item in members if item.parent_slot_id is None]
        if len(roots) != 1:
            raise ValueError("组合必须有唯一根成员")
        root = roots[0]
        if getattr(root, "required_category", None) == "dining_set" and len(members) != 1:
            raise ValueError("完整套组不得另带餐椅")
        seats = set()
        slots = set()
        for item in members:
            slot_id = getattr(item, "slot_id", getattr(item, "semantic_id", None))
            if slot_id in slots:
                raise ValueError("组合成员槽位重复")
            slots.add(slot_id)
            for key in (
                "dining_rule_version", "room_type_code", "zone_id",
                "zone_type_code", "spatial_context_hash",
            ):
                if getattr(item, key, None) != getattr(root, key, None):
                    raise ValueError("组合成员版本或空间上下文不一致")
            if item is root:
                continue
            root_slot = getattr(root, "slot_id", getattr(root, "semantic_id", None))
            if item.parent_slot_id != root_slot or item.seat_index in seats:
                raise ValueError("组合父槽位错误或座位索引重复")
            seats.add(item.seat_index)


SCHEMA_VERSION: Literal[1] = 1
CANONICAL_RULES_VERSION = "scene-canonical-v1"
BUILDER_RULE_VERSION = "scene-builder-v1"
DEFAULTS_RULE_VERSION = "scene-defaults-v1"
OPENING_HEIGHTS_RULE_VERSION = "scene-opening-heights-v1"
HASH_ALGORITHM: Literal["sha256"] = "sha256"

# metadata.rule_versions 必须与此冻结表完全一致（键与值）
REQUIRED_RULE_VERSIONS: dict[str, str] = {
    "builder": BUILDER_RULE_VERSION,
    "defaults": DEFAULTS_RULE_VERSION,
    "opening_heights": OPENING_HEIGHTS_RULE_VERSION,
    "canonical": CANONICAL_RULES_VERSION,
}

# 重复表达一致性容差（mm）；与 FLOAT_DECIMALS=3 对齐
COORD_CONSISTENCY_EPS_MM = 1e-3
# 水平 FOV 必须落在开区间 (0, 180)，否则透视投影退化
MIN_FOV_HORIZONTAL_DEG = 1e-3
MAX_FOV_HORIZONTAL_DEG = 180.0 - 1e-3
# up 向量最小长度，避免零向量导致相机基未定义
MIN_CAMERA_UP_NORM = 1e-6
# |sin(θ)| 下限：up 与视线夹角过小则 look-at 基退化
MIN_CAMERA_UP_VIEW_SIN = 1e-6

# 系统默认（与当前渲染相机/控制图语义对齐，单位 mm 或度）
DEFAULT_CEILING_HEIGHT_MM = 2800.0
DEFAULT_EYE_HEIGHT_MM = 1500.0
DEFAULT_TARGET_HEIGHT_RATIO = 0.8
DEFAULT_FOV_HORIZONTAL_DEG = 60.0
DEFAULT_NEAR_MM = 50.0
DEFAULT_FAR_MM = 50_000.0
DEFAULT_OUTPUT_WIDTH = 1280
DEFAULT_OUTPUT_HEIGHT = 1280
DOOR_SILL_MM = 0.0
DOOR_HEAD_MM = 2100.0
WINDOW_SILL_MM = 900.0
WINDOW_HEAD_MM = 2200.0


class ValueSource(StrEnum):
    SOURCE_SNAPSHOT = "source_snapshot"
    LAYOUT_SOLVER = "layout_solver"
    USER_OVERRIDE = "user_override"
    STYLE_TEMPLATE = "style_template"
    SYSTEM_DEFAULT = "system_default"
    DERIVED_GEOMETRY = "derived_geometry"


class AssumedValue(BaseModel):
    """带来源的值包装：推断/默认不得伪装成原始事实。"""

    model_config = ConfigDict(extra="forbid")

    value: Any
    source: ValueSource
    confidence: float = Field(ge=0.0, le=1.0)
    user_confirmed: bool = False
    rule_version: str


class CoordinateSystem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unit: Literal["mm"] = "mm"
    axis_x: Literal["plan_east"] = "plan_east"
    axis_y: Literal["up"] = "up"
    axis_z: Literal["plan_north"] = "plan_north"
    rotation_positive: Literal["ccw_looking_down"] = "ccw_looking_down"
    # 平面局部坐标仍用 (x,y) 字段名以对齐 FurnitureLayout；y_plan → 世界 Z
    plan_y_maps_to: Literal["world_z"] = "world_z"


class PlanPointMm(BaseModel):
    """平面点（毫米）。字段 y 表示平面北向，对应世界 Z。"""

    model_config = ConfigDict(extra="forbid")

    x: float
    y: float


class Vec3Mm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float
    y: float
    z: float


class OpeningVerticalRange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sill_mm: AssumedValue
    head_mm: AssumedValue


class SceneRoom(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    room_type: str
    area_m2: float | None
    polygon: list[PlanPointMm]
    is_target: bool = False
    ceiling: RoomCeiling | None = None


class SceneWall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    curve_type: str
    points: list[PlanPointMm]
    thickness_mm: AssumedValue | None
    bottom_mm: AssumedValue | None = None
    top_mm: AssumedValue | None = None


class SceneOpening(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    kind: str
    points: list[PlanPointMm]
    host_ids: list[str]
    vertical_range: OpeningVerticalRange


class SceneStructuralElement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    kind: str
    polygon: list[PlanPointMm]


class StructureLayer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    coordinate_system: CoordinateSystem
    rooms: list[SceneRoom]
    walls: list[SceneWall]
    openings: list[SceneOpening]
    structural_elements: list[SceneStructuralElement]
    ceiling_height_mm: AssumedValue
    wall_height_mm: AssumedValue


class FurnitureResolutionStatus(StrEnum):
    RESOLVED = "resolved"
    UNRESOLVED = "unresolved"


class FurnitureInstance(DiningIdentityFields):
    sofa_geometry: SofaGeometry | None = None
    model_config = ConfigDict(extra="forbid")

    slot_id: str
    name: str
    role: str
    # 新布局显式提供标准类别；历史 SceneSpec 读取允许为空并保持旧 hash。
    required_category: str | None = None
    room_type_code: str | None = None
    zone_id: str | None = None
    zone_type_code: str | None = None
    spatial_context_hash: str | None = None
    # 004 安装合同：旧 SceneSpec 缺省时按落地/base=0 兼容读取；新安装项在
    # 解析证据充分后冻结这些字段，避免预览与渲染各自猜测高度。
    mounting_mode: str | None = None
    base_elevation_mm: float | None = None
    support_slot_id: str | None = None
    placement_profile: str | None = None
    placement_rule_version: str | None = None
    asset_id: str | None = None
    resolution_status: FurnitureResolutionStatus = FurnitureResolutionStatus.UNRESOLVED
    # 房间局部平面坐标（相对 layout origin），字段名对齐 FurnitureLayout
    x_mm: float
    y_mm: float
    world_x_mm: float
    world_z_mm: float
    width_mm: float
    depth_mm: float
    height_mm: float
    orientation_deg: float
    # 资产模型相对 canonical 正面的默认朝向偏移；与 layout orientation 叠加后用于 LOD/控制图。
    default_orientation_deg: float = 0.0
    source: ValueSource


class DesignLayer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    furniture_instances: list[FurnitureInstance]
    layout_schema_version: int
    layout_catalog_version: int
    layout_ruleset_version: int
    layout_revision: int
    layout_structure_hash: str
    layout_origin_world_x_mm: float
    layout_origin_world_y_mm: float
    # 迁移期风格输入：关键词/prompt 片段，不得伪装为结构化材质资产
    style_keywords: list[str] = Field(default_factory=list)
    style_prompt_config: dict[str, Any] | None = None
    style_source: ValueSource | None = None
    # STYLE-001：可选冻结 StyleKit；缺失时 canonical 省略该键
    style_kit: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_groups(self):
        validate_dining_members(self.furniture_instances)
        return self


class CameraSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eye_mm: Vec3Mm
    target_mm: Vec3Mm
    up: Vec3Mm = Vec3Mm(x=0.0, y=1.0, z=0.0)
    eye_height_mm: AssumedValue
    target_height_mm: AssumedValue
    fov_horizontal_deg: AssumedValue
    near_mm: AssumedValue
    far_mm: AssumedValue
    plan_eye: PlanPointMm
    plan_target: PlanPointMm
    source: ValueSource


class OutputSize(BaseModel):
    model_config = ConfigDict(extra="forbid")

    width: int = Field(gt=0)
    height: int = Field(gt=0)
    source: ValueSource


class PresentationLayer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    camera: CameraSpec
    output_size: OutputSize


class SceneAssumptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ceiling_height_mm: AssumedValue
    wall_height_mm: AssumedValue
    door_sill_mm: AssumedValue
    door_head_mm: AssumedValue
    window_sill_mm: AssumedValue
    window_head_mm: AssumedValue
    eye_height_mm: AssumedValue
    target_height_mm: AssumedValue
    fov_horizontal_deg: AssumedValue
    near_mm: AssumedValue
    far_mm: AssumedValue


class SceneSpecMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = SCHEMA_VERSION
    structure_snapshot_id: str
    structure_hash: str
    layout_revision: int
    style_template_id: str | None = None
    style_template_code: str | None = None
    style_config_version: str | None = None
    # STYLE-001：可选 StyleKit 版本指纹；缺失时 canonical 省略这些键
    style_kit_revision: int | None = None
    style_kit_content_hash: str | None = None
    content_hash: str | None = None
    hash_algorithm: Literal["sha256"] = HASH_ALGORITHM
    canonical_rules_version: str = CANONICAL_RULES_VERSION
    rule_versions: dict[str, str] = Field(default_factory=dict)


class SceneSpecV1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metadata: SceneSpecMetadata
    structure: StructureLayer
    design: DesignLayer
    presentation: PresentationLayer
    assumptions: SceneAssumptions
