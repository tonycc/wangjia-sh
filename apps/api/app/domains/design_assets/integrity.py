"""家具设计资产完整性校验。"""

from __future__ import annotations

import math
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.domains.design_assets import constants as C
from app.domains.design_assets.active_artifacts import (
    PURPOSE_CANONICAL,
    PURPOSE_PREVIEW_LOD1,
    resolve_active_artifacts,
)
from app.domains.design_assets.models import DesignAsset


@dataclass(frozen=True)
class IntegrityIssue:
    code: str
    message: str


def _positive(value: float | None) -> bool:
    return value is not None and math.isfinite(value) and value > 0


def design_asset_integrity_issue(db_session: Session, asset: DesignAsset) -> IntegrityIssue | None:
    if asset.quality_status != C.QUALITY_STATUS_PASSED:
        return IntegrityIssue("quality_not_passed", "quality_status must be passed")
    if not (_positive(asset.width_mm) and _positive(asset.depth_mm) and _positive(asset.height_mm)):
        return IntegrityIssue("dimensions_incomplete", "asset dimensions must be > 0")
    if not asset.content_version.strip() or not C.is_non_empty_uri(asset.source_uri):
        return IntegrityIssue("source_incomplete", "content_version and source_uri required")
    if asset.asset_kind == C.ASSET_KIND_FURNITURE:
        matrix = asset.source_to_canonical_matrix_json
        bounds = asset.canonical_bounds_json
        if asset.canonical_frame_version is None:
            return IntegrityIssue("canonical_frame_missing", "canonical_frame_version required")
        if (
            not isinstance(matrix, list)
            or len(matrix) != 16
            or not all(
                isinstance(value, int | float) and math.isfinite(float(value)) for value in matrix
            )
        ):
            return IntegrityIssue("canonical_matrix_invalid", "valid 4x4 matrix required")
        if not isinstance(bounds, dict) or not {"min_m", "max_m"}.issubset(bounds):
            return IntegrityIssue("canonical_bounds_missing", "canonical bounds required")
        if asset.canonical_forward_axis not in {"+X", "-X", "+Z", "-Z"}:
            return IntegrityIssue("canonical_forward_axis_invalid", "valid forward axis required")
    for purpose in (PURPOSE_PREVIEW_LOD1, PURPOSE_CANONICAL):
        artifact = resolve_active_artifacts(db_session, asset).get(purpose)
        if artifact is None or artifact.quality_status != C.QUALITY_STATUS_PASSED:
            return IntegrityIssue("lod_missing", f"passed {purpose} artifact required")
        if not artifact.object_path.strip() or not C.is_sha256_hex(artifact.content_hash):
            return IntegrityIssue("lod_invalid", f"valid {purpose} artifact metadata required")
        if artifact.byte_size is None or artifact.byte_size <= 0:
            return IntegrityIssue("lod_byte_size_missing", f"{purpose} artifact byte_size required")
    return None


def matches_seed_identity(
    asset: DesignAsset,
    *,
    expected_id: str,
    expected_source_uri: str,
    expected_asset_kind: str = C.ASSET_KIND_FURNITURE,
    expected_content_version: str = C.SEED_CONTENT_VERSION,
) -> bool:
    return (
        asset.source_registry == C.SEED_SOURCE_REGISTRY
        and asset.id == expected_id
        and asset.asset_kind == expected_asset_kind
        and asset.content_version == expected_content_version
        and asset.source_uri == expected_source_uri
    )


def is_seed_lifecycle_draft(asset: DesignAsset) -> bool:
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
    return matches_seed_identity(
        asset,
        expected_id=expected_id,
        expected_source_uri=expected_source_uri,
        expected_asset_kind=expected_asset_kind,
        expected_content_version=expected_content_version,
    ) and is_seed_lifecycle_draft(asset)
