"""租户内 production-ready 家具/PBR 解析（COMPILER-001）。

纯函数匹配；DB 读取由 catalog 适配层完成。不回退 draft seed / 硬编码 COS。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.domains.scene_compiler.schemas import (
    ASSET_MATCH_RULES_VERSION,
    CompileIssue,
    CompileIssueCode,
    CompileIssueSeverity,
    DesignAssetBinding,
    LodBinding,
    PbrMaterialBinding,
)
from app.domains.scenes.schemas import FurnitureInstance, SceneSpecV1

# 版本化语义别名：左为 StyleKit/布局类别，右为 DesignAsset.semantic_category 候选
SEMANTIC_CATEGORY_ALIASES_V1: dict[str, tuple[str, ...]] = {
    "sofa": ("sofa",),
    "coffee_table": ("coffee_table", "table"),
    "table": ("table", "coffee_table"),
    "tv_stand": ("tv_stand",),
    "bed": ("bed",),
    "nightstand": ("nightstand",),
    "wardrobe": ("wardrobe", "closet"),
    "closet": ("closet", "wardrobe"),
    "dining": ("dining", "table"),
    "sideboard": ("sideboard",),
    "vanity": ("vanity",),
    "lighting": ("lighting", "lamp"),
    "lamp": ("lamp", "lighting"),
    "bathroom": ("bathroom", "toilet"),
    "toilet": ("toilet", "bathroom"),
}

NAME_HINTS_V1: tuple[tuple[str, str], ...] = (
    ("沙发", "sofa"),
    ("茶几", "coffee_table"),
    ("餐桌", "dining"),
    ("床头柜", "nightstand"),
    ("双人床", "bed"),
    ("床", "bed"),
    ("衣柜", "closet"),
    ("电视柜", "tv_stand"),
    ("马桶", "toilet"),
    ("灯", "lighting"),
    ("浴室柜", "vanity"),
    ("餐边柜", "sideboard"),
)


@dataclass(frozen=True)
class ReadyLod:
    id: str
    purpose: str
    uri: str
    content_hash: str
    content_version: str
    format: str
    byte_size: int = 0
    license_id: str = ""
    quality_version: str = ""


@dataclass(frozen=True)
class ReadyDesignAsset:
    id: str
    code: str
    content_version: str
    semantic_category: str
    width_mm: float
    depth_mm: float
    height_mm: float
    default_orientation_deg: float
    preview_lod: ReadyLod
    render_lod: ReadyLod
    canonical_frame_version: int | None = None
    source_to_canonical_matrix: tuple[float, ...] | None = None
    canonical_bounds: dict[str, Any] | None = None
    canonical_forward_axis: str | None = None


@dataclass(frozen=True)
class ReadyPbrMaterial:
    id: str
    code: str
    content_version: str
    texture_set_hash: str
    semantic_category: str
    semantic_tags: tuple[str, ...]
    base_color_uri: str | None = None
    normal_uri: str | None = None
    roughness_uri: str | None = None
    metallic_uri: str | None = None
    ao_uri: str | None = None
    physical_width_mm: float | None = None
    physical_height_mm: float | None = None
    render_params: dict[str, Any] | None = None


# StyleKit role ↔ 布局 role：secondary 覆盖 central
_STYLEKIT_ROLE_GROUPS: dict[str, frozenset[str]] = {
    "primary": frozenset({"primary"}),
    "secondary": frozenset({"secondary", "central"}),
    "central": frozenset({"central", "secondary"}),
}


def _stylekit_role_matches(rule_role: str, item_role: str) -> bool:
    if not rule_role:
        return True
    if rule_role == item_role:
        return True
    group = _STYLEKIT_ROLE_GROUPS.get(rule_role)
    return bool(group and item_role in group)


def _lod_binding(lod: ReadyLod) -> LodBinding:
    return LodBinding(
        lod_id=lod.id,
        purpose=lod.purpose,
        uri=lod.uri,
        content_hash=lod.content_hash,
        content_version=lod.content_version,
        format=lod.format,
        byte_size=lod.byte_size,
        license_id=lod.license_id,
        quality_version=lod.quality_version,
    )


def _unresolved_furniture(
    slot_id: str,
    reason: CompileIssueCode,
) -> DesignAssetBinding:
    return DesignAssetBinding(
        status="unresolved",
        slot_id=slot_id,
        reason_code=reason.value,
        match_rule_version=ASSET_MATCH_RULES_VERSION,
    )


def _size_error(asset: ReadyDesignAsset, item: FurnitureInstance) -> float:
    return (
        abs(asset.width_mm - item.width_mm)
        + abs(asset.depth_mm - item.depth_mm)
        + abs(asset.height_mm - item.height_mm)
    )


def _categories_for_instance(
    item: FurnitureInstance,
    *,
    style_kit: dict[str, Any] | None,
    room_type: str,
) -> list[str]:
    categories: list[str] = []
    if style_kit:
        sets = (style_kit.get("furniture_sets_by_room") or {})
        # living_room / bedroom 等
        room_key = "living_room" if "living" in room_type or "厅" in room_type else None
        if room_key is None and ("bed" in room_type or "卧" in room_type):
            room_key = "bedroom"
        rules = sets.get(room_key) if room_key else None
        if isinstance(rules, list):
            for rule in rules:
                if not isinstance(rule, dict):
                    continue
                cat = str(rule.get("semantic_category") or "")
                role = str(rule.get("role") or "")
                # 禁止 role==primary 全局旁路：仅当规则角色匹配当前实例
                if cat and _stylekit_role_matches(role, item.role or ""):
                    categories.append(cat)
    # 名称推导优先于 StyleKit（插入列表前端），避免宽泛规则抢占精确类别
    name_categories: list[str] = []
    for needle, cat in NAME_HINTS_V1:
        if needle in item.name:
            name_categories.append(cat)
    categories = [*name_categories, *categories]
    if item.role:
        categories.append(item.role)
    # 展开别名
    expanded: list[str] = []
    for cat in categories:
        aliases = SEMANTIC_CATEGORY_ALIASES_V1.get(cat, (cat,))
        expanded.extend(aliases)
    # 稳定去重
    seen: set[str] = set()
    ordered: list[str] = []
    for cat in expanded:
        if cat and cat not in seen:
            seen.add(cat)
            ordered.append(cat)
    return ordered


def resolve_furniture_bindings(
    spec: SceneSpecV1,
    *,
    ready_assets: list[ReadyDesignAsset],
    style_kit: dict[str, Any] | None,
) -> tuple[list[DesignAssetBinding], list[CompileIssue]]:
    by_id = {asset.id: asset for asset in ready_assets}
    issues: list[CompileIssue] = []
    bindings: list[DesignAssetBinding] = []
    target = next(r for r in spec.structure.rooms if r.is_target)
    room_type = target.room_type or target.name or ""

    for item in sorted(spec.design.furniture_instances, key=lambda x: x.slot_id):
        if item.asset_id:
            asset = by_id.get(item.asset_id)
            if asset is None:
                bindings.append(
                    _unresolved_furniture(item.slot_id, CompileIssueCode.ASSET_NOT_READY)
                )
                issues.append(
                    CompileIssue(
                        code=CompileIssueCode.ASSET_NOT_READY.value,
                        severity=CompileIssueSeverity.WARNING,
                        message=(
                            f"exact asset_id {item.asset_id!r} unavailable; "
                            "no rebinding allowed"
                        ),
                        subject_id=item.slot_id,
                    )
                )
                continue
            bindings.append(
                DesignAssetBinding(
                    status="resolved",
                    slot_id=item.slot_id,
                    design_asset_id=asset.id,
                    design_asset_code=asset.code,
                    content_version=asset.content_version,
                    semantic_category=asset.semantic_category,
                    width_mm=asset.width_mm,
                    depth_mm=asset.depth_mm,
                    height_mm=asset.height_mm,
                    default_orientation_deg=asset.default_orientation_deg,
                    preview_lod=_lod_binding(asset.preview_lod),
                    render_lod=_lod_binding(asset.render_lod),
                )
            )
            continue

        categories = _categories_for_instance(
            item, style_kit=style_kit, room_type=room_type
        )
        candidates = [
            asset
            for asset in ready_assets
            if asset.semantic_category in categories
        ]
        if not candidates:
            bindings.append(
                _unresolved_furniture(item.slot_id, CompileIssueCode.ASSET_NO_CANDIDATE)
            )
            issues.append(
                CompileIssue(
                    code=CompileIssueCode.FURNITURE_UNRESOLVED.value,
                    severity=CompileIssueSeverity.WARNING,
                    message=f"no production-ready candidate for {item.slot_id}",
                    subject_id=item.slot_id,
                )
            )
            continue
        category_rank = {
            category: index for index, category in enumerate(categories)
        }
        candidates.sort(
            key=lambda asset: (
                category_rank.get(asset.semantic_category, len(categories)),
                _size_error(asset, item),
                asset.code,
                asset.id,
            )
        )
        chosen = candidates[0]
        bindings.append(
            DesignAssetBinding(
                status="resolved",
                slot_id=item.slot_id,
                design_asset_id=chosen.id,
                design_asset_code=chosen.code,
                content_version=chosen.content_version,
                semantic_category=chosen.semantic_category,
                width_mm=chosen.width_mm,
                depth_mm=chosen.depth_mm,
                height_mm=chosen.height_mm,
                default_orientation_deg=chosen.default_orientation_deg,
                preview_lod=_lod_binding(chosen.preview_lod),
                render_lod=_lod_binding(chosen.render_lod),
            )
        )

    return bindings, issues


def resolve_material_bindings(
    style_kit: dict[str, Any] | None,
    *,
    ready_materials: list[ReadyPbrMaterial],
) -> tuple[list[PbrMaterialBinding], list[CompileIssue]]:
    issues: list[CompileIssue] = []
    bindings: list[PbrMaterialBinding] = []
    slots = ("floor", "wall", "ceiling")
    selectors = (style_kit or {}).get("material_slots") or {}
    for slot in slots:
        selector = selectors.get(slot) if isinstance(selectors, dict) else None
        tags: list[str] = []
        category = ""
        if isinstance(selector, dict):
            category = str(selector.get("semantic_category") or "")
            tags = [str(t) for t in (selector.get("tags") or []) if t]
        candidates = []
        for material in ready_materials:
            # 独立 semantic_category 硬过滤；风格 tags 不得绕过类别
            if category and material.semantic_category != category:
                continue
            tag_score = sum(1 for tag in tags if tag in material.semantic_tags)
            if not category and tag_score <= 0:
                continue
            candidates.append((tag_score, material.code, material.id, material))
        if not candidates:
            bindings.append(
                PbrMaterialBinding(
                    status="unresolved",
                    slot=slot,
                    reason_code=CompileIssueCode.PBR_UNRESOLVED.value,
                )
            )
            issues.append(
                CompileIssue(
                    code=CompileIssueCode.PBR_UNRESOLVED.value,
                    severity=CompileIssueSeverity.WARNING,
                    message=f"no production-ready PBR for slot {slot}",
                    subject_id=slot,
                )
            )
            continue
        candidates.sort(key=lambda row: (-row[0], row[1], row[2]))
        chosen = candidates[0][3]
        bindings.append(
            PbrMaterialBinding(
                status="resolved",
                slot=slot,
                pbr_material_asset_id=chosen.id,
                code=chosen.code,
                content_version=chosen.content_version,
                texture_set_hash=chosen.texture_set_hash,
                base_color_uri=chosen.base_color_uri,
                normal_uri=chosen.normal_uri,
                roughness_uri=chosen.roughness_uri,
                metallic_uri=chosen.metallic_uri,
                ao_uri=chosen.ao_uri,
                physical_width_mm=chosen.physical_width_mm,
                physical_height_mm=chosen.physical_height_mm,
                render_params=(
                    dict(chosen.render_params) if chosen.render_params is not None else None
                ),
            )
        )
    return bindings, issues
