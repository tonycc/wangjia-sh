"""幂等导入当前小程序家具 GLB 为 draft DesignAsset（不下载远程文件）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID, uuid5

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.tenancy import DEFAULT_TENANT_ID
from app.domains.design_assets import constants as C
from app.domains.design_assets.integrity import (
    is_seed_lifecycle_draft,
    matches_seed_identity,
)
from app.domains.design_assets.models import DesignAsset, DesignAssetLod, DesignAssetVersion

# 固定命名空间，保证同一 (tenant_id, code) 生成稳定 ID
_SEED_NS = UUID("a7e0c3f1-2b4d-4e8a-9c1f-0d5e6a7b8c9d")

EnsureResult = Literal["created", "revived", "exists", "skipped"]


@dataclass(frozen=True)
class SeedFurnitureModel:
    file: str
    offset_deg: float
    semantic_category: str
    name: str


# 与 miniprogram/lib/gltf/furniture-models.ts MODEL_OFFSETS 对齐
SEED_FURNITURE_MODELS: tuple[SeedFurnitureModel, ...] = (
    SeedFurnitureModel("closet_m34223", 90.0, "wardrobe", "衣柜"),
    SeedFurnitureModel("coffee_table_marina", 0.0, "coffee_table", "茶几"),
    SeedFurnitureModel("designer_vessel_on_wooden_vanity_unit", 180.0, "vanity", "浴室柜"),
    SeedFurnitureModel("dlx_-_wooden_sideboard", 90.0, "sideboard", "餐边柜"),
    SeedFurnitureModel("dining_set", 90.0, "dining", "餐桌椅"),
    SeedFurnitureModel("double_bed_3", 0.0, "bed", "双人床"),
    SeedFurnitureModel("lamp", 0.0, "lighting", "灯具"),
    SeedFurnitureModel("low_poly_bedside_table", 90.0, "nightstand", "床头柜"),
    SeedFurnitureModel("sofa", 90.0, "sofa", "沙发"),
    SeedFurnitureModel("toilet", 0.0, "toilet", "马桶"),
    SeedFurnitureModel("tv_stand_merlin", 90.0, "tv_stand", "电视柜"),
)


def seed_design_asset_id(tenant_id: str, code: str) -> str:
    return str(uuid5(_SEED_NS, f"design-asset:{tenant_id}:{code}"))


def seed_design_asset_lod_id(tenant_id: str, code: str, purpose: str) -> str:
    return str(uuid5(_SEED_NS, f"design-asset-lod:{tenant_id}:{code}:{purpose}"))


def seed_design_asset_version_id(tenant_id: str, code: str) -> str:
    return str(uuid5(_SEED_NS, f"design-asset-version:{tenant_id}:{code}:v1"))


def furniture_source_uri(file: str) -> str:
    return f"{C.FURNITURE_MODEL_BASE_URL}{file}.glb"


def seed_furniture_manifest() -> list[dict[str, Any]]:
    """固定 manifest（测试可断言，无网络）。"""
    rows: list[dict[str, Any]] = []
    for item in SEED_FURNITURE_MODELS:
        rows.append(
            {
                "code": item.file,
                "name": item.name,
                "semantic_category": item.semantic_category,
                "asset_kind": C.ASSET_KIND_FURNITURE,
                "content_version": C.SEED_CONTENT_VERSION,
                "default_orientation_deg": item.offset_deg,
                "source_uri": furniture_source_uri(item.file),
                "source_registry": C.SEED_SOURCE_REGISTRY,
                "status": C.ASSET_STATUS_DRAFT,
                "license_status": C.LICENSE_STATUS_UNVERIFIED,
                "quality_status": C.QUALITY_STATUS_PENDING,
                "preview_lod": {
                    "purpose": C.LOD_PURPOSE_PREVIEW,
                    "format": C.LOD_FORMAT_GLB,
                    "content_version": C.SEED_CONTENT_VERSION,
                    "uri": furniture_source_uri(item.file),
                    "quality_status": C.QUALITY_STATUS_PENDING,
                },
            }
        )
    return rows


def _ensure_preview_lod(
    db_session: Session,
    *,
    tenant_id: str,
    asset: DesignAsset,
    code: str,
    lod_meta: dict[str, Any],
    allow_revive: bool,
) -> EnsureResult:
    lod = db_session.scalar(
        select(DesignAssetLod).where(
            DesignAssetLod.tenant_id == tenant_id,
            DesignAssetLod.design_asset_id == asset.id,
            DesignAssetLod.purpose == lod_meta["purpose"],
            DesignAssetLod.content_version == lod_meta["content_version"],
        )
    )
    if lod is None:
        db_session.add(
            DesignAssetLod(
                id=seed_design_asset_lod_id(tenant_id, code, lod_meta["purpose"]),
                tenant_id=tenant_id,
                design_asset_id=asset.id,
                purpose=lod_meta["purpose"],
                format=lod_meta["format"],
                content_version=lod_meta["content_version"],
                uri=lod_meta["uri"],
                content_hash=None,
                byte_size=None,
                triangle_count=None,
                vertex_count=None,
                quality_status=lod_meta["quality_status"],
            )
        )
        return "created"
    if lod.deleted_at is not None:
        if not allow_revive:
            return "skipped"
        lod.deleted_at = None
        return "revived"
    return "exists"


def _ensure_seed_version(db_session: Session, *, tenant_id: str, asset: DesignAsset) -> None:
    version = db_session.scalar(
        select(DesignAssetVersion).where(
            DesignAssetVersion.tenant_id == tenant_id,
            DesignAssetVersion.design_asset_id == asset.id,
            DesignAssetVersion.content_version == asset.content_version,
        )
    )
    if version is None:
        version = DesignAssetVersion(
            id=seed_design_asset_version_id(tenant_id, asset.code),
            tenant_id=tenant_id,
            design_asset_id=asset.id,
            content_version=asset.content_version,
            status=asset.status,
            license_status=asset.license_status,
            license_name=asset.license_name,
            license_source_url=asset.license_source_url,
            quality_status=asset.quality_status,
            width_mm=asset.width_mm,
            depth_mm=asset.depth_mm,
            height_mm=asset.height_mm,
            default_orientation_deg=asset.default_orientation_deg,
            source_uri=asset.source_uri,
            source_registry=asset.source_registry,
            canonical_frame_version=asset.canonical_frame_version,
            source_to_canonical_matrix_json=asset.source_to_canonical_matrix_json,
            canonical_bounds_json=asset.canonical_bounds_json,
            canonical_forward_axis=asset.canonical_forward_axis,
        )
        db_session.add(version)
        db_session.flush()
    db_session.execute(
        update(DesignAssetLod)
        .where(
            DesignAssetLod.tenant_id == tenant_id,
            DesignAssetLod.design_asset_id == asset.id,
            DesignAssetLod.content_version == asset.content_version,
            DesignAssetLod.design_asset_version_id.is_(None),
        )
        .values(design_asset_version_id=version.id)
    )
    if asset.status == C.ASSET_STATUS_ACTIVE and asset.active_version_id is None:
        asset.active_version_id = version.id


def seed_miniapp_furniture_design_assets(
    db_session: Session,
    *,
    tenant_id: str = DEFAULT_TENANT_ID,
) -> dict[str, int | list[str]]:
    """幂等导入 11 个 draft 资产 + preview LOD。

    - 任何 existing 记录先校验 seed 身份；不匹配则跳过并报告（含未删除的手工行）。
    - 仅 draft/unverified/pending 的 seed 行可创建/恢复 preview LOD。
    - 软删除且非原始 seed 生命周期的行跳过，避免绕过下架。
    - 稳定 ID 含 tenant_id，支持多租户并存。
    """
    created_assets = 0
    created_lods = 0
    revived_assets = 0
    revived_lods = 0
    skipped_soft_deleted: list[str] = []
    skipped_non_seed: list[str] = []

    for item in seed_furniture_manifest():
        code = item["code"]
        expected_id = seed_design_asset_id(tenant_id, code)
        identity_kwargs = {
            "expected_id": expected_id,
            "expected_source_uri": item["source_uri"],
            "expected_asset_kind": item["asset_kind"],
            "expected_content_version": item["content_version"],
        }
        existing = db_session.scalar(
            select(DesignAsset).where(
                DesignAsset.tenant_id == tenant_id,
                DesignAsset.code == code,
            )
        )
        if existing is not None:
            if not matches_seed_identity(existing, **identity_kwargs):
                skipped_non_seed.append(code)
                continue

            if existing.deleted_at is not None:
                if not is_seed_lifecycle_draft(existing):
                    skipped_soft_deleted.append(code)
                    continue
                existing.deleted_at = None
                revived_assets += 1

            # 已晋升（active 等）的 seed 行：不碰 LOD，避免复活人工删除的 preview
            if not is_seed_lifecycle_draft(existing):
                continue

            lod_result = _ensure_preview_lod(
                db_session,
                tenant_id=tenant_id,
                asset=existing,
                code=code,
                lod_meta=item["preview_lod"],
                allow_revive=True,
            )
            if lod_result == "created":
                created_lods += 1
            elif lod_result == "revived":
                revived_lods += 1
            _ensure_seed_version(db_session, tenant_id=tenant_id, asset=existing)
            continue

        asset = DesignAsset(
            id=expected_id,
            tenant_id=tenant_id,
            code=code,
            name=item["name"],
            semantic_category=item["semantic_category"],
            asset_kind=item["asset_kind"],
            content_version=item["content_version"],
            status=item["status"],
            license_status=item["license_status"],
            quality_status=item["quality_status"],
            source_uri=item["source_uri"],
            source_registry=item["source_registry"],
            default_orientation_deg=item["default_orientation_deg"],
            width_mm=None,
            depth_mm=None,
            height_mm=None,
            license_name=None,
            license_source_url=None,
        )
        db_session.add(asset)
        created_assets += 1
        lod_result = _ensure_preview_lod(
            db_session,
            tenant_id=tenant_id,
            asset=asset,
            code=code,
            lod_meta=item["preview_lod"],
            allow_revive=True,
        )
        if lod_result == "created":
            created_lods += 1
        elif lod_result == "revived":
            revived_lods += 1
        _ensure_seed_version(db_session, tenant_id=tenant_id, asset=asset)

    if created_assets or created_lods or revived_assets or revived_lods:
        db_session.commit()
    return {
        "assets": created_assets,
        "lods": created_lods,
        "revived_assets": revived_assets,
        "revived_lods": revived_lods,
        "skipped_soft_deleted": skipped_soft_deleted,
        "skipped_non_seed": skipped_non_seed,
    }
