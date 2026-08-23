"""Design asset catalog constants (ASSET-001)."""

from __future__ import annotations

import re

ASSET_CODE_PREFIX = "DA-"
ASSET_CODE_RANDOM_LENGTH = 8
ASSET_CODE_GENERATE_MAX_ATTEMPTS = 10

SEMANTIC_CATEGORY_CODE_PREFIX = "C"
SEMANTIC_CATEGORY_CODE_RANDOM_LENGTH = 8
SEMANTIC_CATEGORY_CODE_GENERATE_MAX_ATTEMPTS = 10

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
LOD_PURPOSE_PLAN_2D = "plan_2d"
LOD_PURPOSE_PREVIEW_LOD2 = "preview_lod2"
LOD_PURPOSES = frozenset(
    {
        LOD_PURPOSE_PLAN_2D,
        LOD_PURPOSE_PREVIEW,
        LOD_PURPOSE_RENDER,
        LOD_PURPOSE_PREVIEW_LOD2,
    }
)

# ASSET-ROOT-001：C 端交付的派生产物 purpose（artifacts 表的真实词汇）。
# 激活/完整性/missing 检查统一用这套新词汇，不再用旧 LOD preview/render 投影名。
ARTIFACT_PURPOSE_CANONICAL = "canonical"
ARTIFACT_PURPOSE_PREVIEW_LOD1 = "preview_lod1"
ARTIFACT_PURPOSE_PREVIEW_LOD2 = "preview_lod2"
ARTIFACT_PURPOSE_PLAN_2D = "plan_2d"  # 存量产物可读；新派生不再生成
ARTIFACT_PURPOSES = frozenset(
    {
        ARTIFACT_PURPOSE_CANONICAL,
        ARTIFACT_PURPOSE_PREVIEW_LOD1,
        ARTIFACT_PURPOSE_PREVIEW_LOD2,
    }
)

LOD_FORMAT_PNG = "png"
LOD_FORMAT_WEBP = "webp"
LOD_FORMAT_GLB = "glb"
LOD_FORMATS = frozenset({LOD_FORMAT_PNG, LOD_FORMAT_WEBP, LOD_FORMAT_GLB})

ASSET_KIND_FURNITURE = "furniture"

# 当前小程序 COS 家具模型基址（与 miniprogram/config/env.ts 对齐）
# 激活闸与 resolver 共用的内容身份格式：64 位十六进制 SHA-256
_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")

# 仅 draft / 已 active（幂等重入）可调用激活；blocked/retired 禁止
ACTIVATABLE_STATUSES = frozenset({ASSET_STATUS_DRAFT, ASSET_STATUS_ACTIVE})


def is_sha256_hex(value: str | None) -> bool:
    return bool(value and _SHA256_HEX_RE.fullmatch(value))


def is_non_empty_uri(value: str | None) -> bool:
    return bool(value and value.strip())
