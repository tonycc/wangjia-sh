from pydantic import BaseModel, Field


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


class ColoredPreviewRoomLabel(BaseModel):
    id: str
    name: str
    area_text: str
    cx: int
    cy: int


class ColoredPreviewCompass(BaseModel):
    cx: int
    cy: int


class ColoredPreviewOverlay(BaseModel):
    rooms: list[ColoredPreviewRoomLabel]
    compass: ColoredPreviewCompass


class ColoredPreviewCanvas(BaseModel):
    width: int
    height: int


class ColoredPreviewResponse(BaseModel):
    image_url: str
    canvas: ColoredPreviewCanvas
    overlay: ColoredPreviewOverlay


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


class ColoredPreviewRoomOverride(BaseModel):
    room_id: str
    name: str


class ColoredPreviewRequest(BaseModel):
    style_template_id: str
    room_name_overrides: list[ColoredPreviewRoomOverride] = Field(default_factory=list)


# 布局读取(LI-1):求解器几何布局的对外投影,供结构图页家具图层 + 拖拽(LI-3)
class FurnitureItemView(BaseModel):
    slot_id: str          # 稳定 ID(LI 覆盖用)
    name: str
    role: str
    x_mm: float           # 家具中心,房间局部坐标
    y_mm: float
    width_mm: int
    depth_mm: int
    height_mm: int
    orientation_deg: float


class RoomLayoutView(BaseModel):
    room_id: str
    room_label: str
    origin_world_x: float  # 局部坐标原点的世界位置
    origin_world_y: float
    # 房间局部多边形 [[x,y]..](供俯视图 + 客户端校验)
    polygon: list[list[float]] = Field(default_factory=list)
    items: list[FurnitureItemView]
    skipped: list[str] = Field(default_factory=list)


class StructureLayoutResponse(BaseModel):
    structure_snapshot_id: str  # 资源身份=结构快照(契约已绑,避免同 plan 多快照歧义)
    structure_hash: str
    schema_version: int
    rooms: list[RoomLayoutView]
    layout_revision: int = 0     # 用户覆盖版本(乐观锁);无覆盖=0
    override_stale: bool = False  # 结构快照变更致旧覆盖失效,已回退求解器布局(不静默套用)


# 布局覆盖保存(LI-2):用户拖拽后的摆位 → 钉住重排 + 乐观锁持久化
class RoomLayoutOverrideInput(BaseModel):
    room_id: str
    items: list[FurnitureItemView]  # 用户显式设定的家具(作 solve 的 fixed_items)


class SaveLayoutOverrideRequest(BaseModel):
    expected_revision: int = 0  # 乐观锁:客户端持有的版本,首次保存传 0
    rooms: list[RoomLayoutOverrideInput] = Field(default_factory=list)
