"""从 DesignAssetCatalogService 装载 production-ready 资产供纯 compiler 使用。

ASSET-ROOT-001 单表根治：直读 `design_asset_artifacts`（经
`design_assets.active_artifacts` 消歧），不再经 `design_asset_lods` 投影。
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.domains.design_assets.active_artifacts import (
    PURPOSE_CANONICAL,
    PURPOSE_PLAN_2D,
    PURPOSE_PREVIEW_LOD1,
    PURPOSE_PREVIEW_LOD2,
    resolve_active_artifacts,
)
from app.domains.design_assets.models import DesignAssetArtifact
from app.domains.design_assets.service import DesignAssetCatalogService
from app.domains.scene_compiler.assets import ReadyDesignAsset, ReadyLod


def load_ready_design_assets(
    db_session: Session, *, tenant_id: str
) -> list[ReadyDesignAsset]:
    catalog = DesignAssetCatalogService(db_session)
    assets = catalog.list_active_design_assets(tenant_id=tenant_id)
    ready: list[ReadyDesignAsset] = []
    for asset in assets:
        artifacts = resolve_active_artifacts(db_session, asset)
        canonical = artifacts.get(PURPOSE_CANONICAL)
        preview1 = artifacts.get(PURPOSE_PREVIEW_LOD1)
        if canonical is None or preview1 is None:
            continue
        if asset.width_mm is None or asset.depth_mm is None or asset.height_mm is None:
            continue
        # 可选下发产物：缺失不剔除资产（初期存量兼容）
        preview2 = artifacts.get(PURPOSE_PREVIEW_LOD2)
        plan_2d = artifacts.get(PURPOSE_PLAN_2D)

        def _ready_lod(artifact: DesignAssetArtifact, _asset=asset) -> ReadyLod:  # noqa: B008
            return ReadyLod(
                id=artifact.id,
                purpose=artifact.purpose,
                uri=f"storage://{artifact.object_path}",
                content_hash=artifact.content_hash or "",
                content_version=_asset.content_version,
                format=artifact.format,
                byte_size=artifact.byte_size or 0,
                license_id=_asset.license_name or _asset.license_source_url or "",
                quality_version=_asset.content_version,
            )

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
                preview_lod=_ready_lod(preview1),
                render_lod=_ready_lod(canonical),
                preview_lod2=_ready_lod(preview2) if preview2 else None,
                plan_2d=_ready_lod(plan_2d) if plan_2d else None,
                derivation_job_id=canonical.derivation_job_id,
            )
        )
    ready.sort(key=lambda a: (a.code, a.id))
    return ready
