from enum import StrEnum
from typing import Annotated, Literal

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


class FloorPlanSearchResult(BaseModel):
    plan_id: str
    city: str
    community_name: str
    name: str
    area_square_meters: float
    room_summary: str
    thumbnail_url: str | None = None
    community_id: str | None = None
    province: str | None = None
    source: str = "kujiale"


class FloorPlanSearchResponse(BaseModel):
    total: int
    start: int
    num: int
    items: list[FloorPlanSearchResult] = Field(default_factory=list)


class FloorPlanSnapshot(BaseModel):
    id: str
    source_plan_id: str
    city: str
    community_name: str
    name: str
    area_square_meters: float
    room_summary: str
    raw_snapshot_url: str | None = None


class StructureSnapshot(BaseModel):
    id: str
    floor_plan_snapshot_id: str
    rooms: list[dict] = Field(default_factory=list)
    walls: list[dict] = Field(default_factory=list)
    openings: list[dict] = Field(default_factory=list)
    element_mesh_summary: list[dict] = Field(default_factory=list)
    raw_snapshot_url: str | None = None
    source_structure_snapshot_id: str | None = None
    created_by_user_id: str | None = None
    edit_revision: int = 0
    edit_request_id: str | None = None
    edit_operations: list[dict] | None = None
    room_ceilings: list[RoomCeiling] | None = None

    @model_validator(mode="after")
    def resolve_room_surfaces(self):
        # 所有结构响应入口统一计算，编辑快照也不会继承旧房间顶面事实。
        from app.domains.rendering.control_maps import SpatialModelBuilder

        model = SpatialModelBuilder().build({
            "roomInfoList": self.rooms, "wallProfile": self.walls,
            # 顶面只依赖房间、墙和楼板洞，不重复解析无关的门窗数据。
            "holeInfoList": [], "elementMeshInfoList": self.element_mesh_summary,
        })
        self.room_ceilings = [room.ceiling for room in model.rooms if room.ceiling is not None]
        return self


class MoveWallOperation(BaseModel):
    operation_id: str = Field(min_length=1, max_length=128)
    type: Literal["MOVE_WALL"]
    wall_id: str = Field(min_length=1, max_length=128)
    delta_x_mm: float
    delta_y_mm: float


class DeleteWallOperation(BaseModel):
    operation_id: str = Field(min_length=1, max_length=128)
    type: Literal["DELETE_WALL"]
    wall_id: str = Field(min_length=1, max_length=128)
    remove_hosted_openings: bool = False


WallEditOperation = Annotated[
    MoveWallOperation | DeleteWallOperation,
    Field(discriminator="type"),
]


class WallEditOperationType(StrEnum):
    MOVE_WALL = "MOVE_WALL"
    DELETE_WALL = "DELETE_WALL"


class WallEditBlockedReason(StrEnum):
    EXTERIOR_WALL = "EXTERIOR_WALL"
    CURVED_OR_UNSUPPORTED_WALL = "CURVED_OR_UNSUPPORTED_WALL"
    LOAD_BEARING_WALL = "LOAD_BEARING_WALL"
    UNKNOWN_LOAD_BEARING = "UNKNOWN_LOAD_BEARING"
    INVALID_ADJACENCY = "INVALID_ADJACENCY"
    STRUCTURAL_ELEMENT_CONFLICT = "STRUCTURAL_ELEMENT_CONFLICT"
    WALL_GEOMETRY_INVALID = "WALL_GEOMETRY_INVALID"
    WALL_TOO_SHORT = "WALL_TOO_SHORT"
    INVALID_ENDPOINT_SUPPORT = "INVALID_ENDPOINT_SUPPORT"


class WallEditErrorCode(StrEnum):
    EXTERIOR_WALL = "EXTERIOR_WALL"
    CURVED_OR_UNSUPPORTED_WALL = "CURVED_OR_UNSUPPORTED_WALL"
    LOAD_BEARING_WALL = "LOAD_BEARING_WALL"
    UNKNOWN_LOAD_BEARING = "UNKNOWN_LOAD_BEARING"
    INVALID_ADJACENCY = "INVALID_ADJACENCY"
    STRUCTURAL_ELEMENT_CONFLICT = "STRUCTURAL_ELEMENT_CONFLICT"
    WALL_GEOMETRY_INVALID = "WALL_GEOMETRY_INVALID"
    WALL_TOO_SHORT = "WALL_TOO_SHORT"
    INVALID_ENDPOINT_SUPPORT = "INVALID_ENDPOINT_SUPPORT"
    IDEMPOTENCY_PAYLOAD_CONFLICT = "IDEMPOTENCY_PAYLOAD_CONFLICT"
    IDEMPOTENCY_KEY_INVALID = "IDEMPOTENCY_KEY_INVALID"
    COORDINATE_OUT_OF_RANGE = "COORDINATE_OUT_OF_RANGE"
    HOSTED_OPENING_CONFIRMATION_REQUIRED = "HOSTED_OPENING_CONFIRMATION_REQUIRED"
    MOVE_VECTOR_INVALID = "MOVE_VECTOR_INVALID"
    MOVE_VECTOR_NOT_NORMAL = "MOVE_VECTOR_NOT_NORMAL"
    OPENING_GEOMETRY_INVALID = "OPENING_GEOMETRY_INVALID"
    OPENING_HOST_MISSING = "OPENING_HOST_MISSING"
    OPENING_OUTSIDE_HOST_WALL = "OPENING_OUTSIDE_HOST_WALL"
    OPERATION_ID_INVALID = "OPERATION_ID_INVALID"
    OPERATION_TYPE_UNSUPPORTED = "OPERATION_TYPE_UNSUPPORTED"
    ROOM_AREA_TOO_SMALL = "ROOM_AREA_TOO_SMALL"
    ROOM_BOUNDARY_NOT_CLOSED = "ROOM_BOUNDARY_NOT_CLOSED"
    ROOM_CURVE_UNSUPPORTED = "ROOM_CURVE_UNSUPPORTED"
    ROOM_MERGE_TOPOLOGY_INVALID = "ROOM_MERGE_TOPOLOGY_INVALID"
    ROOM_OVERLAP = "ROOM_OVERLAP"
    ROOM_SELF_INTERSECTION = "ROOM_SELF_INTERSECTION"
    TOO_MANY_OPERATIONS = "TOO_MANY_OPERATIONS"
    WALL_NOT_EDITABLE = "WALL_NOT_EDITABLE"
    WALL_NOT_FOUND = "WALL_NOT_FOUND"
    WALL_OVERLAP = "WALL_OVERLAP"


class ApplyWallEditsRequest(BaseModel):
    operations: list[WallEditOperation] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def validate_unique_operation_ids(self) -> "ApplyWallEditsRequest":
        operation_ids = [operation.operation_id for operation in self.operations]
        if len(operation_ids) != len(set(operation_ids)):
            raise ValueError("operations must not contain duplicate operation_id values")
        return self


class WallEditCapability(BaseModel):
    wall_id: str
    editable: bool
    allowed_operations: list[WallEditOperationType]
    blocked_reason: WallEditBlockedReason | None = None
    adjacent_room_ids: list[str] = Field(default_factory=list)


class WallEditCapabilitiesResponse(BaseModel):
    structure_snapshot_id: str
    walls: list[WallEditCapability] = Field(default_factory=list)


class ApplyWallEditsResponse(BaseModel):
    source_structure_snapshot_id: str
    structure_snapshot: StructureSnapshot
    edit_revision: int
    changed_room_ids: list[str] = Field(default_factory=list)
    removed_room_ids: list[str] = Field(default_factory=list)
    removed_opening_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class WallEditErrorDetail(BaseModel):
    code: WallEditErrorCode


class WallEditErrorResponse(BaseModel):
    detail: WallEditErrorDetail


class CreateSnapshotRequest(BaseModel):
    city: str = ""
    community_name: str = ""
    name: str = ""
    area_square_meters: float = 0
    room_summary: str = ""
    thumbnail_url: str | None = None
    community_id: str | None = None
    province: str | None = None


class CreateSnapshotResponse(BaseModel):
    floor_plan_snapshot: FloorPlanSnapshot
    structure_snapshot: StructureSnapshot


class FloorPlanCity(BaseModel):
    id: int
    name: str


class FloorPlanProvince(BaseModel):
    id: int
    name: str
    cities: list[FloorPlanCity] = Field(default_factory=list)


class FloorPlanAreaCatalog(BaseModel):
    provinces: list[FloorPlanProvince] = Field(default_factory=list)


class FloorPlanCommunitySearchResult(BaseModel):
    community_id: str
    name: str
    province_id: int | None = None
    province_name: str | None = None
    city_id: int
    city_name: str
    region_id: int | None = None
    region_name: str | None = None


# 布局读取(LI-1):求解器几何布局的对外投影,供结构图页家具图层 + 拖拽(LI-3)
class FurnitureItemView(DiningIdentityFields):
    sofa_geometry: SofaGeometry | None = None
    slot_id: str          # 稳定 ID(LI 覆盖用)
    name: str
    role: str
    x_mm: float           # 家具中心,房间局部坐标
    y_mm: float
    width_mm: int
    depth_mm: int
    height_mm: int
    orientation_deg: float
    required_category: str | None = None
    room_type_code: str | None = None
    zone_id: str | None = None
    zone_type_code: str | None = None
    spatial_context_hash: str | None = None
    mounting_mode: str | None = None
    base_elevation_mm: float | None = None
    support_slot_id: str | None = None
    placement_profile: str | None = None
    placement_rule_version: str | None = None


class LayoutSkippedItemView(BaseModel):
    slot_id: str
    name: str
    reason: str


class RoomLayoutView(BaseModel):
    room_id: str
    room_label: str
    origin_world_x: float  # 局部坐标原点的世界位置
    origin_world_y: float
    # 房间局部多边形 [[x,y]..](供俯视图 + 客户端校验)
    polygon: list[list[float]] = Field(default_factory=list)
    items: list[FurnitureItemView]
    skipped: list[str] = Field(default_factory=list)
    skipped_details: list[LayoutSkippedItemView] = Field(default_factory=list)
    actual_coverage: float
    target_coverage: float
    quality_warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_groups(self):
        validate_dining_members(self.items)
        return self


class RoomLayoutFailureView(BaseModel):
    """显式部分成功模式下，单个空间已证明无解时的非阻断诊断。"""

    room_id: str
    room_label: str
    code: str
    message: str
    retryable: bool = False


class StructureLayoutVersion(BaseModel):
    """不求解布局的版本探测；摘要覆盖结构、覆盖、资产和规则依赖。"""

    structure_snapshot_id: str
    structure_hash: str
    edit_revision: int
    layout_revision: int
    override_stale: bool
    dependency_hash: str


class StructureLayoutResponse(BaseModel):
    structure_snapshot_id: str  # 资源身份=结构快照(契约已绑,避免同 plan 多快照歧义)
    structure_hash: str
    schema_version: int
    solver_type: str
    catalog_version: int
    ruleset_version: int
    rooms: list[RoomLayoutView]
    dependency_hash: str | None = None
    # 仅 GET 显式 allow_partial=true 时可能非空；默认及 PUT 仍要求整户成功。
    failed_rooms: list[RoomLayoutFailureView] = Field(default_factory=list)
    layout_revision: int = 0     # 用户覆盖版本(乐观锁);无覆盖=0
    # 结构或求解规则变更致旧覆盖失效，已重新求解（不静默套用旧尺寸/坐标）。
    override_stale: bool = False
    # 按 slot 索引的资产绑定(2D 平面图/缩略图用);非最终 3D 编译真源,可能与 manifest 偏差
    asset_bindings: list["LayoutAssetBinding"] = Field(default_factory=list)


class LayoutValidationViolationView(BaseModel):
    slot_id: str
    kind: str
    message: str


class LayoutValidationErrorDetail(BaseModel):
    message: str
    violations: list[LayoutValidationViolationView]


class LayoutValidationErrorResponse(BaseModel):
    detail: LayoutValidationErrorDetail


class LayoutAssetLod(BaseModel):
    """layout 下发的单个资产产物(签名 URL,出参边界翻译)。"""

    model_config = ConfigDict(extra="forbid")

    purpose: str
    uri: str
    content_hash: str
    content_version: str
    format: str
    byte_size: int


class LayoutAssetBinding(BaseModel):
    """layout 时点按 slot 的资产绑定(无 style_kit 口径,仅供 2D 展示)。"""

    model_config = ConfigDict(extra="forbid")

    slot_id: str
    status: str  # resolved | unresolved
    reason_code: str | None = None
    design_asset_id: str | None = None
    content_version: str | None = None  # 仅展示，不参与身份判断
    plan_2d: LayoutAssetLod | None = None
    preview_lod2: LayoutAssetLod | None = None
    derivation_job_id: str | None = None
    # BINDING-CONTEXT-001-C：不再下发 binding_token；提交 token 只来自 prepare 快照。


# 布局覆盖保存(LI-2):用户拖拽后的摆位 → 钉住重排 + 乐观锁持久化
class RoomLayoutOverrideInput(BaseModel):
    room_id: str
    # 本次显式修改项；服务端与该房当前完整布局合并后统一作为 fixed_items。
    items: list[FurnitureItemView]


class SaveLayoutOverrideRequest(BaseModel):
    expected_revision: int = 0  # 乐观锁:客户端持有的版本,首次保存传 0
    expected_ruleset_version: int | None = None
    expected_structure_hash: str | None = None
    rooms: list[RoomLayoutOverrideInput] = Field(default_factory=list)
