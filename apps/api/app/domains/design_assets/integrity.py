"""Design/PBR 完整性校验：激活闸与 resolver 共用，避免规则漂移。"""

from __future__ import annotations

import math
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.design_assets import constants as C
from app.domains.design_assets.models import DesignAsset, DesignAssetLod, PbrMaterialAsset


@dataclass(frozen=True)
class IntegrityIssue:
    code: str
    message: str


def _positive(value: float | None) -> bool:
    return value is not None and math.isfinite(value) and value > 0


def assert_finite_json(
    value: object, *, path: str = "render_params_json"
) -> IntegrityIssue | None:
    if isinstance(value, dict):
        for key, item in value.items():
            issue = assert_finite_json(item, path=f"{path}.{key}")
            if issue is not None:
                return issue
        return None
    if isinstance(value, list):
        for idx, item in enumerate(value):
            issue = assert_finite_json(item, path=f"{path}[{idx}]")
            if issue is not None:
                return issue
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return IntegrityIssue(
            "invalid_render_params", f"non-finite float at {path}"
        )
    return None


def lods_by_purpose(
    db_session: Session, asset: DesignAsset
) -> dict[str, DesignAssetLod]:
    lods = db_session.scalars(
        select(DesignAssetLod).where(
            DesignAssetLod.design_asset_id == asset.id,
            DesignAssetLod.tenant_id == asset.tenant_id,
            DesignAssetLod.deleted_at.is_(None),
            DesignAssetLod.content_version == asset.content_version,
        )
    )
    return {lod.purpose: lod for lod in lods}


def design_asset_integrity_issue(
    db_session: Session, asset: DesignAsset
) -> IntegrityIssue | None:
    """生产可用完整性（不含 status==active；激活另检 status 流转）。"""
    if asset.license_status != C.LICENSE_STATUS_VERIFIED:
        return IntegrityIssue(
            "license_not_verified", "license_status must be verified"
        )
    if not (asset.license_name or asset.license_source_url):
        return IntegrityIssue(
            "license_source_missing",
            "license_name or license_source_url required",
        )
    if asset.quality_status != C.QUALITY_STATUS_PASSED:
        return IntegrityIssue(
            "quality_not_passed", "quality_status must be passed"
        )
    if not (
        _positive(asset.width_mm)
        and _positive(asset.depth_mm)
        and _positive(asset.height_mm)
    ):
        return IntegrityIssue(
            "dimensions_incomplete",
            "width_mm, depth_mm, height_mm must all be > 0",
        )
    if not (asset.content_version and asset.content_version.strip()):
        return IntegrityIssue(
            "content_version_missing", "content_version required"
        )
    if not C.is_non_empty_uri(asset.source_uri):
        return IntegrityIssue(
            "source_incomplete", "source_uri required"
        )
    if asset.asset_kind == C.ASSET_KIND_FURNITURE:
        if asset.canonical_frame_version is None:
            return IntegrityIssue(
                "canonical_frame_missing", "canonical_frame_version required"
            )
        matrix = asset.source_to_canonical_matrix_json
        if not isinstance(matrix, list) or len(matrix) != 16:
            return IntegrityIssue(
                "canonical_matrix_missing",
                "source_to_canonical_matrix_json must contain 16 numbers",
            )
        if not all(isinstance(v, int | float) and math.isfinite(float(v)) for v in matrix):
            return IntegrityIssue(
                "canonical_matrix_invalid",
                "source_to_canonical_matrix_json must contain finite numbers",
            )
        bounds = asset.canonical_bounds_json
        if not isinstance(bounds, dict) or not all(
            key in bounds for key in ("min_m", "max_m")
        ):
            return IntegrityIssue(
                "canonical_bounds_missing", "canonical_bounds_json min_m/max_m required"
            )
        if asset.canonical_forward_axis not in {"+X", "-X", "+Z", "-Z"}:
            return IntegrityIssue(
                "canonical_forward_axis_invalid",
                "canonical_forward_axis must be one of +X/-X/+Z/-Z",
            )
    by_purpose = lods_by_purpose(db_session, asset)
    for purpose in (C.LOD_PURPOSE_PREVIEW, C.LOD_PURPOSE_RENDER):
        lod = by_purpose.get(purpose)
        if lod is None:
            return IntegrityIssue(
                "lod_missing",
                f"missing {purpose} LOD for content_version={asset.content_version}",
            )
        if lod.tenant_id != asset.tenant_id:
            return IntegrityIssue(
                "lod_tenant_mismatch", "LOD tenant must match asset"
            )
        if lod.quality_status != C.QUALITY_STATUS_PASSED:
            return IntegrityIssue(
                "lod_quality_not_passed",
                f"{purpose} LOD quality_status must be passed",
            )
        if not C.is_non_empty_uri(lod.uri):
            return IntegrityIssue(
                "lod_uri_invalid",
                f"{purpose} LOD uri must be a non-empty URI",
            )
        if not C.is_sha256_hex(lod.content_hash):
            return IntegrityIssue(
                "lod_hash_invalid",
                f"{purpose} LOD content_hash must be 64-char SHA-256 hex",
            )
        if lod.byte_size is None or lod.byte_size <= 0:
            return IntegrityIssue(
                "lod_byte_size_missing", f"{purpose} LOD byte_size must be > 0"
            )
    return None


def pbr_material_integrity_issue(asset: PbrMaterialAsset) -> IntegrityIssue | None:
    if not (asset.content_version and asset.content_version.strip()):
        return IntegrityIssue(
            "content_version_missing", "content_version required"
        )
    if asset.license_status != C.LICENSE_STATUS_VERIFIED:
        return IntegrityIssue(
            "license_not_verified", "license_status must be verified"
        )
    if not (asset.license_name or asset.license_source_url):
        return IntegrityIssue(
            "license_source_missing",
            "license_name or license_source_url required",
        )
    if asset.quality_status != C.QUALITY_STATUS_PASSED:
        return IntegrityIssue(
            "quality_not_passed", "quality_status must be passed"
        )
    if not C.is_non_empty_uri(asset.base_color_uri):
        return IntegrityIssue("base_color_missing", "base_color_uri required")
    if not C.is_sha256_hex(asset.texture_set_hash):
        return IntegrityIssue(
            "texture_hash_invalid",
            "texture_set_hash must be 64-char SHA-256 hex",
        )
    if not (
        _positive(asset.physical_width_mm)
        and _positive(asset.physical_height_mm)
    ):
        return IntegrityIssue(
            "physical_size_incomplete",
            "physical_width_mm and physical_height_mm must be > 0",
        )
    if asset.render_params_json is not None:
        finite_issue = assert_finite_json(asset.render_params_json)
        if finite_issue is not None:
            return finite_issue

    # Validate texture_files per-file metadata matches production render compiler requirements
    # The compiler (scene_compiler/compiler.py:_pbr_texture_file_ref) requires each texture
    # in texture_files to have: sha256/content_hash (64-char), byte_size (>0), and optionally
    # license_id and quality_version. Without these, active materials will fail at render time.
    texture_issue = _validate_texture_files_metadata(asset)
    if texture_issue is not None:
        return texture_issue

    return None


def _validate_texture_files_metadata(asset: PbrMaterialAsset) -> IntegrityIssue | None:
    """Ensure texture_files metadata matches production render compiler contract.

    The render compiler requires per-file object_path, sha256, byte_size for each
    texture slot that has a URI. This must be validated at activation time, not just
    at render compile time, to prevent active materials from failing during production.
    """
    # Map of texture slot name to URI field
    texture_slots = {
        "base_color": asset.base_color_uri,
        "normal": asset.normal_uri,
        "roughness": asset.roughness_uri,
        "metallic": asset.metallic_uri,
        "ao": asset.ao_uri,
    }

    render_params = asset.render_params_json or {}
    texture_files = render_params.get("texture_files")
    if not isinstance(texture_files, dict):
        texture_files = render_params.get("textures")

    for slot_name, uri in texture_slots.items():
        if not C.is_non_empty_uri(uri):
            continue  # Slot not present, skip

        # If URI is present, texture_files metadata must be present and valid
        if not isinstance(texture_files, dict):
            return IntegrityIssue(
                "texture_files_missing",
                f"render_params.texture_files required when {slot_name}_uri is set",
            )

        meta = texture_files.get(slot_name)
        if not isinstance(meta, dict):
            return IntegrityIssue(
                "texture_file_metadata_missing",
                f"render_params.texture_files.{slot_name} metadata required",
            )

        # Validate sha256/content_hash using proper hex validation
        sha256 = str(meta.get("sha256") or meta.get("content_hash") or "")
        if not C.is_sha256_hex(sha256):
            return IntegrityIssue(
                "texture_file_hash_invalid",
                f"render_params.texture_files.{slot_name}.sha256 must be valid 64-char SHA-256 hex",
            )

        # Validate byte_size
        byte_size = meta.get("byte_size")
        try:
            byte_size_int = int(byte_size)
        except (TypeError, ValueError):
            return IntegrityIssue(
                "texture_file_byte_size_invalid",
                f"render_params.texture_files.{slot_name}.byte_size must be positive int",
            )
        if byte_size_int <= 0:
            return IntegrityIssue(
                "texture_file_byte_size_invalid",
                f"render_params.texture_files.{slot_name}.byte_size must be > 0",
            )

        # Validate license_id is required and non-empty
        license_id = meta.get("license_id")
        if license_id is None or not (isinstance(license_id, str) and license_id.strip()):
            return IntegrityIssue(
                "texture_file_license_missing",
                f"render_params.texture_files.{slot_name}.license_id is required",
            )

        # Validate quality_version is required and non-empty
        quality_version = meta.get("quality_version")
        if quality_version is None or not (
            isinstance(quality_version, str) and quality_version.strip()
        ):
            return IntegrityIssue(
                "texture_file_quality_missing",
                f"render_params.texture_files.{slot_name}.quality_version is required",
            )

        # Validate URI is a relative object path (not file:// or absolute path)
        # The production RenderFileRefV1 only accepts relative object paths
        object_path = meta.get("object_path")
        if object_path is not None:
            if not isinstance(object_path, str) or not object_path.strip():
                return IntegrityIssue(
                    "texture_file_object_path_invalid",
                    f"render_params.texture_files.{slot_name}.object_path must be non-empty string",
                )
            if "://" in object_path or object_path.startswith("/") or "\\" in object_path:
                return IntegrityIssue(
                    "texture_file_object_path_invalid",
                    f"render_params.texture_files.{slot_name}.object_path must be relative path",
                )

    return None


def matches_seed_identity(
    asset: DesignAsset,
    *,
    expected_id: str,
    expected_source_uri: str,
    expected_asset_kind: str = C.ASSET_KIND_FURNITURE,
    expected_content_version: str = C.SEED_CONTENT_VERSION,
) -> bool:
    """是否为 seed 写入的资产身份（不含生命周期状态）。"""
    return (
        asset.source_registry == C.SEED_SOURCE_REGISTRY
        and asset.id == expected_id
        and asset.asset_kind == expected_asset_kind
        and asset.content_version == expected_content_version
        and asset.source_uri == expected_source_uri
    )


def is_seed_lifecycle_draft(asset: DesignAsset) -> bool:
    """是否仍处于 seed 默认生命周期（可安全写入/恢复 LOD）。"""
    return (
        asset.status == C.ASSET_STATUS_DRAFT
        and asset.license_status == C.LICENSE_STATUS_UNVERIFIED
        and asset.quality_status == C.QUALITY_STATUS_PENDING
    )


def is_original_seed_state(
    asset: DesignAsset,
    *,
    expected_id: str,
    expected_source_uri: str,
    expected_asset_kind: str = C.ASSET_KIND_FURNITURE,
    expected_content_version: str = C.SEED_CONTENT_VERSION,
) -> bool:
    """匹配 seed 身份且仍为 draft/unverified/pending 的行可被安全恢复。"""
    return matches_seed_identity(
        asset,
        expected_id=expected_id,
        expected_source_uri=expected_source_uri,
        expected_asset_kind=expected_asset_kind,
        expected_content_version=expected_content_version,
    ) and is_seed_lifecycle_draft(asset)
