
from pydantic import BaseModel, Field, model_validator

from app.domains.floorplans.room_surfaces import RoomCeiling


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


    # BINDING-CONTEXT-001-C：不再下发 binding_token；提交 token 只来自 prepare 快照。


# 布局覆盖保存(LI-2):用户拖拽后的摆位 → 钉住重排 + 乐观锁持久化
