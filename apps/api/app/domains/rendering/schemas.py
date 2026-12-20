from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domains.floorplans.schemas import (
    FloorPlanSnapshot,
    StructureSnapshot,
)
from app.domains.plan_documents.schemas import PlanDocument, PlanPoint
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
    # 方案出图任务对应的编辑器房间；旧任务为空
    plan_room_id: str | None = None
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


class PlanRenderCamera(BaseModel):
    """可选的用户机位，文档世界毫米坐标；缺省时服务端自动取景。"""

    model_config = ConfigDict(extra="forbid")

    eye: PlanPoint
    target: PlanPoint
    eye_height_mm: float = Field(ge=1200, le=2300, allow_inf_nan=False)
    target_height_mm: float = Field(ge=300, le=1800, allow_inf_nan=False)
    fov_horizontal_deg: float = Field(ge=50, le=74, allow_inf_nan=False)


class CreatePlanRenderJobRequest(BaseModel):
    """按户型方案文档为单个房间生成效果图；家具布局以文档为准，服务端不重新求解。"""

    model_config = ConfigDict(extra="forbid")

    plan_id: str = Field(min_length=1, max_length=128)
    document: PlanDocument
    room_id: str = Field(min_length=1, max_length=128)
    style_template_id: str = Field(min_length=1, max_length=64)
    camera: PlanRenderCamera | None = None


class PlanRenderCameraPreviewRequest(BaseModel):
    """按方案文档预先计算房间自动机位，供小程序绘制视角缩略图；不建单、不扣额。"""

    model_config = ConfigDict(extra="forbid")

    plan_id: str = Field(min_length=1, max_length=128)
    document: PlanDocument
    # 缺省为文档中的全部房间；附属区域等无法出图的房间在结果中带错误码。
    room_ids: list[str] | None = Field(default=None, max_length=64)
    # 每个房间至多返回的候选机位数（「换个角度」），1 表示只要自动取景结果。
    candidate_count: int = Field(default=1, ge=1, le=4)


class PlanRoomCameraPreview(BaseModel):
    room_id: str
    # 与建单缺省（不传 camera）时服务端自动取景结果一致；无法取景时为空并给出错误码。
    camera: PlanRenderCamera | None = None
    # 按得分排序、站位或朝向差异明显的候选机位，第一个即 camera；无法取景时为空。
    candidates: list[PlanRenderCamera] = Field(default_factory=list)
    error_code: str | None = None


class PlanRenderCameraPreview(BaseModel):
    cameras: list[PlanRoomCameraPreview] = Field(default_factory=list)


class PlanFurnitureModelItem(BaseModel):
    """方案中的一件（或同类同尺寸的一组）家具；key 由小程序给定，原样回传。"""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=128)
    # 编辑器目录类别（如 bed、dining-set）；未登记的类别返回 unavailable。
    category_id: str = Field(min_length=1, max_length=64)
    width_mm: float = Field(gt=0, le=20000, allow_inf_nan=False)
    depth_mm: float = Field(gt=0, le=20000, allow_inf_nan=False)
    height_mm: float = Field(gt=0, le=10000, allow_inf_nan=False)
    # 编辑器房间类型（如 bedroom、living），用于优先声明适用该房型的资产。
    room_type: str | None = Field(default=None, max_length=32)
    # 可选家具 presetId：custom:<code> 优先绑定其关联的 3D 资产，asset:<id> 直接指定 3D 资产。
    preset_id: str | None = Field(default=None, max_length=128)


class PlanFurnitureModelRequest(BaseModel):
    """效果图结果页视角缩略图所需的家具模型；按所选风格挑选，只读、不扣额。"""

    model_config = ConfigDict(extra="forbid")

    # 与 /plan-render-jobs 的 style_template_id 相同：所选风格的资产优先，其次通用资产。
    style_template_id: str = Field(min_length=1, max_length=64)
    items: list[PlanFurnitureModelItem] = Field(min_length=1, max_length=200)


class PlanFurnitureModel(BaseModel):
    key: str
    # resolved：url 等字段齐全；unavailable：没有比例合格的资产，小程序保留参数化模型。
    status: Literal["resolved", "unavailable"]
    asset_id: str | None = None
    # preview_lod2 产物内容哈希，小程序按此缓存与去重；签名 URL 不得持久化。
    content_hash: str | None = None
    url: str | None = None
    byte_size: int | None = None
    # 资产 canonical 正面朝 +Z；小程序按家具宽、深、高分轴缩放填满占地。
    default_orientation_deg: float | None = None


class PlanFurnitureModelResponse(BaseModel):
    models: list[PlanFurnitureModel] = Field(default_factory=list)
    url_expires_in_seconds: int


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
