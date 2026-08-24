"""从 DesignAssetCatalogService 装载 production-ready 资产供纯 compiler 使用。

ASSET-ROOT-001 单表根治：直读 `design_asset_artifacts`（经
`design_assets.active_artifacts` 消歧），不再经 `design_asset_lods` 投影。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.design_assets.active_artifacts import (
    PURPOSE_CANONICAL,
    PURPOSE_PLAN_2D,
    PURPOSE_PREVIEW_LOD1,
    PURPOSE_PREVIEW_LOD2,
    resolve_active_artifacts,
)
from app.domains.design_assets.models import DesignAssetArtifact, DesignAssetStyleBinding
from app.domains.design_assets.semantic_categories import _rows
from app.domains.design_assets.service import DesignAssetCatalogService
from app.domains.scene_compiler.assets import (
    NAME_HINTS_V1,
    SEMANTIC_CATEGORY_ALIASES_V1,
    ReadyDesignAsset,
    ReadyLod,
)


def load_semantic_category_map(
    db_session: Session, *, tenant_id: str
) -> dict[str, tuple[str, ...]]:
    """布局类别 → 可匹配的资产类别候选（含租户自定义类别）。

    自定义类别通过 ``layout_category`` 桥接回受控布局词汇；无 layout_category 的
    类别仅能以自身 code 参与匹配（例如名称提示直接命中）。
    """
    # 以静态跨类别回退映射为基底：仅存在通用资产（如 table）时，
    # coffee_table/dining 等 slot 仍能回退命中，不丢静态兜底候选
    mapping: dict[str, list[str]] = {
        key: list(codes) for key, codes in SEMANTIC_CATEGORY_ALIASES_V1.items()
    }
    for row in _rows(db_session, tenant_id, enabled_only=True):
        codes = [row.code, *[str(a).lower() for a in (row.aliases_json or [])]]
        # 别名也作为 key：历史 StyleKit 值（closet/lamp/bathroom）与自定义别名都能命中
        keys = {row.code, row.layout_category or row.code, *codes[1:]}
        for key in keys:
            bucket = mapping.setdefault(key, [])
            for code in codes:
                if code not in bucket:
                    bucket.append(code)
    return {key: tuple(value) for key, value in mapping.items()}


def load_name_hints(db_session: Session, *, tenant_id: str) -> tuple[tuple[str, str], ...]:
    """名称提示 → 类别，以静态 NAME_HINTS_V1 为基底，叠加租户自定义类别。

    与 category_map 一致：无租户自定义时仍保留静态提示，避免 slot 名推导退化；
    租户自定义提示追加在后，resolver 按长词优先消费，重复 needle 由 resolver 去重。
    """
    hints: list[tuple[str, str]] = list(NAME_HINTS_V1)
    for row in _rows(db_session, tenant_id, enabled_only=True):
        label = row.label.strip()
        if label:
            hints.append((label, row.code))
        for alias in row.aliases_json or []:
            text = str(alias).strip()
            if text:
                hints.append((text, row.code))
    return tuple(hints)


def _load_style_bindings(
    db_session: Session, *, tenant_id: str, asset_ids: list[str]
) -> dict[str, tuple[str, ...]]:
    """asset_id → 适用风格模板 id 列表（按 priority 排序）。空 = 通用资产。"""
    if not asset_ids:
        return {}
    rows = db_session.scalars(
        select(DesignAssetStyleBinding)
        .where(
            DesignAssetStyleBinding.tenant_id == tenant_id,
            DesignAssetStyleBinding.design_asset_id.in_(asset_ids),
            DesignAssetStyleBinding.deleted_at.is_(None),
        )
        .order_by(DesignAssetStyleBinding.priority, DesignAssetStyleBinding.created_at)
    ).all()
    mapping: dict[str, list[str]] = {}
    for row in rows:
        mapping.setdefault(row.design_asset_id, []).append(row.style_template_id)
    return {key: tuple(value) for key, value in mapping.items()}


def load_ready_design_assets(
    db_session: Session, *, tenant_id: str
) -> list[ReadyDesignAsset]:
    catalog = DesignAssetCatalogService(db_session)
    assets = catalog.list_active_design_assets(tenant_id=tenant_id)
    style_bindings = _load_style_bindings(
        db_session, tenant_id=tenant_id, asset_ids=[a.id for a in assets]
    )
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
                # 兼容字段 render_lod 与 preview_lod 同源，避免把 canonical 签给 C 端
                render_lod=_ready_lod(preview1),
                preview_lod2=_ready_lod(preview2) if preview2 else None,
                plan_2d=_ready_lod(plan_2d) if plan_2d else None,
                derivation_job_id=canonical.derivation_job_id,
                style_template_ids=style_bindings.get(asset.id, ()),
            )
        )
    ready.sort(key=lambda a: (a.code, a.id))
    return ready
