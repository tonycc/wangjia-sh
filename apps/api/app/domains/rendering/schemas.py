from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.domains.floorplans.schemas import FloorPlanSnapshot, StructureSnapshot
from app.domains.rendering.viewport_contract import CameraViewportContractV2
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


class RoomCameraOverride(BaseModel):
    """逐房间机位与 R3 视口身份；世界毫米平面坐标。"""

    room_id: str = Field(min_length=1, max_length=128)
    eye_x_mm: float
    eye_y_mm: float
    target_x_mm: float
    target_y_mm: float
    camera_preset_id: str | None = Field(default=None, min_length=1, max_length=256)
    camera_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    viewport_contract_version: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
    )
    preview_asset_id: str | None = Field(default=None, min_length=1, max_length=256)
    preview_content_hash: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )

    @model_validator(mode="after")
    def validate_viewport_identity(self) -> "RoomCameraOverride":
        identity = (
            self.camera_preset_id,
            self.camera_hash,
            self.viewport_contract_version,
        )
        if any(value is not None for value in identity) and not all(
            value is not None for value in identity
        ):
            raise ValueError(
                "camera_preset_id, camera_hash and viewport_contract_version "
                "must be submitted together"
            )
        preview_identity = (self.preview_asset_id, self.preview_content_hash)
        if any(value is not None for value in preview_identity) and not all(
            value is not None for value in preview_identity
        ):
            raise ValueError(
                "preview_asset_id and preview_content_hash must be submitted together"
            )
        return self


class CreateRenderJobRequest(BaseModel):
    plan_id: str
    style_template_id: str
    room_name_overrides: list[RenderRoomNameOverride] = Field(default_factory=list)
    # 逐空间渲染:None=整户所有房间(向后兼容);非空=只渲这些 structure_room_id
    structure_room_ids: list[str] | None = None
    # 所见即所得机位:新客户端同时提交 preset/version/hash；历史客户端可只传 eye/target。
    room_cameras: list[RoomCameraOverride] = Field(default_factory=list)
    # 绑定布局确认页快照:有值时出图必须用该结构快照(含家具覆盖),禁止静默取最新快照
    structure_snapshot_id: str | None = None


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


class RenderShadowQualitySummary(BaseModel):
    status: Literal["not_applicable", "pending", "partial", "completed"]
    mode: Literal["shadow"] = "shadow"
    decision: Literal["PASS", "FAIL", "UNKNOWN"] | None = None
    report_count: int = 0
    report_types: list[str] = Field(default_factory=list)
    issue_codes: list[str] = Field(default_factory=list)
    manual_review_status: Literal["not_configured"] = "not_configured"


class RenderInputProfile(BaseModel):
    model_protocol: str | None = None
    model_name: str | None = None
    input_recipe: str = "legacy_unknown"
    control_bundle_schema_version: str | None = None
    structure_parser_version: str | None = None
    kujiale_structure_types: list[str] = Field(default_factory=list)


class RenderScene(BaseModel):
    id: str
    job_id: str
    room_type: str
    status: RenderSceneStatus
    assets: list[RenderAsset] = Field(default_factory=list)
    failure_reason: str | None = None
    failure_code: str | None = None
    failure_origin: str | None = None
    # 逐空间渲染状态恢复(小程序重进页面把任务映射回空间):房间关联与出图机位
    structure_room_id: str | None = None
    camera_params: dict | None = None
    camera_viewport: CameraViewportContractV2 | None = None
    selected_asset_id: str | None = None
    result_state: Literal[
        "ai_result",
        "preview_only",
        "pending",
        "failed",
    ] = "pending"
    result_source: str | None = None
    shadow_quality: RenderShadowQualitySummary = Field(
        default_factory=lambda: RenderShadowQualitySummary(status="not_applicable")
    )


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
    input_profile: RenderInputProfile = Field(default_factory=RenderInputProfile)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RenderSceneSpecSnapshot(BaseModel):
    id: str
    schema_version: int
    content_hash: str
    revision: int
    spec: dict
    created_at: datetime | None = None


class RenderControlMapArtifact(BaseModel):
    role: str
    delivery: str
    content_hash: str
    generation_attempt_id: str | None = None
    generation_attempt_no: int | None = None
    object_path: str | None = None
    image_url: str | None = None
    source_asset_ids: list[str] = Field(default_factory=list)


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
    control_image_hash: str | None = None
    seed: int | None = None
    provider_request_id: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: int | None = None
    error_code: str | None = None
    usage: dict | None = None
    unit_price_snapshot: dict | None = None
    asset_id: str | None = None
    input_hash: str | None = None
    renderer_config_hash: str | None = None
    output_manifest_hash: str | None = None
    runtime_version: dict | None = None


class RenderQualityReportDetail(BaseModel):
    id: str
    asset_id: str
    source_attempt_id: str | None = None
    report_type: str
    schema_version: str
    policy_version: str
    mode: str
    decision: str
    input_hash: str
    input_hashes: dict
    report_hash: str
    rule_versions: dict
    metrics: dict
    issues: list[dict] = Field(default_factory=list)
    runtime_version: dict | None = None
    created_at: datetime | None = None


class RenderRecoveryDecisionDetail(BaseModel):
    id: str
    source_asset_id: str
    mode: str
    policy_version: str
    policy_hash: str
    decision_hash: str
    action: str
    reason_code: str
    decision: dict
    provenance: dict
    quality_report_ids: list[str] = Field(default_factory=list)
    created_at: datetime | None = None


class RenderSceneExecutionDetail(BaseModel):
    scene_id: str
    selected_asset_id: str | None = None
    retry_count: int = 0
    scene_spec_snapshot: RenderSceneSpecSnapshot | None = None
    control_maps: list[RenderControlMapArtifact] = Field(default_factory=list)
    attempts: list[RenderAttemptDetail] = Field(default_factory=list)
    quality_reports: list[RenderQualityReportDetail] = Field(default_factory=list)
    recovery_decisions: list[RenderRecoveryDecisionDetail] = Field(default_factory=list)


class AdminRenderJobDetail(RenderJob):
    renderer_config_snapshot: dict | None = None
    execution_details: list[RenderSceneExecutionDetail] = Field(default_factory=list)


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
