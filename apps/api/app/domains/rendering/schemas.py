from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.domains.floorplans.schemas import FloorPlanSnapshot, StructureSnapshot
from app.domains.styles.schemas import StyleTemplate


class RenderJobStatus(StrEnum):
    CREATED = "CREATED"
    PLAN_RESOLVED = "PLAN_RESOLVED"
    STRUCTURE_READY = "STRUCTURE_READY"
    QUEUED = "QUEUED"
    RENDERING = "RENDERING"
    PARTIAL_READY = "PARTIAL_READY"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    EXPIRED = "EXPIRED"


class RenderSceneStatus(StrEnum):
    PENDING = "PENDING"
    RENDERING = "RENDERING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class RenderRoomNameOverride(BaseModel):
    room_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=64)


class CreateRenderJobRequest(BaseModel):
    plan_id: str
    style_template_id: str
    room_name_overrides: list[RenderRoomNameOverride] = Field(default_factory=list)
    # 逐空间渲染:None=整户所有房间(向后兼容);非空=只渲这些 structure_room_id
    structure_room_ids: list[str] | None = None


class RenderAsset(BaseModel):
    id: str
    scene_id: str
    image_url: str
    width: int
    height: int
    provider_request_id: str | None = None
    status: str = "selected"


class RenderScene(BaseModel):
    id: str
    job_id: str
    room_type: str
    status: RenderSceneStatus
    assets: list[RenderAsset] = Field(default_factory=list)
    failure_reason: str | None = None
    failure_code: str | None = None
    failure_origin: str | None = None


class RenderJob(BaseModel):
    id: str
    user_id: str
    status: RenderJobStatus
    floor_plan_snapshot: FloorPlanSnapshot | None = None
    structure_snapshot: StructureSnapshot | None = None
    style_template: StyleTemplate | None = None
    scenes: list[RenderScene] = Field(default_factory=list)
    completed_scene_count: int = 0
    failed_scene_count: int = 0
    failure_summary: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RenderJobListItem(BaseModel):
    id: str
    status: RenderJobStatus
    floor_plan_snapshot: FloorPlanSnapshot | None = None
    style_template: StyleTemplate | None = None
    completed_scene_count: int = 0
    failed_scene_count: int = 0
    failure_summary: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RetryRenderSceneResponse(BaseModel):
    scene_id: str
    status: RenderSceneStatus
    retry_count: int
