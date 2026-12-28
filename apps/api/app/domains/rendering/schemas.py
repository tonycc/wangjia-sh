from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domains.floorplans.schemas import (
    FloorPlanSnapshot,
    StructureSnapshot,
)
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


class MessageErrorResponse(BaseModel):
    """仅含安全提示文字的标准 HTTP 错误响应。"""

    model_config = ConfigDict(extra="forbid")

    detail: str


class StructuredErrorDetail(BaseModel):
    """带稳定错误码的通用响应明细。"""

    model_config = ConfigDict(extra="forbid")

    code: str
    message: str


class StructuredErrorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    detail: StructuredErrorDetail


class RenderAsset(BaseModel):
    id: str
    scene_id: str
    image_url: str
    width: int
    height: int
    provider_request_id: str | None = None
    status: str = "selected"
    variant: str = "ai_primary"
    content_hash: str | None = None
    provenance: dict | None = None


class RenderInputProfile(BaseModel):
    model_protocol: str | None = None
    model_name: str | None = None
    input_recipe: str = "direct_4x3_v1"


class RenderScene(BaseModel):
    id: str
    job_id: str
    room_type: str
    status: RenderSceneStatus
    assets: list[RenderAsset] = Field(default_factory=list)
    failure_reason: str | None = None
    failure_code: str | None = None
    failure_origin: str | None = None
    structure_room_id: str | None = None
    plan_room_id: str | None = None
    selected_asset_id: str | None = None
    result_state: Literal["ai_result", "pending", "failed"] = "pending"


class RenderJob(BaseModel):
    id: str
    user_id: str
    status: RenderJobStatus
    user_plan_id: str | None = None
    parent_job_id: str | None = None
    root_job_id: str | None = None
    version: int = 1
    room_id: str | None = None
    room_type: str | None = None
    room_label: str | None = None
    focal_zone: str | None = None
    user_prompt: str | None = None
    clay_categories: list[str] = Field(default_factory=list)
    base_image_url: str | None = None
    preview_image_url: str | None = None
    result_image_url: str | None = None
    floor_plan_snapshot: FloorPlanSnapshot | None = None
    structure_snapshot: StructureSnapshot | None = None
    style_template: StyleTemplate | None = None
    scenes: list[RenderScene] = Field(default_factory=list)
    completed_scene_count: int = 0
    failed_scene_count: int = 0
    failure_summary: str | None = None
    failure_code: str | None = None
    failure_origin: str | None = None
    input_profile: RenderInputProfile = Field(default_factory=RenderInputProfile)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RenderAttemptDetail(BaseModel):
    id: str
    attempt_type: str
    attempt_no: int
    status: str
    model_protocol: str | None = None
    model_name: str | None = None
    model_params: dict | None = None
    prompt: str | None = None
    negative_prompt: str | None = None
    seed: int | None = None
    provider_request_id: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: int | None = None
    error_code: str | None = None
    usage: dict | None = None
    unit_price_snapshot: dict | None = None
    asset_id: str | None = None


class RenderSceneExecutionDetail(BaseModel):
    scene_id: str
    selected_asset_id: str | None = None
    attempts: list[RenderAttemptDetail] = Field(default_factory=list)


class AdminRenderJobDetail(RenderJob):
    style_reference_image_url: str | None = None
    execution_details: list[RenderSceneExecutionDetail] = Field(default_factory=list)


class RenderJobListItem(BaseModel):
    id: str
    status: RenderJobStatus
    user_plan_id: str | None = None
    parent_job_id: str | None = None
    root_job_id: str | None = None
    version: int = 1
    room_id: str | None = None
    room_label: str | None = None
    focal_zone: str | None = None
    user_prompt: str | None = None
    base_image_url: str | None = None
    preview_image_url: str | None = None
    result_image_url: str | None = None
    floor_plan_snapshot: FloorPlanSnapshot | None = None
    style_template: StyleTemplate | None = None
    completed_scene_count: int = 0
    failed_scene_count: int = 0
    failure_summary: str | None = None
    failure_code: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CreateDirectRenderJobPayload(BaseModel):
    """单请求 multipart/form-data 建单的 JSON 元数据，支持首图生成与 parent_job_id 多轮微调。"""

    model_config = ConfigDict(extra="forbid")

    plan_id: str | None = Field(default=None, max_length=128)
    user_plan_id: str | None = Field(default=None, max_length=36)
    structure_snapshot_id: str | None = Field(default=None, max_length=36)
    floor_plan_snapshot_id: str | None = Field(default=None, max_length=36)
    room_id: str = Field(min_length=1, max_length=128)
    room_type: str = Field(default="living_room", min_length=1, max_length=64)
    room_label: str = Field(min_length=1, max_length=128)
    focal_zone: str | None = Field(default=None, max_length=32)
    style_template_id: str = Field(min_length=1, max_length=64)
    clay_categories: list[str] = Field(default_factory=list, max_length=20)
    user_prompt: str | None = Field(default=None, max_length=500)
    parent_job_id: str | None = Field(default=None, max_length=36)


class RenderSpaceTaskSummaryItem(BaseModel):
    room_id: str
    job_id: str
    status: RenderJobStatus
    result_image_url: str | None = None
    updated_at: datetime | None = None


class RenderSpaceTaskSummary(BaseModel):
    structure_snapshot_id: str
    style_template_id: str
    spaces: list[RenderSpaceTaskSummaryItem] = Field(default_factory=list)
