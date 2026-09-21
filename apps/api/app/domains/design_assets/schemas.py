"""Internal Pydantic schemas for design asset catalog (not exposed via OpenAPI)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class DesignAssetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    name: str
    semantic_category: str
    applicable_room_type_codes: list[str] = Field(default_factory=list)
    asset_kind: str
    content_version: str
    source_uri: str | None = None
    source_registry: str | None = None
    default_orientation_deg: float = 0.0
    width_mm: float | None = None
    depth_mm: float | None = None
    height_mm: float | None = None
    license_status: str = "unverified"
    license_name: str | None = None
    license_source_url: str | None = None
    quality_status: str = "pending"
    anchor_json: dict[str, Any] | None = None
    bounding_box_json: dict[str, Any] | None = None
    thumbnail_url: str | None = None
    canonical_frame_version: int | None = None
    source_to_canonical_matrix_json: list[float] | None = None
    canonical_bounds_json: dict[str, Any] | None = None
    canonical_forward_axis: str | None = None


class DesignAssetView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    tenant_id: str
    code: str
    name: str
    semantic_category: str
    applicable_room_type_codes: list[str] = Field(default_factory=list)
    asset_kind: str
    content_version: str
    status: str
    license_status: str
    quality_status: str
    width_mm: float | None = None
    depth_mm: float | None = None
    height_mm: float | None = None
    default_orientation_deg: float
    source_uri: str | None = None


class DesignAssetCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    semantic_category: str
    applicable_room_type_codes: list[str] = Field(default_factory=list)
    default_orientation_deg: float = 0.0
    license_name: str | None = None
    license_source_url: str | None = None
    source_uri: str | None = None
    source_registry: str | None = None
    canonical_frame_version: int | None = None
    source_to_canonical_matrix_json: list[float] | None = None
    canonical_bounds_json: dict[str, Any] | None = None
    canonical_forward_axis: str | None = None


class DesignAssetUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    semantic_category: str | None = None
    applicable_room_type_codes: list[str] | None = None
    style_template_ids: list[str] | None = None


class DesignAssetVersionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_version: str
    width_mm: float | None = None
    depth_mm: float | None = None
    height_mm: float | None = None
    default_orientation_deg: float = 0.0
    license_name: str | None = None
    license_source_url: str | None = None
    source_uri: str | None = None
    source_registry: str | None = None
    canonical_frame_version: int | None = None
    source_to_canonical_matrix_json: list[float] | None = None
    canonical_bounds_json: dict[str, Any] | None = None
    canonical_forward_axis: str | None = None


class DesignAssetVersionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    width_mm: float | None = None
    depth_mm: float | None = None
    height_mm: float | None = None
    default_orientation_deg: float | None = None
    license_name: str | None = None
    license_source_url: str | None = None
    source_uri: str | None = None
    source_registry: str | None = None
    canonical_frame_version: int | None = None
    source_to_canonical_matrix_json: list[float] | None = None
    canonical_bounds_json: dict[str, Any] | None = None
    canonical_forward_axis: str | None = None


class DesignAssetReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["passed", "failed"]
    note: str | None = None
    policy_version: str | None = None


class DesignAssetLifecycleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str


class DesignAssetDerivationJobView(BaseModel):
    id: str
    status: str
    current_stage: str
    source_content_hash: str
    profile_version: str
    profile_hash: str
    attempt_count: int
    max_attempts: int
    retryable: bool
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class DesignAssetArtifactView(BaseModel):
    id: str
    derivation_job_id: str
    purpose: str
    variant: str
    format: str
    mime_type: str
    object_path: str
    preview_url: str | None = None
    content_hash: str
    byte_size: int
    triangle_count: int | None = None
    vertex_count: int | None = None
    material_count: int | None = None
    draw_call_count: int | None = None
    max_texture_edge_px: int | None = None
    max_image_edge_px: int | None = None
    profile_version: str
    profile_hash: str
    quality_status: str
    created_at: datetime


class DesignAssetValidationReportView(BaseModel):
    id: str
    derivation_job_id: str
    artifact_id: str | None = None
    report_key: str
    scope: str
    status: str
    profile_version: str
    profile_hash: str
    issues: list[Any]
    metrics: dict[str, Any]
    report_hash: str
    created_at: datetime


class DesignAssetSourceView(BaseModel):
    file_name: str
    format: Literal["fbx", "obj", "zip"]
    mime_type: str
    object_path: str
    content_hash: str
    byte_size: int


class DesignAssetVersionView(BaseModel):
    id: str
    content_version: str
    status: str
    license_status: str
    license_name: str | None = None
    license_source_url: str | None = None
    quality_status: str
    width_mm: float | None = None
    depth_mm: float | None = None
    height_mm: float | None = None
    default_orientation_deg: float
    source_uri: str | None = None
    source_registry: str | None = None
    source: DesignAssetSourceView | None = None
    canonical_frame_version: int | None = None
    canonical_bounds_json: dict[str, Any] | None = None
    canonical_forward_axis: str | None = None
    derivation_jobs: list[DesignAssetDerivationJobView]
    artifacts: list[DesignAssetArtifactView]
    validation_reports: list[DesignAssetValidationReportView]
    missing_purposes: list[str]
    activation_issue: dict[str, str] | None = None
    created_at: datetime
    updated_at: datetime


class DesignAssetOperationsView(BaseModel):
    id: str
    code: str
    name: str
    semantic_category: str
    applicable_room_type_codes: list[str] = Field(default_factory=list)
    classification_editable: bool = False
    room_scope_editable: bool = False
    asset_kind: str
    status: str
    active_content_version: str | None = None
    working_content_version: str | None = None
    projected_version_id: str | None = None
    quality_status: str
    license_status: str
    layout_ready: bool
    resolver_ready: bool
    source_ready: bool
    catalog_ready: bool
    mobile_ready: bool
    ai_ready: bool
    derivation_status: str
    missing_purposes: list[str]
    activation_issue: dict[str, str] | None = None
    style_template_ids: list[str] = Field(default_factory=list)
    updated_at: datetime


class DesignAssetOperationsDetail(DesignAssetOperationsView):
    version: DesignAssetVersionView | None = None


class DesignAssetRecommendedContextView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    room_type_code: str
    room_type_label: str
    zone_type_code: str | None = None
    zone_type_label: str | None = None
    priority: int = 0


class DesignAssetRoomTypeView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    label: str


class DesignAssetSemanticCategoryView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    label: str
    layout_category: str | None = None
    aliases: list[str] = Field(default_factory=list)
    enabled: bool = True
    custom: bool = False
    recommended_contexts: list[DesignAssetRecommendedContextView] = Field(default_factory=list)
    recommendation_source: str = "none"
    recommendation_status: str = "unmapped"
    recommendation_version: str | None = None


class DesignAssetSemanticCategoryCatalogView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["design-asset-semantic-categories-v2"]
    layout_categories: list[str] = Field(default_factory=list)
    room_types: list[DesignAssetRoomTypeView] = Field(default_factory=list)
    categories: list[DesignAssetSemanticCategoryView]


class DesignAssetSemanticCategoryCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str | None = Field(default=None, max_length=64)
    label: str = Field(min_length=1, max_length=64)
    layout_category: str | None = None
    aliases: list[str] = Field(default_factory=list)


class DesignAssetSemanticCategoryUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, min_length=1, max_length=64)
    layout_category: str | None = None
    aliases: list[str] | None = None
    enabled: bool | None = None


class DesignAssetSourceProfileView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accepted_extensions: list[Literal["fbx", "obj", "zip"]]
    max_byte_size: int
    zip_model_file_count: int
    zip_fbx_file_count: int = Field(
        deprecated=True,
        description="兼容旧客户端的 FBX ZIP 计数字段；新客户端必须使用 zip_model_file_count。",
    )
    static_mesh_only: bool
    external_upload: bool


class DesignAssetArtifactProfileView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purpose: Literal[
        "canonical",
        "preview_lod1",
        "preview_lod2",
        "ai_control",
        "appearance_ref",
    ]
    label: str
    allowed_formats: list[Literal["glb", "png", "webp"]]
    mime_types: list[str]
    target_byte_size: int
    max_byte_size: int
    target_triangle_count: int | None
    max_triangle_count: int | None
    max_texture_edge_px: int | None
    max_image_edge_px: int | None
    max_material_count: int | None
    max_draw_calls: int | None
    max_variant_count: int
    delivery_scope: Literal["internal", "miniapp"]
    readiness_dimensions: list[Literal["catalog_ready", "mobile_ready", "ai_ready"]]
    storage_visibility: Literal["private"]
    external_upload: bool


class DesignAssetDerivationProfileView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_version: Literal["design-model-derivation-v2"]
    profile_hash: str
    source: DesignAssetSourceProfileView
    artifacts: list[DesignAssetArtifactProfileView]


class DesignAssetSourceUploadIntentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_name: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=1, max_length=128)
    byte_size: int = Field(gt=0)
    idempotency_key: str = Field(min_length=8, max_length=128)


class DesignAssetSourceUploadIntentView(BaseModel):
    id: str
    status: Literal["pending", "completed", "expired"]
    upload_url: str | None
    object_path: str
    required_headers: dict[str, str]
    expires_at: datetime


class DesignAssetSourceUploadCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    upload_intent_id: str
