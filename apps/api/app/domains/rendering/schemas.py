from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.floorplans.schemas import (
    DiningIdentityFields,
    FloorPlanSnapshot,
    StructureSnapshot,
)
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


class LayoutSolverErrorDetail(StructuredErrorDetail):
    """CP-SAT/Shapely 布局失败的统一公开契约。"""

    room_id: str | None
    retryable: bool


class LayoutSolverErrorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    detail: LayoutSolverErrorDetail


class RenderRoomNameOverride(BaseModel):
    room_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=64)


class RoomCameraOverride(BaseModel):
    """用户逐房选择的完整相机；平面坐标为世界毫米。"""

    room_id: str = Field(min_length=1, max_length=128)
    eye_x_mm: float
    eye_y_mm: float
    target_x_mm: float
    target_y_mm: float
    eye_height_mm: float = Field(ge=1200, le=2300)
    target_height_mm: float = Field(ge=300, le=1800)
    fov_horizontal_deg: float = Field(ge=50, le=74)
    @model_validator(mode="after")
    def validate_heights(self) -> "RoomCameraOverride":
        if self.target_height_mm > self.eye_height_mm:
            raise ValueError("target_height_mm must not exceed eye_height_mm")
        return self


class PrepareRenderRequest(BaseModel):
    """渲染绑定 prepare（BINDING-CONTEXT-001-B，规格 §5）。

    结构快照由路径参数提供（权威）；body 只携带风格与房间范围。
    """

    style_template_id: str
    # 逐空间渲染:None=整户所有房间；非空=只 prepare 这些 structure_room_id。
    structure_room_ids: list[str] | None = None

    @model_validator(mode="after")
    def validate_unique_room_ids(self) -> "PrepareRenderRequest":
        # P2-6：去空白 + 重复校验，与 CreateRenderJobRequest 一致
        selected = [
            room_id.strip()
            for room_id in (self.structure_room_ids or [])
            if room_id.strip()
        ]
        if len(selected) != len(set(selected)):
            raise ValueError("structure_room_ids must not contain duplicates")
        return self


class PrepareSlotBinding(DiningIdentityFields):
    """prepare 返回的公开 slot 绑定（只含展示字段与签名预览 URL；不含内部 hash）。"""

    slot_id: str
    room_id: str
    status: str
    reason_code: str | None = None
    design_asset_id: str | None = None
    design_asset_code: str | None = None
    # 资产模型默认朝向偏移；客户端加载 preview_lod 时与 layout orientation 叠加。
    default_orientation_deg: float = 0.0
    # 客户端安全的签名预览 LOD（mesh 视图）；无产物/未解析为 None。不含内部 hash/path。
    preview_lod_url: str | None = None


class PrepareRenderResponse(BaseModel):
    binding_preparation_token: str
    expires_at: str
    # prepare 实际解析出的渲染上下文（供小程序绑定/展示，避免再回查）。
    structure_snapshot_id: str
    layout_revision: int
    style_template_id: str
    slot_bindings: list[PrepareSlotBinding] = Field(default_factory=list)


class CreateRenderJobRequest(BaseModel):
    plan_id: str
    style_template_id: str
    room_name_overrides: list[RenderRoomNameOverride] = Field(default_factory=list)
    # 逐空间渲染:None=整户所有房间；非空=只渲这些 structure_room_id。
    structure_room_ids: list[str] | None = None
    # 所见即所得机位：每个待渲房间必须提交完整用户相机。
    room_cameras: list[RoomCameraOverride] = Field(default_factory=list)
    # 绑定布局确认页快照:有值时出图必须用该结构快照(含家具覆盖),禁止静默取最新快照
    structure_snapshot_id: str | None = None
    # BINDING-CONTEXT-001-C：prepare 下发的单个 binding-set token（必填，R2 干净切换）。
    # 服务端装载持久化 prepare 快照冻结，不存在 None 重解析或逐 slot asset_bindings 提交。
    binding_preparation_token: str

    @model_validator(mode="after")
    def validate_unique_room_inputs(self) -> "CreateRenderJobRequest":
        selected = [
            room_id.strip()
            for room_id in (self.structure_room_ids or [])
            if room_id.strip()
        ]
        if len(selected) != len(set(selected)):
            raise ValueError("structure_room_ids must not contain duplicates")
        camera_room_ids = [camera.room_id.strip() for camera in self.room_cameras]
        if len(camera_room_ids) != len(set(camera_room_ids)):
            raise ValueError("room_cameras must not contain duplicate room_id values")
        return self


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
    map_id: str | None = None
    order: int | None = None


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


class RenderSpaceTaskJob(BaseModel):
    """效果页恢复所需的任务与最新空间，不重复传输整户结构和执行配置。"""

    id: str
    status: RenderJobStatus
    scenes: list[RenderScene] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RenderSpaceTaskSummary(BaseModel):
    structure_snapshot_id: str
    style_template_id: str
    jobs: list[RenderSpaceTaskJob] = Field(default_factory=list)
    # 单独返回作用域内全部进行中任务，不能被同房间更新的终态记录掩盖。
    active_job_ids: list[str] = Field(default_factory=list)


class RetryRenderSceneResponse(BaseModel):
    scene_id: str
    status: RenderSceneStatus
    retry_count: int
