from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class StyleCode(StrEnum):
    MODERN_MINIMAL = "modern_minimal"
    WARM_WOOD = "warm_wood"
    LIGHT_LUXURY = "light_luxury"


STYLE_CODE_PATTERN = r"^[a-z][a-z0-9_]{1,63}$"


class StyleTemplate(BaseModel):
    """管理端风格模板契约，包含内部 prompt_config 与 StyleKit 配置。"""

    id: str
    code: str
    name: str
    description: str
    enabled: bool
    prompt_config: dict
    style_kit_config: dict | None = None
    style_kit_revision: int | None = None
    # STYLE-COVER-001-P1 additive：平台封面管理展示用；双读 active 优先/legacy 兜底
    cover_image_url: str | None = None
    cover_content_hash: str | None = None


class PublicStyleTemplate(BaseModel):
    """C 端公开契约，不含内部 prompt 配置。"""

    id: str
    code: str
    name: str
    description: str
    cover_image_url: str | None = None
    # STYLE-COVER-001-P1 additive：封面内容身份，供 C 端做缓存键；无封面为 null
    cover_content_hash: str | None = None


class StyleTemplateOption(BaseModel):
    """管理端下拉/筛选用的轻量风格选项，仅需认证即可读取。"""

    id: str
    code: str
    name: str
    enabled: bool


class CreateStyleTemplateRequest(BaseModel):
    code: str = Field(pattern=STYLE_CODE_PATTERN)
    name: str = Field(min_length=1, max_length=128)
    description: str = ""
    enabled: bool = False
    prompt_config: dict = Field(default_factory=dict)
    base_template_id: str | None = None
    # 提供时覆盖基底 kit（自定义模式），按 StyleKitConfigV1 校验
    style_kit_config: dict | None = None


class UpdateStyleTemplateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    enabled: bool | None = None
    prompt_config: dict | None = None
    # 整体替换 StyleKit 配置；提供时按 StyleKitConfigV1 校验并重算 hash/revision
    style_kit_config: dict | None = None

StyleReferenceAssetStatus = Literal["draft", "active", "inactive"]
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
    license_name: str | None = Field(default=None, max_length=255)


class UpdateStyleReferenceAssetRequest(BaseModel):
    status: StyleReferenceAssetStatus | None = None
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
    source_name: str | None
    source_url: str | None
    license_name: str | None
    preview_url: str | None = None
    created_at: datetime
    updated_at: datetime


# ----------------------------------------------------------------------
# 平台全局封面（STYLE-COVER-001-P1，platform scope）
# ----------------------------------------------------------------------
class SetStyleCoverRequest(BaseModel):
    """PUT /platform/style-templates/{id}/cover。

    expected_cover_content_hash 必填但可为 null，作为 CAS 前置条件：
    当前无封面传 null，有封面传页面读取到的当前 hash；不符返回 409。
    """

    image_base64: str = Field(min_length=1)
    mime_type: Literal["image/png", "image/jpeg", "image/webp"]
    # 必填但可为 null（CAS 前置条件）：无默认值，省略字段返回 422
    expected_cover_content_hash: str | None
    source_name: str | None = Field(default=None, max_length=128)
    source_url: str | None = Field(default=None, max_length=512)
    license_name: str | None = Field(default=None, max_length=128)


class StyleCoverResponse(BaseModel):
    """封面写入结果。不向客户端暴露 object_path / 来源租户等内部信息。"""

    style_template_id: str
    cover_asset_id: str
    content_hash: str
    width: int
    height: int
    byte_size: int
    created: bool
