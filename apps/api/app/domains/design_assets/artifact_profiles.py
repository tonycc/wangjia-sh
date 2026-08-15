"""Versioned design-model derivation profile (ASSET-MODEL-001 M0).

This module is the single machine-readable policy for future source ingestion,
derivation workers, validation reports, and mini-program manifests.  The legacy
``preview``/``render`` upload purposes deliberately remain outside this profile
until the M1 data migration; they must never be interpreted as new artifacts.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from types import MappingProxyType
from typing import Literal

DerivationReadiness = Literal["catalog_ready", "mobile_ready", "ai_ready"]
DeliveryScope = Literal["internal", "miniapp"]

DERIVATION_PROFILE_VERSION = "design-model-derivation-v1"


@dataclass(frozen=True, slots=True)
class SourceAssetProfile:
    accepted_extensions: tuple[str, ...]
    max_byte_size: int
    zip_model_file_count: int
    # 兼容已发布的 v1 profile 字段；新代码统一使用 zip_model_file_count。
    zip_fbx_file_count: int
    static_mesh_only: bool
    external_upload: bool


@dataclass(frozen=True, slots=True)
class ArtifactProfile:
    purpose: str
    label: str
    allowed_formats: tuple[str, ...]
    mime_types: tuple[str, ...]
    target_byte_size: int
    max_byte_size: int
    target_triangle_count: int | None
    max_triangle_count: int | None
    max_texture_edge_px: int | None
    max_image_edge_px: int | None
    max_material_count: int | None
    max_draw_calls: int | None
    max_variant_count: int
    delivery_scope: DeliveryScope
    readiness_dimensions: tuple[DerivationReadiness, ...]
    storage_visibility: Literal["private"] = "private"
    external_upload: bool = False


SOURCE_ASSET_PROFILE = SourceAssetProfile(
    accepted_extensions=("fbx", "obj", "zip"),
    max_byte_size=200 * 1024 * 1024,
    zip_model_file_count=1,
    zip_fbx_file_count=1,
    static_mesh_only=True,
    external_upload=True,
)

ARTIFACT_PROFILES: tuple[ArtifactProfile, ...] = (
    ArtifactProfile(
        purpose="canonical",
        label="标准化主模型",
        allowed_formats=("glb",),
        mime_types=("model/gltf-binary",),
        target_byte_size=20 * 1024 * 1024,
        max_byte_size=50 * 1024 * 1024,
        target_triangle_count=None,
        max_triangle_count=None,
        max_texture_edge_px=None,
        max_image_edge_px=None,
        max_material_count=None,
        max_draw_calls=None,
        max_variant_count=1,
        delivery_scope="internal",
        readiness_dimensions=("catalog_ready",),
    ),
    ArtifactProfile(
        purpose="plan_2d",
        label="2D 平面图",
        allowed_formats=("webp", "png"),
        mime_types=("image/webp", "image/png"),
        target_byte_size=200 * 1024,
        max_byte_size=300 * 1024,
        target_triangle_count=None,
        max_triangle_count=None,
        max_texture_edge_px=None,
        max_image_edge_px=2048,
        max_material_count=None,
        max_draw_calls=None,
        max_variant_count=1,
        delivery_scope="miniapp",
        readiness_dimensions=("mobile_ready",),
    ),
    ArtifactProfile(
        purpose="preview_lod1",
        label="小程序标准预览",
        allowed_formats=("glb",),
        mime_types=("model/gltf-binary",),
        target_byte_size=2 * 1024 * 1024,
        max_byte_size=3 * 1024 * 1024,
        target_triangle_count=30_000,
        max_triangle_count=50_000,
        max_texture_edge_px=1024,
        max_image_edge_px=None,
        max_material_count=8,
        max_draw_calls=20,
        max_variant_count=1,
        delivery_scope="miniapp",
        readiness_dimensions=("mobile_ready",),
    ),
    ArtifactProfile(
        purpose="preview_lod2",
        label="小程序轻量预览",
        allowed_formats=("glb",),
        mime_types=("model/gltf-binary",),
        target_byte_size=800 * 1024,
        max_byte_size=1 * 1024 * 1024,
        target_triangle_count=10_000,
        max_triangle_count=15_000,
        max_texture_edge_px=512,
        max_image_edge_px=None,
        max_material_count=4,
        max_draw_calls=10,
        max_variant_count=1,
        delivery_scope="miniapp",
        readiness_dimensions=("mobile_ready",),
    ),
    ArtifactProfile(
        purpose="ai_control",
        label="AI 控制模型",
        allowed_formats=("glb",),
        mime_types=("model/gltf-binary",),
        target_byte_size=1 * 1024 * 1024,
        max_byte_size=2 * 1024 * 1024,
        target_triangle_count=30_000,
        max_triangle_count=50_000,
        max_texture_edge_px=0,
        max_image_edge_px=None,
        max_material_count=8,
        max_draw_calls=20,
        max_variant_count=1,
        delivery_scope="internal",
        readiness_dimensions=("ai_ready",),
    ),
    ArtifactProfile(
        purpose="appearance_ref",
        label="外观参考图",
        allowed_formats=("webp",),
        mime_types=("image/webp",),
        target_byte_size=400 * 1024,
        max_byte_size=800 * 1024,
        target_triangle_count=None,
        max_triangle_count=None,
        max_texture_edge_px=None,
        max_image_edge_px=1536,
        max_material_count=None,
        max_draw_calls=None,
        max_variant_count=4,
        delivery_scope="internal",
        readiness_dimensions=("ai_ready",),
    ),
)

ARTIFACT_PROFILE_BY_PURPOSE = MappingProxyType(
    {profile.purpose: profile for profile in ARTIFACT_PROFILES}
)


def derivation_profile_document() -> dict[str, object]:
    """Return the canonical JSON-compatible profile document."""

    return {
        "profile_version": DERIVATION_PROFILE_VERSION,
        "source": asdict(SOURCE_ASSET_PROFILE),
        "artifacts": [asdict(profile) for profile in ARTIFACT_PROFILES],
    }


def derivation_profile_hash() -> str:
    encoded = json.dumps(
        derivation_profile_document(),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
