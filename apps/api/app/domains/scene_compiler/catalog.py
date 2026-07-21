"""从 DesignAssetCatalogService 装载 production-ready 资产供纯 compiler 使用。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.design_assets import constants as C
from app.domains.design_assets.models import DesignAssetLod, PbrMaterialAsset
from app.domains.design_assets.service import DesignAssetCatalogService
from app.domains.scene_compiler.assets import ReadyDesignAsset, ReadyLod, ReadyPbrMaterial


def _pick_lod(
    lods: list[DesignAssetLod],
    *,
    purpose: str,
    content_version: str,
) -> DesignAssetLod | None:
    matched = [
        lod
        for lod in lods
        if lod.purpose == purpose
        and lod.content_version == content_version
        and lod.quality_status == C.QUALITY_STATUS_PASSED
        and lod.content_hash
        and not lod.deleted_at
    ]
    matched.sort(key=lambda lod: lod.id)
    return matched[0] if matched else None


def load_ready_design_assets(
    db_session: Session, *, tenant_id: str
) -> list[ReadyDesignAsset]:
    catalog = DesignAssetCatalogService(db_session)
    assets = catalog.list_active_design_assets(tenant_id=tenant_id)
    ready: list[ReadyDesignAsset] = []
    for asset in assets:
        lods = list(
            db_session.scalars(
                select(DesignAssetLod).where(
                    DesignAssetLod.tenant_id == tenant_id,
                    DesignAssetLod.design_asset_id == asset.id,
                    DesignAssetLod.deleted_at.is_(None),
                )
            ).all()
        )
        preview = _pick_lod(
            lods, purpose=C.LOD_PURPOSE_PREVIEW, content_version=asset.content_version
        )
        render = _pick_lod(
            lods, purpose=C.LOD_PURPOSE_RENDER, content_version=asset.content_version
        )
        if preview is None or render is None:
            continue
        if preview.byte_size is None or render.byte_size is None:
            continue
        if asset.width_mm is None or asset.depth_mm is None or asset.height_mm is None:
            continue
        ready.append(
            ReadyDesignAsset(
                id=asset.id,
                code=asset.code,
                content_version=asset.content_version,
                semantic_category=asset.semantic_category,
                width_mm=float(asset.width_mm),
                depth_mm=float(asset.depth_mm),
                height_mm=float(asset.height_mm),
                default_orientation_deg=float(asset.default_orientation_deg),
                canonical_frame_version=asset.canonical_frame_version,
                source_to_canonical_matrix=(
                    tuple(float(v) for v in asset.source_to_canonical_matrix_json)
                    if isinstance(asset.source_to_canonical_matrix_json, list)
                    else None
                ),
                canonical_bounds=(
                    dict(asset.canonical_bounds_json)
                    if isinstance(asset.canonical_bounds_json, dict)
                    else None
                ),
                canonical_forward_axis=asset.canonical_forward_axis,
                preview_lod=ReadyLod(
                    id=preview.id,
                    purpose=preview.purpose,
                    uri=preview.uri,
                    content_hash=preview.content_hash or "",
                    content_version=preview.content_version,
                    format=preview.format,
                    byte_size=preview.byte_size,
                    license_id=asset.license_name or asset.license_source_url or "",
                    quality_version=preview.content_version,
                ),
                render_lod=ReadyLod(
                    id=render.id,
                    purpose=render.purpose,
                    uri=render.uri,
                    content_hash=render.content_hash or "",
                    content_version=render.content_version,
                    format=render.format,
                    byte_size=render.byte_size,
                    license_id=asset.license_name or asset.license_source_url or "",
                    quality_version=render.content_version,
                ),
            )
        )
    ready.sort(key=lambda a: (a.code, a.id))
    return ready


def load_ready_pbr_materials(
    db_session: Session, *, tenant_id: str
) -> list[ReadyPbrMaterial]:
    catalog = DesignAssetCatalogService(db_session)
    rows = db_session.scalars(
        select(PbrMaterialAsset).where(
            PbrMaterialAsset.tenant_id == tenant_id,
            PbrMaterialAsset.deleted_at.is_(None),
            PbrMaterialAsset.status == C.ASSET_STATUS_ACTIVE,
        )
    ).all()
    ready: list[ReadyPbrMaterial] = []
    for row in rows:
        if not catalog._is_resolver_ready_pbr(row):  # noqa: SLF001
            continue
        raw_tags = row.semantic_tags_json if isinstance(row.semantic_tags_json, list) else []
        tags: list[str] = []
        for item in raw_tags:
            tag = str(item) if item is not None else ""
            if tag and tag not in tags:
                tags.append(tag)
        ready.append(
            ReadyPbrMaterial(
                id=row.id,
                code=row.code,
                content_version=row.content_version,
                texture_set_hash=row.texture_set_hash or "",
                semantic_category=str(row.semantic_category or ""),
                semantic_tags=tuple(tags),
                base_color_uri=row.base_color_uri,
                normal_uri=row.normal_uri,
                roughness_uri=row.roughness_uri,
                metallic_uri=row.metallic_uri,
                ao_uri=row.ao_uri,
                physical_width_mm=row.physical_width_mm,
                physical_height_mm=row.physical_height_mm,
                render_params=(
                    dict(row.render_params_json)
                    if isinstance(row.render_params_json, dict)
                    else None
                ),
            )
        )
    ready.sort(key=lambda m: (m.code, m.id))
    return ready
