"""户型方案家具 → 设计资产绑定（RENDER-DOC，2026-10-11 新写）。

按标准类别为每件家具挑一个已上架、完整性合格、带 ai_control 网格的设计资产，
让控制图里的家具有真实体积（外观参考图按 FREEZE_APPEARANCE_REFS 开关）。挑不到时不绑定，
渲染退回地面足迹。

挑选顺序（确定性）：
1. 绑定了当前风格的资产优先，其次通用资产（未绑定任何风格），只绑定其他风格的不选；
2. 声明适用房型且包含当前房型的优先；
3. 与家具宽、深、高的相对误差之和最小（网格按三轴缩放到家具尺寸，误差越小变形越小）；
4. 资产 code 字典序兜底。
本类别没有资产时按 FALLBACK_CATEGORIES 借用外形相近类别的网格（例如水槽借橱柜）。
同一房间内同类别、同尺寸的家具得到同一资产（例如一对床头柜）。
"""

from __future__ import annotations

import math
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.design_assets import constants as C
from app.domains.design_assets.active_artifacts import (
    APPEARANCE_REF_DEFAULT_VARIANT,
    PURPOSE_APPEARANCE_REF,
    resolve_asset_binding_snapshot,
)
from app.domains.design_assets.integrity import design_asset_integrity_issue
from app.domains.design_assets.models import DesignAsset, DesignAssetStyleBinding
from app.domains.rendering.layout_model import FurnitureItem, FurnitureLayout
from app.domains.scenes.plan_scene_builder import SlotBinding
from app.domains.scenes.schemas_v2 import ArtifactRefSnapshotV1

# 冻结进 SceneSpec 的产物：控制网格必需；外观图只取正面一张（worker 按 slot 取第一张）。
# 2026-10-11 首轮真实出图发现现有资产的外观图贴图错乱（碎片状黑白花纹、淋浴只拍到玻璃边），
# 模型会照抄成花布沙发/花床品，因此默认只冻结控制网格；资产外观图修复后再开启。
FREEZE_APPEARANCE_REFS = False

# 本类别没有可用资产时借用外形相近的类别（只借网格体积，名称与语义色不变）。
# 首轮出图中没有体积的水槽/灶台被画成地面上的水池和炉架，冰箱被漏画。
FALLBACK_CATEGORIES: dict[str, str] = {
    "kitchen_sink": "kitchen_cabinet",
    "cooktop": "kitchen_cabinet",
    "refrigerator": "storage_cabinet",
    "sideboard": "storage_cabinet",
    "side_table": "coffee_table",
}
_GEOMETRY_KEY = ("ai_control", "default")
_APPEARANCE_KEY = (PURPOSE_APPEARANCE_REF, APPEARANCE_REF_DEFAULT_VARIANT)


def _size_error(asset: DesignAsset, item: FurnitureItem) -> float:
    def rel(a: float | None, b: float) -> float:
        return abs(float(a or 0) - b) / max(b, 1.0)

    # 网格按面宽/进深/高分轴缩放到家具尺寸，比例越接近变形越小；不考虑宽深互换。
    return (
        rel(asset.width_mm, item.width_mm)
        + rel(asset.depth_mm, item.depth_mm)
        + rel(asset.height_mm, item.height_mm)
    )


def _snapshot(asset: DesignAsset, artifact) -> ArtifactRefSnapshotV1:
    return ArtifactRefSnapshotV1(
        asset_id=asset.id,
        design_asset_version_id=artifact.design_asset_version_id,
        purpose=artifact.purpose,
        content_hash=artifact.content_hash,
        object_path=artifact.object_path,
        mime_type=artifact.mime_type,
        byte_size=artifact.byte_size,
        derivation_job_id=artifact.derivation_job_id,
        derivation_profile_hash=artifact.profile_hash,
    )


class _Candidate:
    def __init__(self, asset: DesignAsset, binding: SlotBinding, style_rank: int) -> None:
        self.asset = asset
        self.binding = binding
        self.style_rank = style_rank


def _candidates(
    db_session: Session,
    *,
    tenant_id: str,
    style_template_id: str,
    categories: Iterable[str],
    with_appearance: bool,
) -> dict[str, list[_Candidate]]:
    categories = sorted(set(categories))
    if not categories:
        return {}
    assets = db_session.scalars(
        select(DesignAsset).where(
            DesignAsset.tenant_id == tenant_id,
            DesignAsset.deleted_at.is_(None),
            DesignAsset.status == C.ASSET_STATUS_ACTIVE,
            DesignAsset.semantic_category.in_(categories),
        )
    ).all()
    styles: dict[str, set[str]] = {}
    if assets:
        for row in db_session.scalars(
            select(DesignAssetStyleBinding).where(
                DesignAssetStyleBinding.tenant_id == tenant_id,
                DesignAssetStyleBinding.deleted_at.is_(None),
                DesignAssetStyleBinding.design_asset_id.in_([a.id for a in assets]),
            )
        ):
            styles.setdefault(row.design_asset_id, set()).add(row.style_template_id)
    result: dict[str, list[_Candidate]] = {}
    for asset in assets:
        bound_styles = styles.get(asset.id, set())
        if bound_styles and style_template_id not in bound_styles:
            continue
        if design_asset_integrity_issue(db_session, asset) is not None:
            continue
        snapshot = resolve_asset_binding_snapshot(db_session, asset)
        geometry = snapshot.artifacts.get(_GEOMETRY_KEY)
        if not snapshot.resolved or geometry is None or snapshot.design_asset_version_id is None:
            continue
        artifacts = [_snapshot(asset, geometry)]
        appearance = snapshot.artifacts.get(_APPEARANCE_KEY) if with_appearance else None
        if appearance is not None:
            artifacts.append(_snapshot(asset, appearance))
        binding = SlotBinding(
            asset_id=asset.id,
            design_asset_version_id=snapshot.design_asset_version_id,
            default_orientation_deg=float(asset.default_orientation_deg or 0.0),
            artifacts=tuple(artifacts),
        )
        result.setdefault(asset.semantic_category, []).append(
            _Candidate(asset, binding, 0 if bound_styles else 1)
        )
    return result


def bind_layout_assets(
    db_session: Session,
    *,
    tenant_id: str,
    style_template_id: str,
    room_type_code: str,
    layout: FurnitureLayout,
    with_appearance: bool = FREEZE_APPEARANCE_REFS,
) -> dict[str, SlotBinding]:
    """返回 slot_id → 绑定；没有合适资产的家具不出现在结果里（走足迹）。"""
    pool = _candidates(
        db_session,
        tenant_id=tenant_id,
        style_template_id=style_template_id,
        categories=(
            code
            for item in layout.items if item.required_category
            for code in (item.required_category, FALLBACK_CATEGORIES.get(item.required_category))
            if code
        ),
        with_appearance=with_appearance,
    )
    bindings: dict[str, SlotBinding] = {}
    for item in layout.items:
        category = item.required_category or ""
        options = pool.get(category) or pool.get(FALLBACK_CATEGORIES.get(category, ""), [])
        if options:
            best = min(options, key=lambda c, item=item: _rank(c, item, room_type_code))
            bindings[item.slot_id] = best.binding
    return bindings


def _rank(candidate: _Candidate, item: FurnitureItem, room_type_code: str) -> tuple:
    rooms = candidate.asset.applicable_room_type_codes_json or []
    error = _size_error(candidate.asset, item)
    return (
        candidate.style_rank,
        0 if room_type_code in rooms else 1,
        round(error, 6) if math.isfinite(error) else math.inf,
        candidate.asset.code,
    )


__all__ = ["bind_layout_assets"]
