"""Internal Pydantic schemas for design asset catalog (not exposed via OpenAPI)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class DesignAssetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    name: str
    semantic_category: str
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


class DesignAssetLodCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purpose: str
    format: str = "glb"
    content_version: str
    uri: str
    content_hash: str | None = None
    byte_size: int | None = None
    triangle_count: int | None = None
    vertex_count: int | None = None
    quality_status: str = "pending"


class DesignAssetView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    tenant_id: str
    code: str
    name: str
    semantic_category: str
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

    code: str
    name: str
    semantic_category: str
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


class DesignAssetUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    semantic_category: str | None = None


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


class DesignAssetLodView(BaseModel):
    id: str
    purpose: str
    format: str
    content_version: str
    object_path: str | None = None
    preview_url: str | None = None
    mime_type: str | None = None
    pixel_width: int | None = None
    pixel_height: int | None = None
    content_hash: str | None = None
    byte_size: int | None = None
    quality_status: str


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
    canonical_frame_version: int | None = None
    canonical_bounds_json: dict[str, Any] | None = None
    canonical_forward_axis: str | None = None
    lods: list[DesignAssetLodView]
    missing_purposes: list[str]
    activation_issue: dict[str, str] | None = None
    created_at: datetime
    updated_at: datetime


class DesignAssetOperationsView(BaseModel):
    id: str
    code: str
    name: str
    semantic_category: str
    asset_kind: str
    status: str
    active_content_version: str | None = None
    working_content_version: str | None = None
    projected_version_id: str | None = None
    quality_status: str
    license_status: str
    layout_ready: bool
    resolver_ready: bool
    missing_purposes: list[str]
    activation_issue: dict[str, str] | None = None
    updated_at: datetime


class DesignAssetOperationsDetail(DesignAssetOperationsView):
    version: DesignAssetVersionView | None = None
