"""测试辅助：seed 一个「ready」家具资产（版本 + 成功派生任务 + artifacts）。

ASSET-ROOT-001 后，编译/下发读 `design_asset_artifacts` 而非 lods；本 helper 构造
active 资产 + 生效版本 + 一条成功派生任务 + 指定 purpose 的 passed artifacts，
供 scene_compiler / floorplans / design_assets 测试共用。
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.domains.design_assets import constants as C
from app.domains.design_assets.artifact_profiles import (
    DERIVATION_PROFILE_VERSION,
    derivation_profile_hash,
)
from app.domains.design_assets.models import (
    DesignAsset,
    DesignAssetArtifact,
    DesignAssetDerivationJob,
    DesignAssetVersion,
)

IDENTITY_4X4 = [
    1.0, 0.0, 0.0, 0.0,
    0.0, 1.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0,
    0.0, 0.0, 0.0, 1.0,
]
BOUNDS = {"min_m": [0.0, 0.0, 0.0], "max_m": [1.0, 1.0, 1.0]}

_MIME = {"glb": "model/gltf-binary", "webp": "image/webp", "png": "image/png"}


def _artifact(
    *,
    asset_id: str,
    version_id: str,
    job_id: str,
    tenant_id: str,
    purpose: str,
    fmt: str,
    byte_size: int,
    profile_hash: str,
) -> DesignAssetArtifact:
    return DesignAssetArtifact(
        id=f"artifact-{asset_id}-{purpose}",
        tenant_id=tenant_id,
        design_asset_id=asset_id,
        design_asset_version_id=version_id,
        derivation_job_id=job_id,
        purpose=purpose,
        variant="default",
        format=fmt,
        object_path=f"assets/{purpose}.{fmt}",
        mime_type=_MIME.get(fmt, "application/octet-stream"),
        content_hash=("a" if purpose != "plan_2d" else "b") * 64,
        byte_size=byte_size,
        profile_version=DERIVATION_PROFILE_VERSION,
        profile_hash=profile_hash,
        quality_status=C.QUALITY_STATUS_PASSED,
    )


def seed_ready_asset(
    db: Session,
    *,
    tenant_id: str,
    asset_id: str = "asset-1",
    code: str = "sofa",
    name: str = "沙发",
    semantic_category: str = "sofa",
    with_optional: bool = False,
    width_mm: float = 2000.0,
    depth_mm: float = 900.0,
    height_mm: float = 800.0,
    default_orientation_deg: float = 0.0,
) -> DesignAsset:
    """seed 一个 active 资产及其生效版本/成功任务/artifacts。

    必备：canonical + preview_lod1；可选（with_optional）：preview_lod2 + plan_2d。
    """

    profile_hash = derivation_profile_hash()
    version_id = f"version-{asset_id}"
    job_id = f"job-{asset_id}"

    asset = DesignAsset(
        id=asset_id,
        tenant_id=tenant_id,
        code=code,
        name=name,
        semantic_category=semantic_category,
        asset_kind=C.ASSET_KIND_FURNITURE,
        content_version="v1",
        status=C.ASSET_STATUS_ACTIVE,
        license_status=C.LICENSE_STATUS_VERIFIED,
        quality_status=C.QUALITY_STATUS_PASSED,
        source_uri="https://example.com/sofa.glb",
        source_registry="manual",
        active_version_id=version_id,
        width_mm=width_mm,
        depth_mm=depth_mm,
        height_mm=height_mm,
        default_orientation_deg=default_orientation_deg,
        canonical_frame_version=1,
        source_to_canonical_matrix_json=IDENTITY_4X4,
        canonical_bounds_json=BOUNDS,
        canonical_forward_axis="+Z",
    )
    db.add(asset)
    db.add(
        DesignAssetVersion(
            id=version_id,
            tenant_id=tenant_id,
            design_asset_id=asset_id,
            content_version="v1",
            status=C.ASSET_STATUS_ACTIVE,
            license_status=C.LICENSE_STATUS_VERIFIED,
            quality_status=C.QUALITY_STATUS_PASSED,
            source_uri="https://example.com/sofa.glb",
            width_mm=width_mm,
            depth_mm=depth_mm,
            height_mm=height_mm,
            default_orientation_deg=default_orientation_deg,
            canonical_frame_version=1,
            source_to_canonical_matrix_json=IDENTITY_4X4,
            canonical_bounds_json=BOUNDS,
            canonical_forward_axis="+Z",
        )
    )
    db.add(
        DesignAssetDerivationJob(
            id=job_id,
            tenant_id=tenant_id,
            design_asset_id=asset_id,
            design_asset_version_id=version_id,
            status="awaiting_review",
            current_stage="awaiting_review",
            source_object_path="sources/sofa.fbx",
            source_content_hash="c" * 64,
            profile_version=DERIVATION_PROFILE_VERSION,
            profile_hash=profile_hash,
            idempotency_key=f"idem-{asset_id}",
            attempt_count=1,
        )
    )
    for purpose, fmt, size in [
        ("canonical", "glb", 5_000_000),
        ("preview_lod1", "glb", 2_000_000),
    ]:
        db.add(
            _artifact(
                asset_id=asset_id,
                version_id=version_id,
                job_id=job_id,
                tenant_id=tenant_id,
                purpose=purpose,
                fmt=fmt,
                byte_size=size,
                profile_hash=profile_hash,
            )
        )
    if with_optional:
        for purpose, fmt, size in [
            ("preview_lod2", "glb", 800_000),
            ("plan_2d", "webp", 200_000),
        ]:
            db.add(
                _artifact(
                    asset_id=asset_id,
                    version_id=version_id,
                    job_id=job_id,
                    tenant_id=tenant_id,
                    purpose=purpose,
                    fmt=fmt,
                    byte_size=size,
                    profile_hash=profile_hash,
                )
            )
    db.commit()
    return asset
