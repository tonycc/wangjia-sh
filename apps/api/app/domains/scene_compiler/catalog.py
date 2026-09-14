"""从 DesignAssetCatalogService 装载 production-ready 资产供纯 compiler 使用。

ASSET-ROOT-001 单表根治：直读 `design_asset_artifacts`（经
`design_assets.active_artifacts` 消歧），不再经 `design_asset_lods` 投影。
"""

from __future__ import annotations

from copy import deepcopy

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.design_assets.active_artifacts import (
    PURPOSE_CANONICAL,
    PURPOSE_PLAN_2D,
    PURPOSE_PREVIEW_LOD1,
    PURPOSE_PREVIEW_LOD2,
    resolve_active_artifacts,
)
from app.domains.design_assets.category_registry import (
    CATEGORY_CODES,
    LEGACY_RAW_CATEGORY_COMPATIBILITY,
    normalize_registry_category,
)
from app.domains.design_assets.models import (
    DesignAssetArtifact,
    DesignAssetStyleBinding,
    DesignAssetVersion,
)
from app.domains.design_assets.semantic_categories import _rows
from app.domains.design_assets.service import DesignAssetCatalogService
from app.domains.rendering.placement_sources import (
    InstallationSource,
    read_model_installation_source,
)
from app.domains.scene_compiler.assets import (
    NAME_HINTS_V1,
    ReadyDesignAsset,
    ReadyLod,
)


def load_semantic_category_map(
    db_session: Session, *, tenant_id: str
) -> dict[str, tuple[str, ...]]:
    """标准类别 → 可匹配的资产 raw category（含一步自定义映射）。

    标准类别只匹配自身；自定义类别通过 ``layout_category`` 一步桥接。别名只作为
    输入 key，不扩展候选集合，因此不会让餐桌、茶几等跨类别回退。
    """
    mapping: dict[str, list[str]] = {code: [code] for code in CATEGORY_CODES}
    for target, legacy_codes in LEGACY_RAW_CATEGORY_COMPATIBILITY.items():
        mapping[target].extend(code for code in legacy_codes if code not in mapping[target])
    for code in CATEGORY_CODES:
        # aliases are normalization keys only; the candidate remains canonical code
        from app.domains.design_assets.category_registry import registry_category

        definition = registry_category(code)
        for alias in definition.aliases if definition else ():
            mapping[alias] = [code]
    for row in _rows(db_session, tenant_id, enabled_only=True):
        row_code = row.code.strip().lower()
        target = normalize_registry_category(row.layout_category or row_code)
        if target is None or row_code in CATEGORY_CODES:
            target = row_code if row_code in CATEGORY_CODES else None
        if target is not None:
            bucket = mapping.setdefault(target, [])
            if row_code not in bucket:
                bucket.append(row_code)
        # 旧 StyleKit/录入输入的别名仍可归一化，但不把别名当作候选 raw code。
        for alias in row.aliases_json or []:
            normalized_alias = str(alias).strip().lower()
            alias_target = normalize_registry_category(normalized_alias) or target
            if alias_target is not None:
                mapping[normalized_alias] = [alias_target]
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
    db_session: Session, *, tenant_id: str, asset_ids: set[str] | None = None,
) -> list[ReadyDesignAsset]:
    catalog = DesignAssetCatalogService(db_session)
    assets = catalog.list_active_design_assets(tenant_id=tenant_id, asset_ids=asset_ids)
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
        version_id = canonical.design_asset_version_id
        version = db_session.get(DesignAssetVersion, version_id)
        version_matches = (
            version is not None
            and version.tenant_id == tenant_id
            and version.design_asset_id == asset.id
            and version.deleted_at is None
            and preview1.design_asset_version_id == version_id
            and (asset.active_version_id is None or asset.active_version_id == version_id)
        )
        installation_source = (
            read_model_installation_source(version.anchor_json, version_id=version_id)
            if version_matches
            else InstallationSource(
                "invalid", None, None, version_id, "installation_version_mismatch",
            )
        )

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
                applicable_room_type_codes=tuple(
                    str(code) for code in (asset.applicable_room_type_codes_json or [])
                ),
                installation_source=installation_source,
                dining_metadata=(
                    deepcopy(version.anchor_json.get("dining_v1"))
                    if version_matches and isinstance(version.anchor_json, dict)
                    and isinstance(version.anchor_json.get("dining_v1"), dict)
                    else None
                ),
                dining_version_id=version_id if version_matches else None,
                sofa_metadata=(
                    deepcopy(version.anchor_json.get("sofa_v1"))
                    if version_matches and isinstance(version.anchor_json, dict)
                    else None
                ),
            )
        )
    ready.sort(key=lambda a: (a.code, a.id))
    return ready
