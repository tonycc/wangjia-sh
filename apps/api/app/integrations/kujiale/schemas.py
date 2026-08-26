from pydantic import BaseModel, Field


class KujialeFloorPlan(BaseModel):
    plan_id: str
    city: str
    community_name: str
    name: str
    area_square_meters: float
    room_summary: str
    thumbnail_url: str | None = None
    community_id: str | None = None
    province: str | None = None


class KujialeFloorPlanDetail(KujialeFloorPlan):
    raw_snapshot_url: str | None = None


class KujialeFloorPlanSearchPage(BaseModel):
    items: list[KujialeFloorPlan] = Field(default_factory=list)
    total: int = 0


class KujialeStructureMesh(BaseModel):
    plan_id: str
    roomInfoList: list[dict] = Field(default_factory=list)
    wallProfile: list[dict] = Field(default_factory=list)
    holeInfoList: list[dict] = Field(default_factory=list)
    elementMeshInfoList: list[dict] = Field(default_factory=list)
    raw_snapshot_url: str | None = None
