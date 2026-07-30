from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class StyleCode(StrEnum):
    MODERN_MINIMAL = "modern_minimal"
    WARM_WOOD = "warm_wood"
    LIGHT_LUXURY = "light_luxury"


class StyleTemplate(BaseModel):
    id: str
    code: StyleCode
    name: str
    description: str
    enabled: bool
    prompt_config: dict


class UpdateStyleTemplateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    enabled: bool | None = None
    prompt_config: dict | None = None


StyleReferenceAssetStatus = Literal["draft", "active", "inactive"]
StyleReferenceReviewStatus = Literal["pending", "approved", "rejected"]
StyleReferenceRoomFamily = Literal[
    "all",
    "bedroom",
    "living_room",
    "dining_room",
    "bathroom",
    "kitchen",
    "balcony",
    "wardrobe",
    "other",
]


class CreateStyleReferenceAssetRequest(BaseModel):
    room_family: StyleReferenceRoomFamily
    image_base64: str = Field(min_length=1)
    mime_type: Literal["image/png", "image/jpeg", "image/webp"]
    source_name: str | None = Field(default=None, max_length=255)
    source_url: str | None = Field(default=None, max_length=1024)
    license_status: StyleReferenceReviewStatus = "pending"
    license_name: str | None = Field(default=None, max_length=255)


class UpdateStyleReferenceAssetRequest(BaseModel):
    status: StyleReferenceAssetStatus | None = None
    quality_status: StyleReferenceReviewStatus | None = None
    license_status: StyleReferenceReviewStatus | None = None
    license_name: str | None = Field(default=None, max_length=255)


class StyleReferenceAsset(BaseModel):
    id: str
    tenant_id: str
    style_template_id: str
    room_family: StyleReferenceRoomFamily
    object_path: str
    content_hash: str
    mime_type: str
    width: int
    height: int
    byte_size: int
    revision: int
    status: StyleReferenceAssetStatus
    quality_status: StyleReferenceReviewStatus
    source_name: str | None
    source_url: str | None
    license_status: StyleReferenceReviewStatus
    license_name: str | None
    preview_url: str | None = None
    created_at: datetime
    updated_at: datetime
