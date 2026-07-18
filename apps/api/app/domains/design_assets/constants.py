"""Design asset catalog constants (ASSET-001)."""

from __future__ import annotations

import re

ASSET_STATUS_DRAFT = "draft"
ASSET_STATUS_ACTIVE = "active"
ASSET_STATUS_RETIRED = "retired"
ASSET_STATUS_BLOCKED = "blocked"
ASSET_STATUSES = frozenset(
    {
        ASSET_STATUS_DRAFT,
        ASSET_STATUS_ACTIVE,
        ASSET_STATUS_RETIRED,
        ASSET_STATUS_BLOCKED,
    }
)

LICENSE_STATUS_UNVERIFIED = "unverified"
LICENSE_STATUS_VERIFIED = "verified"
LICENSE_STATUS_RESTRICTED = "restricted"
LICENSE_STATUSES = frozenset(
    {
        LICENSE_STATUS_UNVERIFIED,
        LICENSE_STATUS_VERIFIED,
        LICENSE_STATUS_RESTRICTED,
    }
)

QUALITY_STATUS_PENDING = "pending"
QUALITY_STATUS_PASSED = "passed"
QUALITY_STATUS_FAILED = "failed"
QUALITY_STATUSES = frozenset(
    {
        QUALITY_STATUS_PENDING,
        QUALITY_STATUS_PASSED,
        QUALITY_STATUS_FAILED,
    }
)

LOD_PURPOSE_PREVIEW = "preview"
LOD_PURPOSE_RENDER = "render"
LOD_PURPOSES = frozenset({LOD_PURPOSE_PREVIEW, LOD_PURPOSE_RENDER})

LOD_FORMAT_GLB = "glb"
LOD_FORMATS = frozenset({LOD_FORMAT_GLB})

BINDING_STATUS_ACTIVE = "active"
BINDING_STATUS_INACTIVE = "inactive"
BINDING_STATUSES = frozenset({BINDING_STATUS_ACTIVE, BINDING_STATUS_INACTIVE})

ASSET_KIND_FURNITURE = "furniture"

# 当前小程序 COS 家具模型基址（与 miniprogram/config/env.ts 对齐）
FURNITURE_MODEL_BASE_URL = (
    "https://wj-control-pic-1255807932.cos.ap-guangzhou.myqcloud.com/models/"
)

SEED_CONTENT_VERSION = "v1"
SEED_SOURCE_REGISTRY = "wechat_miniapp_furniture_models"

# 激活闸与 resolver 共用的内容身份格式：64 位十六进制 SHA-256
_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")

# 仅 draft / 已 active（幂等重入）可调用激活；blocked/retired 禁止
ACTIVATABLE_STATUSES = frozenset({ASSET_STATUS_DRAFT, ASSET_STATUS_ACTIVE})


def is_sha256_hex(value: str | None) -> bool:
    return bool(value and _SHA256_HEX_RE.fullmatch(value))


def is_non_empty_uri(value: str | None) -> bool:
    return bool(value and value.strip())
