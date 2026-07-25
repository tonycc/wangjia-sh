"""Internal Pydantic schemas for design asset catalog (not exposed via OpenAPI)."""

from __future__ import annotations

from typing import Any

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
