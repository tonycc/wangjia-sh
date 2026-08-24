from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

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


class ResolvedSlotBinding(BaseModel):
    """预览/布局页所见的已解析家具 slot 绑定（M4-6 不透明 token 契约）。

    客户端只负责原样回传 layout/manifest 下发的 ``binding_token``；服务端提交时
    重新解析 + 重算 token 校验 fail-closed（覆盖 version/derivation job/profile/
    完整 artifact hash）。``design_asset_version_id`` 不再作为一致性凭证（同版本
    重派生时它不变），故从契约移除。
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["resolved"]
    slot_id: str = Field(min_length=1, max_length=128)
    asset_id: str = Field(min_length=1, max_length=64)
    binding_token: str = Field(min_length=1, max_length=128)


class UnresolvedSlotBinding(BaseModel):
    """预览/布局页所见的未解析家具 slot 绑定（无可用资产）。

    冻结时不重新解析（避免静默替换用户没看到的模型），渲染走 footprint。
    ``binding_token`` 覆盖 slot/structure/layout 上下文 + unresolved reason +
    resolver 规则版本，预览后解析结果变化会令 token 失效（要求刷新预览）。
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["unresolved"]
    slot_id: str = Field(min_length=1, max_length=128)
    asset_id: None = None
    reason_code: str = Field(min_length=1, max_length=64)
    binding_token: str = Field(min_length=1, max_length=128)


# 判别联合：每条 slot 绑定必须显式 resolved/unresolved（P1-7，消除空列表歧义）。
SlotAssetBinding = Annotated[
    ResolvedSlotBinding | UnresolvedSlotBinding,
    Field(discriminator="status"),
]


class PrepareRenderRequest(BaseModel):
    """渲染绑定 prepare（BINDING-CONTEXT-001-B，规格 §5）。

    结构快照由路径参数提供（权威）；body 只携带风格与房间范围。
    """

    style_template_id: str
    # 逐空间渲染:None=整户所有房间；非空=只 prepare 这些 structure_room_id。
    structure_room_ids: list[str] | None = None


class PrepareSlotBinding(BaseModel):
    """prepare 返回的公开 slot 绑定（只含展示字段与签名预览 URL；不含内部 hash）。"""

    slot_id: str
    room_id: str
    status: str
    reason_code: str | None = None
    design_asset_id: str | None = None
    design_asset_code: str | None = None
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
    # 所见即所得绑定（M4-6 不透明 token 契约）：客户端在预览/布局页所见的逐 slot
    # 绑定（判别联合 resolved/unresolved），原样回传 layout/manifest 下发的
    # binding_token。None=未提交绑定契约（兼容路径，服务端 re-resolve，非所见即所得）；
    # 非 None=必须逐 slot 完整覆盖，服务端重算校验 fail-closed（缺失/多余/token 不符/
    # 资产下线 → 422）。空列表仅当渲染范围内无家具 slot 时合法。
    asset_bindings: list[SlotAssetBinding] | None = None
    # BINDING-CONTEXT-001-B：prepare 下发的单个 binding-set token。提供时服务端
    # 装载持久化 prepare 快照冻结（不重解析），与 asset_bindings 互斥。
    binding_preparation_token: str | None = None
    # P2-5：移除 asset_bindings_hash（无法对应可靠服务端真值，客户端传值不可靠）；
    # 整包 hash 由编译器 PreviewManifest 承载并校验（PreviewAssetBindingsHashMismatchError）。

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
        binding_slot_ids = [b.slot_id.strip() for b in (self.asset_bindings or [])]
        if len(binding_slot_ids) != len(set(binding_slot_ids)):
            raise ValueError("asset_bindings must not contain duplicate slot_id values")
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


class RetryRenderSceneResponse(BaseModel):
    scene_id: str
    status: RenderSceneStatus
    retry_count: int
