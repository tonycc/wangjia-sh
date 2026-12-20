"""2D 家具库请求与响应契约。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domains.plan_furniture.constants import (
    MAX_HEIGHT_MM,
    MAX_PLAN_DIMENSION_MM,
    MIN_HEIGHT_MM,
    MIN_PLAN_DEPTH_MM,
    MIN_PLAN_DIMENSION_MM,
)

PlanFurnitureStatus = Literal["draft", "active", "retired"]
PlanFurnitureResizeMode = Literal["proportional", "free"]
PlanFurnitureSourceKind = Literal["builtin", "custom"]


class PlanFurnitureImageUploadResponse(BaseModel):
    image_object_path: str
    image_content_hash: str
    image_byte_size: int
    image_width_px: int
    image_height_px: int
    aspect_ratio: float
    trimmed: bool
    has_transparency: bool
    image_url: str
    suggested_name: str
    detected_width_mm: int | None = None
    detected_depth_mm: int | None = None
    detected_height_mm: int | None = None


class PlanFurnitureCategoryOption(BaseModel):
    code: str
    label: str
    space_group: str
    default_width_mm: int
    default_depth_mm: int
    default_height_mm: int
    design_asset_category: str | None = None
    supports_3d_binding: bool


class PlanFurnitureLinkedAssetView(BaseModel):
    id: str
    code: str
    name: str
    semantic_category: str
    status: str
    width_mm: float | None = None
    depth_mm: float | None = None
    height_mm: float | None = None


class PlanFurnitureItemView(BaseModel):
    id: str
    code: str
    preset_id: str
    name: str
    semantic_category: str
    semantic_label: str
    space_group: str
    source_kind: PlanFurnitureSourceKind
    has_custom_image: bool
    width_mm: int
    depth_mm: int
    height_mm: int
    resize_mode: PlanFurnitureResizeMode
    design_asset_id: str | None = None
    linked_asset: PlanFurnitureLinkedAssetView | None = None
    image_object_path: str | None = None
    image_content_hash: str | None = None
    image_byte_size: int | None = None
    image_width_px: int | None = None
    image_height_px: int | None = None
    image_url: str | None = None
    status: PlanFurnitureStatus
    created_at: datetime | None = None
    updated_at: datetime | None = None


class PlanFurnitureCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    semantic_category: str = Field(min_length=1, max_length=64)
    width_mm: int = Field(ge=MIN_PLAN_DIMENSION_MM, le=MAX_PLAN_DIMENSION_MM)
    depth_mm: int = Field(ge=MIN_PLAN_DEPTH_MM, le=MAX_PLAN_DIMENSION_MM)
    height_mm: int = Field(ge=MIN_HEIGHT_MM, le=MAX_HEIGHT_MM)
    resize_mode: PlanFurnitureResizeMode = "proportional"
    design_asset_id: str | None = Field(default=None, max_length=36)
    image_object_path: str = Field(min_length=1, max_length=512)
    image_content_hash: str = Field(min_length=64, max_length=64)
    image_byte_size: int = Field(gt=0)
    image_width_px: int = Field(gt=0, le=4096)
    image_height_px: int = Field(gt=0, le=4096)
    publish: bool = False


class PlanFurnitureUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=64)
    semantic_category: str | None = Field(default=None, min_length=1, max_length=64)
    width_mm: int | None = Field(default=None, ge=MIN_PLAN_DIMENSION_MM, le=MAX_PLAN_DIMENSION_MM)
    depth_mm: int | None = Field(default=None, ge=MIN_PLAN_DEPTH_MM, le=MAX_PLAN_DIMENSION_MM)
    height_mm: int | None = Field(default=None, ge=MIN_HEIGHT_MM, le=MAX_HEIGHT_MM)
    resize_mode: PlanFurnitureResizeMode | None = None
    design_asset_id: str | None = Field(default=None, max_length=36)
    image_object_path: str | None = Field(default=None, min_length=1, max_length=512)
    image_content_hash: str | None = Field(default=None, min_length=64, max_length=64)
    image_byte_size: int | None = Field(default=None, gt=0)
    image_width_px: int | None = Field(default=None, gt=0, le=4096)
    image_height_px: int | None = Field(default=None, gt=0, le=4096)


class PlanFurnitureCatalogItem(BaseModel):
    id: str
    code: str
    preset_id: str
    name: str
    semantic_category: str
    space_group: str
    source_kind: PlanFurnitureSourceKind
    width_mm: int
    depth_mm: int
    height_mm: int
    resize_mode: PlanFurnitureResizeMode
    design_asset_id: str | None = None
    linked_asset_code: str | None = None
    linked_asset_name: str | None = None
    model_glb_url: str | None = None
    image_url: str | None = None
    image_content_hash: str | None = None
    image_width_px: int | None = None
    image_height_px: int | None = None


class PlanFurniture3DAssetCatalogItem(BaseModel):
    id: str
    code: str
    name: str
    semantic_category: str
    layout_category: str | None = None
    # 换成该资产后家具所属的编辑器类别；为空表示没有对应类别，不能用于更换。
    replace_category: str | None = None
    space_group: str
    width_mm: int
    depth_mm: int
    height_mm: int
    model_glb_url: str
    thumbnail_url: str | None = None


class PlanFurnitureCatalogResponse(BaseModel):
    items: list[PlanFurnitureCatalogItem] = Field(default_factory=list)
    assets_3d: list[PlanFurniture3DAssetCatalogItem] = Field(default_factory=list)
    url_expires_in_seconds: int
