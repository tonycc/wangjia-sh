"""户型方案家具 → 设计资产绑定（RENDER-DOC，2026-10-11 新写）。

按标准类别为每件家具挑一个已上架、完整性合格、带 ai_control 网格的设计资产，
让控制图里的家具有真实体积；外观参考图只用新版派生器产出的（见 FREEZE_APPEARANCE_REFS）。
挑不到时不绑定，渲染退回地面足迹。

效果图结果页的视角缩略图（`select_preview_models`）按所选风格用同一套规则挑选，只把网格换成
小程序轻量预览 `preview_lod2`，与该风格出图时绑定的资产一致（户型编辑器不加载真实模型）。

挑选顺序（确定性）：
1. 绑定了当前风格的资产优先，其次通用资产（未绑定任何风格），只绑定其他风格的不选；
2. 声明适用房型且包含当前房型的优先；
3. 与家具宽、深、高的相对误差之和最小（网格按三轴缩放到家具尺寸，误差越小变形越小）；
4. 资产 code 字典序兜底。
排序前先做比例校验：网格分轴缩放到家具尺寸后变形过大的资产不参与（例如 87mm 厚的电视机
被当成电视柜、5m 高的沙发整套场景），外形敏感的家具（沙发、床、椅子等）限得更严。
本类别没有合格资产时按 FALLBACK_CATEGORIES 借用外形相近类别的网格（例如边几借茶几）；
厨房台面件与冰箱不绑定，控制图画长方体体量；
仍然没有就不绑定，退回地面足迹。
同一房间内同类别、同尺寸的家具得到同一资产（例如一对床头柜）。
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.design_assets import constants as C
from app.domains.design_assets.active_artifacts import (
    APPEARANCE_REF_DEFAULT_VARIANT,
    PURPOSE_APPEARANCE_REF,
    resolve_asset_binding_snapshot,
)
from app.domains.design_assets.converter_version import has_orientation_fix
from app.domains.design_assets.integrity import design_asset_integrity_issue
from app.domains.design_assets.models import DesignAsset, DesignAssetStyleBinding
from app.domains.plan_furniture.constants import ASSET_PRESET_PREFIX
from app.domains.plan_furniture.service import resolve_replace_categories
from app.domains.rendering.layout_model import FurnitureItem, FurnitureLayout
from app.domains.rendering.semantic_map import BOX_VOLUME_CATEGORIES
from app.domains.scenes.document_layout import same_furniture_name
from app.domains.scenes.plan_scene_builder import SlotBinding
from app.domains.scenes.schemas_v2 import ArtifactRefSnapshotV1

# 冻结进 SceneSpec 的产物：控制网格必需；外观图只取正面一张（worker 按 slot 取第一张）。
# 外观图只采用三角朝向修正后（模型派生 fbx-obj-derivation-v6 起）产出的版本：2026-10-11 首轮
# 真实出图发现旧版外观图约一半三角反绕成黑色，呈碎片状黑白花纹，模型会照抄成花布沙发/花床品。
# 资产按新版重新派生后自动启用，旧版本仍只冻结控制网格。
FREEZE_APPEARANCE_REFS = True

# 本类别没有可用资产时借用外形相近的类别（只借网格体积，名称与语义色不变）。
# 厨房台面件与冰箱不绑定资产，由控制图画长方体体量（见 semantic_map.BOX_VOLUME_CATEGORIES）。
FALLBACK_CATEGORIES: dict[str, str] = {
    "sideboard": "storage_cabinet",
    "side_table": "coffee_table",
}
_GEOMETRY_KEY = ("ai_control", "default")
PREVIEW_GEOMETRY_KEY = ("preview_lod2", "default")

# 比例校验：家具尺寸 / 资产尺寸 的每轴缩放比例。箱体类拉伸后仍像箱体，放宽；
# 其余类别（沙发、床、椅、茶几、洁具等）外形敏感，缩放和宽深两轴的比例差都要小。
BOXY_CATEGORIES = frozenset(
    {
        "wardrobe",
        "kitchen_cabinet",
        "storage_cabinet",
        "shoe_cabinet",
        "bookshelf",
        "sideboard",
        "tv_stand",
        "dresser",
        "desk",
    }
)
_BOXY_SCALE = (1 / 3, 3.0)
_SHAPED_SCALE = (0.6, 1 / 0.6)
_BOXY_MAX_DISTORTION = 3.0
_SHAPED_MAX_DISTORTION = 1.5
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


def asset_fits_item(asset: DesignAsset, item: FurnitureItem, *, boxy: bool) -> bool:
    """资产网格分轴缩放到家具尺寸后是否仍保持外形（见 BOXY_CATEGORIES 上方说明）。"""
    pairs = [(item.width_mm, asset.width_mm), (item.depth_mm, asset.depth_mm)]
    if item.height_mm and item.height_mm > 0:
        pairs.append((item.height_mm, asset.height_mm))
    scales = []
    for target, source in pairs:
        size = float(source or 0)
        if not math.isfinite(size) or size <= 0 or target <= 0:
            return False
        scales.append(float(target) / size)
    low, high = _BOXY_SCALE if boxy else _SHAPED_SCALE
    if any(scale < low or scale > high for scale in scales):
        return False
    # 宽深两轴缩放差决定俯视外形是否被拉变形（扶手椅拉成三人沙发）；高度只受上面的范围约束，
    # 编辑器高度口径与模型不一（床头板、靠背是否计入）。
    distortion = _BOXY_MAX_DISTORTION if boxy else _SHAPED_MAX_DISTORTION
    return max(scales[:2]) / min(scales[:2]) <= distortion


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


@dataclass(frozen=True)
class PreviewItem:
    """编辑器 3D 预览请求的一件家具：key 由小程序给定，原样回传。"""

    key: str
    required_category: str | None
    width_mm: float
    depth_mm: float
    height_mm: float
    room_type_code: str | None = None
    asset_id: str | None = None


class _Candidate:
    def __init__(self, asset: DesignAsset, binding: SlotBinding, style_rank: int) -> None:
        self.asset = asset
        self.binding = binding
        self.style_rank = style_rank


def _candidates(
    db_session: Session,
    *,
    tenant_id: str,
    style_template_id: str | None,
    categories: Iterable[str],
    with_appearance: bool,
    geometry_key: tuple[str, str] = _GEOMETRY_KEY,
    require_orientation_fix: bool = False,
) -> dict[str, list[_Candidate]]:
    """style_template_id 为 None 时只取未绑定任何风格的通用资产。"""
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
        if bound_styles and (style_template_id is None or style_template_id not in bound_styles):
            continue
        if design_asset_integrity_issue(db_session, asset) is not None:
            continue
        snapshot = resolve_asset_binding_snapshot(db_session, asset)
        geometry = snapshot.artifacts.get(geometry_key)
        if not snapshot.resolved or geometry is None or snapshot.design_asset_version_id is None:
            continue
        # 派生器 v6 之前的网格三角绕序不一致，小程序单面材质下会出现破洞。
        if require_orientation_fix and not has_orientation_fix(
            db_session, geometry.derivation_job_id
        ):
            continue
        artifacts = [_snapshot(asset, geometry)]
        appearance = snapshot.artifacts.get(_APPEARANCE_KEY) if with_appearance else None
        if appearance is not None and has_orientation_fix(
            db_session, appearance.derivation_job_id
        ):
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


def resolve_mismatched_presets(
    db_session: Session, *, tenant_id: str, furniture: Iterable[tuple[str, str | None]]
) -> frozenset[tuple[str, str]]:
    """找出 asset:<id> 与家具类别不符的 (类别, presetId)，例如茶几指定了落地灯。

    这类资产若照常绑定，控制图画的是落地灯，Prompt 写的却是茶几。
    """
    pairs = {
        (category_id, preset_id)
        for category_id, preset_id in furniture
        if preset_id and preset_id.startswith(ASSET_PRESET_PREFIX)
    }
    if not pairs:
        return frozenset()
    asset_categories = {
        f"{ASSET_PRESET_PREFIX}{asset_id}": category
        for asset_id, category in db_session.execute(
            select(DesignAsset.id, DesignAsset.semantic_category).where(
                DesignAsset.tenant_id == tenant_id,
                DesignAsset.deleted_at.is_(None),
                DesignAsset.id.in_(
                    sorted({preset[len(ASSET_PRESET_PREFIX) :] for _, preset in pairs})
                ),
            )
        )
    }
    targets = resolve_replace_categories(
        db_session, tenant_id=tenant_id, asset_categories=asset_categories.values()
    )
    return frozenset(
        (category_id, preset_id)
        for category_id, preset_id in pairs
        if preset_id in asset_categories
        and not same_furniture_name(category_id, targets.get(asset_categories[preset_id], ""))
    )


def _resolve_explicit_asset(
    db_session: Session,
    *,
    tenant_id: str,
    asset_id: str,
    item: FurnitureItem | PreviewItem,
    with_appearance: bool,
    geometry_key: tuple[str, str],
    require_orientation_fix: bool = False,
) -> tuple[DesignAsset, SlotBinding] | None:
    """按显式指定或关联的 design_asset_id 钉定 3D 资产；不满足时返回 None 回退。"""
    asset = db_session.scalar(
        select(DesignAsset).where(
            DesignAsset.id == asset_id,
            DesignAsset.tenant_id == tenant_id,
            DesignAsset.deleted_at.is_(None),
            DesignAsset.status == C.ASSET_STATUS_ACTIVE,
        )
    )
    if asset is None or design_asset_integrity_issue(db_session, asset) is not None:
        return None
    category = item.required_category or asset.semantic_category
    boxy = category in BOXY_CATEGORIES
    if not asset_fits_item(asset, item, boxy=boxy):
        return None
    snapshot = resolve_asset_binding_snapshot(db_session, asset)
    geometry = snapshot.artifacts.get(geometry_key)
    if not snapshot.resolved or geometry is None or snapshot.design_asset_version_id is None:
        return None
    if require_orientation_fix and not has_orientation_fix(
        db_session, geometry.derivation_job_id
    ):
        return None
    artifacts = [_snapshot(asset, geometry)]
    appearance = snapshot.artifacts.get(_APPEARANCE_KEY) if with_appearance else None
    if appearance is not None and has_orientation_fix(
        db_session, appearance.derivation_job_id
    ):
        artifacts.append(_snapshot(asset, appearance))
    binding = SlotBinding(
        asset_id=asset.id,
        design_asset_version_id=snapshot.design_asset_version_id,
        default_orientation_deg=float(asset.default_orientation_deg or 0.0),
        artifacts=tuple(artifacts),
    )
    return asset, binding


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
        categories=_category_codes(item.required_category for item in layout.items),
        with_appearance=with_appearance,
    )
    bindings: dict[str, SlotBinding] = {}
    for item in layout.items:
        if item.asset_id:
            explicit = _resolve_explicit_asset(
                db_session,
                tenant_id=tenant_id,
                asset_id=item.asset_id,
                item=item,
                with_appearance=with_appearance,
                geometry_key=_GEOMETRY_KEY,
            )
            if explicit is not None:
                bindings[item.slot_id] = explicit[1]
                continue
        best = _pick(pool, item, room_type_code)
        if best is not None:
            bindings[item.slot_id] = best.binding
    return bindings


def _category_codes(categories: Iterable[str | None]) -> list[str]:
    return [
        code
        for category in categories if category
        for code in (category, FALLBACK_CATEGORIES.get(category))
        if code
    ]


def _pick(
    pool: dict[str, list[_Candidate]],
    item: FurnitureItem | PreviewItem,
    room_type_code: str | None,
) -> _Candidate | None:
    category = item.required_category or ""
    if category in BOX_VOLUME_CATEGORIES:
        return None
    for code, borrowed in ((category, False), (FALLBACK_CATEGORIES.get(category), True)):
        if not code:
            continue
        # 借来的网格只提供体积，按箱体标准校验。
        boxy = borrowed or code in BOXY_CATEGORIES
        options = [c for c in pool.get(code, []) if asset_fits_item(c.asset, item, boxy=boxy)]
        if options:
            return min(options, key=lambda c: _rank(c, item, room_type_code))
    return None


def select_preview_models(
    db_session: Session,
    *,
    tenant_id: str,
    style_template_id: str,
    items: Sequence[PreviewItem],
) -> dict[str, tuple[DesignAsset, ArtifactRefSnapshotV1]]:
    """返回 key → (资产, preview_lod2 产物)，规则同 bind_layout_assets。

    绑定所选风格的资产优先，其次通用资产，只绑定其他风格的不选。
    挑不到的家具不出现在结果里，小程序保留参数化模型。
    """
    pool = _candidates(
        db_session,
        tenant_id=tenant_id,
        style_template_id=style_template_id,
        categories=_category_codes(item.required_category for item in items),
        with_appearance=False,
        geometry_key=PREVIEW_GEOMETRY_KEY,
        require_orientation_fix=True,
    )
    result: dict[str, tuple[DesignAsset, ArtifactRefSnapshotV1]] = {}
    for item in items:
        if item.asset_id:
            explicit = _resolve_explicit_asset(
                db_session,
                tenant_id=tenant_id,
                asset_id=item.asset_id,
                item=item,
                with_appearance=False,
                geometry_key=PREVIEW_GEOMETRY_KEY,
                require_orientation_fix=True,
            )
            if explicit is not None:
                result[item.key] = (explicit[0], explicit[1].artifacts[0])
                continue
        best = _pick(pool, item, item.room_type_code)
        if best is not None:
            result[item.key] = (best.asset, best.binding.artifacts[0])
    return result


def _rank(
    candidate: _Candidate, item: FurnitureItem | PreviewItem, room_type_code: str | None
) -> tuple:
    rooms = candidate.asset.applicable_room_type_codes_json or []
    error = _size_error(candidate.asset, item)
    return (
        candidate.style_rank,
        0 if room_type_code in rooms else 1,
        round(error, 6) if math.isfinite(error) else math.inf,
        candidate.asset.code,
    )


__all__ = [
    "BOXY_CATEGORIES",
    "FREEZE_APPEARANCE_REFS",
    "PREVIEW_GEOMETRY_KEY",
    "PreviewItem",
    "asset_fits_item",
    "bind_layout_assets",
    "resolve_mismatched_presets",
    "select_preview_models",
]
