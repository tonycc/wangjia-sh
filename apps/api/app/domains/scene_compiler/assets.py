"""租户内 production-ready 家具模型解析（COMPILER-001）。

纯函数匹配；DB 读取由 catalog 适配层完成。不回退 draft seed / 硬编码 COS。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.domains.design_assets.category_registry import (
    legacy_raw_category_codes,
    normalize_registry_category,
    registry_category_codes,
)
from app.domains.rendering.furniture_model_dimensions import (
    oriented_model_dimensions,
)
from app.domains.rendering.placement_sources import InstallationSource, ModelInstallationFacts
from app.domains.scene_compiler.binding_context import BindingResolverContextV2
from app.domains.scene_compiler.schemas import (
    ASSET_MATCH_RULES_VERSION,
    CompileIssue,
    CompileIssueCode,
    CompileIssueSeverity,
    DesignAssetBinding,
    LodBinding,
)
from app.domains.scene_compiler.spatial_context import (
    normalize_room_type,
    normalize_spatial_context,
)
from app.domains.scenes.schemas import (
    FurnitureInstance,
    FurnitureResolutionStatus,
    ValueSource,
)
from app.domains.scenes.schemas_v2 import SceneSpecV2

# 版本化语义别名：左为 StyleKit/布局类别，右为 DesignAsset.semantic_category 候选
SEMANTIC_CATEGORY_ALIASES_V1: dict[str, tuple[str, ...]] = {
    "sofa": ("sofa",),
    "chair": ("chair",),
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
    render_lod: ReadyLod  # 兼容字段，与 preview_lod 同源（preview_lod1），不下发 canonical
    # 可选下发（初期存量资产可能缺失，缺失不降级 resolved）
    preview_lod2: ReadyLod | None = None
    plan_2d: ReadyLod | None = None
    canonical_frame_version: int | None = None
    source_to_canonical_matrix: tuple[float, ...] | None = None
    canonical_bounds: dict[str, Any] | None = None
    canonical_forward_axis: str | None = None
    derivation_job_id: str | None = None
    # 适用风格绑定（ASSET 风格元数据）：空 = 通用资产，所有风格兜底。
    style_template_ids: tuple[str, ...] = ()
    # 适用空间（资产级元数据）：空 = 所有空间通用；非空时作为硬匹配门禁。
    applicable_room_type_codes: tuple[str, ...] = ()
    installation_source: InstallationSource[ModelInstallationFacts] | None = None
    dining_metadata: dict | None = None
    sofa_metadata: dict | None = None
    dining_version_id: str | None = None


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


def _optional_lod_binding(lod: ReadyLod | None) -> LodBinding | None:
    return _lod_binding(lod) if lod is not None else None


def _unresolved_furniture(
    slot_id: str,
    reason: CompileIssueCode,
    *,
    required_category: str | None = None,
) -> DesignAssetBinding:
    return DesignAssetBinding(
        status="unresolved",
        slot_id=slot_id,
        reason_code=reason.value,
        required_category=required_category,
        match_rule_version=ASSET_MATCH_RULES_VERSION,
    )


def _size_error(
    asset: ReadyDesignAsset,
    item: FurnitureInstance,
) -> tuple[float, float]:
    """按默认朝向后的等比内接误差排序，绝对尺寸只作次级判定。"""

    asset_dimensions = oriented_model_dimensions(
        width_mm=asset.width_mm,
        depth_mm=asset.depth_mm,
        height_mm=asset.height_mm,
        default_orientation_deg=asset.default_orientation_deg,
    )
    target_dimensions = (item.width_mm, item.depth_mm, item.height_mm)
    if asset_dimensions is None or any(value <= 0 for value in target_dimensions):
        return (float("inf"), float("inf"))

    # 客户端使用三轴统一倍率内接布局包围盒；选择模型时按同一口径比较缩放后的
    # 留白，而不是比较原始 SKU 尺寸。相同比例的大小号模型因此具有相同主误差。
    uniform_scale = min(
        target / actual for actual, target in zip(asset_dimensions, target_dimensions, strict=True)
    )
    fitted_dimensions = tuple(actual * uniform_scale for actual in asset_dimensions)
    proportional_error = sum(
        abs(fitted - target) / target
        for fitted, target in zip(
            fitted_dimensions,
            target_dimensions,
            strict=True,
        )
    )
    absolute_error = sum(
        abs(actual - target)
        for actual, target in zip(
            asset_dimensions,
            target_dimensions,
            strict=True,
        )
    )
    return (proportional_error, absolute_error)


def _categories_for_instance(
    item: FurnitureInstance,
    *,
    style_kit: dict[str, Any] | None,
    room_type: str,
    category_map: dict[str, tuple[str, ...]] | None = None,
    name_hints: tuple[tuple[str, str], ...] | None = None,
) -> list[str]:
    alias_map = category_map if category_map is not None else SEMANTIC_CATEGORY_ALIASES_V1
    hints = name_hints if name_hints is not None else NAME_HINTS_V1
    categories: list[str] = []
    if style_kit:
        sets = style_kit.get("furniture_sets_by_room") or {}
        # StyleKit 只消费精确空间词；复合空间不偷偷套用客厅规则。
        normalized_room_type = normalize_room_type(room_type) or ""
        room_key = {
            "living": "living_room",
            "living_room": "living_room",
            "bedroom": "bedroom",
            "master_bedroom": "bedroom",
            "guest_bedroom": "bedroom",
            "children_room": "bedroom",
            "dining_room": "dining_room",
            "dining": "dining_room",
        }.get(normalized_room_type)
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
    used_needles: list[str] = []
    # 长词优先,避免「床」命中「床头柜」后把床模型绑到床头柜
    for needle, cat in sorted(hints, key=lambda pair: len(pair[0]), reverse=True):
        if needle not in item.name:
            continue
        if any(needle != used and needle in used for used in used_needles):
            continue
        used_needles.append(needle)
        name_categories.append(cat)
    categories = [*name_categories, *categories]
    if item.role:
        categories.append(item.role)
    # 展开别名
    expanded: list[str] = []
    for cat in categories:
        aliases = alias_map.get(cat, (cat,))
        expanded.extend(aliases)
    # 稳定去重
    seen: set[str] = set()
    ordered: list[str] = []
    for cat in expanded:
        if cat and cat not in seen:
            seen.add(cat)
            ordered.append(cat)
    return ordered


def _resolved_binding(
    asset: ReadyDesignAsset,
    slot_id: str,
    *,
    required_category: str | None = None,
) -> DesignAssetBinding:
    return DesignAssetBinding(
        status="resolved",
        slot_id=slot_id,
        design_asset_id=asset.id,
        design_asset_code=asset.code,
        content_version=asset.content_version,
        required_category=required_category,
        semantic_category=asset.semantic_category,
        width_mm=asset.width_mm,
        depth_mm=asset.depth_mm,
        height_mm=asset.height_mm,
        default_orientation_deg=asset.default_orientation_deg,
        preview_lod=_lod_binding(asset.preview_lod),
        render_lod=_lod_binding(asset.render_lod),
        preview_lod1=_lod_binding(asset.preview_lod),
        preview_lod2=_optional_lod_binding(asset.preview_lod2),
        plan_2d=_optional_lod_binding(asset.plan_2d),
        derivation_job_id=asset.derivation_job_id,
    )


def resolve_slot_binding(
    *,
    slot_id: str,
    name: str,
    role: str,
    asset_id: str | None,
    required_category: str | None = None,
    width_mm: float,
    depth_mm: float,
    height_mm: float,
    room_type: str,
    ready_assets: list[ReadyDesignAsset],
    context: BindingResolverContextV2,
) -> DesignAssetBinding:
    """单 slot 资产匹配（编译器与 layout 共用同一事实源）。

    新布局优先按 ``required_category`` 做严格类别门禁，再执行空间、风格门禁并按
    尺寸排序；``asset_id`` 也必须通过相同门禁，不因软偏好重绑。历史输入缺少
    ``required_category`` 时保留一次性名称转换兼容路径，正常新输出不依赖它。
    默认朝向校正后的等比内接误差排序选首个 ready 资产。layout 时点
    context.style_kit_config 可为 None（用户未选风格），仅用于 2D 展示，不代表
    最终编译结果。
    """
    style_kit = context.style_kit_config
    category_map = context.category_map
    name_hints = context.name_hints
    style_template_id = context.style_template_id
    normalized_room_type = normalize_room_type(room_type)

    def _room_compatible(asset: ReadyDesignAsset) -> bool:
        return (
            not asset.applicable_room_type_codes
            or normalized_room_type is None
            or normalized_room_type in asset.applicable_room_type_codes
        )

    def _style_compatible(asset: ReadyDesignAsset) -> bool:
        # 未选择风格时保留历史匹配行为；明确选择 A 后只允许 A 或通用资产，禁止
        # 把绑定 B 的资产作为末位兜底。
        return (
            style_template_id is None
            or not asset.style_template_ids
            or style_template_id in asset.style_template_ids
        )
    normalized_required_category = normalize_registry_category(required_category)
    if required_category and normalized_required_category is None:
        return _unresolved_furniture(
            slot_id,
            CompileIssueCode.REQUIRED_CATEGORY_UNKNOWN,
            required_category=required_category,
        )
    by_id = {asset.id: asset for asset in ready_assets}
    if asset_id:
        asset = by_id.get(asset_id)
        if asset is None:
            return _unresolved_furniture(
                slot_id,
                CompileIssueCode.ASSET_NOT_READY,
                required_category=normalized_required_category,
            )
        if normalized_required_category is not None:
            candidates = _strict_category_candidates(
                normalized_required_category,
                category_map,
            )
            if asset.semantic_category not in candidates:
                return _unresolved_furniture(
                    slot_id,
                    CompileIssueCode.ASSET_CATEGORY_MISMATCH,
                    required_category=normalized_required_category,
                )
        if not _room_compatible(asset):
            return _unresolved_furniture(
                slot_id,
                CompileIssueCode.ASSET_ROOM_MISMATCH,
                required_category=normalized_required_category,
            )
        if not _style_compatible(asset):
            return _unresolved_furniture(
                slot_id,
                CompileIssueCode.ASSET_STYLE_MISMATCH,
                required_category=normalized_required_category,
            )
        return _resolved_binding(
            asset,
            slot_id,
            required_category=normalized_required_category,
        )

    probe = FurnitureInstance(
        slot_id=slot_id,
        name=name,
        role=role,
        required_category=normalized_required_category,
        x_mm=0.0,
        y_mm=0.0,
        world_x_mm=0.0,
        world_z_mm=0.0,
        width_mm=width_mm,
        depth_mm=depth_mm,
        height_mm=height_mm,
        orientation_deg=0.0,
        source=ValueSource.LAYOUT_SOLVER,
    )
    if normalized_required_category is not None:
        categories = list(_strict_category_candidates(normalized_required_category, category_map))
    else:
        categories = _categories_for_instance(
            probe,
            style_kit=style_kit,
            room_type=room_type,
            category_map=category_map,
            name_hints=name_hints,
        )
    if normalized_required_category is not None and not categories:
        return _unresolved_furniture(
            slot_id,
            CompileIssueCode.ASSET_NO_CANDIDATE,
            required_category=normalized_required_category,
        )
    candidates = [
        asset
        for asset in ready_assets
        if (
            asset.semantic_category in categories
            and _room_compatible(asset)
            and _style_compatible(asset)
        )
    ]
    if not candidates:
        return _unresolved_furniture(
            slot_id,
            CompileIssueCode.ASSET_NO_CANDIDATE,
            required_category=normalized_required_category,
        )
    category_rank = {category: index for index, category in enumerate(categories)}

    def _style_rank(asset: ReadyDesignAsset) -> int:
        # 其它风格已由硬门禁排除；在合法候选中仍优先精确风格，再用通用兜底。
        if style_template_id and style_template_id in asset.style_template_ids:
            return 0
        return 1

    candidates.sort(
        key=lambda asset: (
            category_rank.get(asset.semantic_category, len(categories)),
            # 尺寸明显不适配时先换合适比例；相近规格仍优先匹配风格。
            _size_error(asset, probe)[0] >= 0.75,
            _style_rank(asset),
            _size_error(asset, probe),
            asset.code,
            asset.id,
        )
    )
    return _resolved_binding(
        candidates[0],
        slot_id,
        required_category=normalized_required_category,
    )


def _strict_category_candidates(
    required_category: str,
    category_map: dict[str, tuple[str, ...]],
) -> tuple[str, ...]:
    """保留同标准类别及一步映射的自定义 raw code，过滤跨类/别名回退。"""

    standard_codes = registry_category_codes()
    raw_candidates = category_map.get(required_category, (required_category,))
    result: list[str] = []
    for candidate in raw_candidates:
        normalized_candidate = normalize_registry_category(candidate)
        if candidate in legacy_raw_category_codes(required_category):
            if candidate not in result:
                result.append(candidate)
            continue
        if normalized_candidate is not None:
            if candidate != required_category:
                continue
        elif candidate in standard_codes:
            continue
        if candidate not in result:
            result.append(candidate)
    if required_category not in result:
        result.insert(0, required_category)
    return tuple(result)


def resolve_furniture_bindings(
    spec: SceneSpecV2,
    *,
    ready_assets: list[ReadyDesignAsset],
    context: BindingResolverContextV2,
) -> tuple[list[DesignAssetBinding], list[CompileIssue]]:
    issues: list[CompileIssue] = []
    bindings: list[DesignAssetBinding] = []
    target = next(r for r in spec.structure.rooms if r.is_target)
    room_type = target.room_type or target.name or ""

    for item in sorted(spec.design.furniture_instances, key=lambda x: x.slot_id):
        item_context = normalize_spatial_context(
            room_id=getattr(target, "id", None),
            room_type=getattr(item, "room_type_code", None) or room_type,
            zone_id=getattr(item, "zone_id", None),
            zone_type=getattr(item, "zone_type_code", None),
            condition_source="scene_spec",
            condition_version=getattr(item, "spatial_context_hash", None) or "unknown",
        )
        binding = resolve_slot_binding(
            slot_id=item.slot_id,
            name=item.name,
            role=item.role,
            asset_id=item.asset_id,
            required_category=getattr(item, "required_category", None),
            width_mm=item.width_mm,
            depth_mm=item.depth_mm,
            height_mm=item.height_mm,
            room_type=item_context.room_type_code or room_type,
            ready_assets=ready_assets,
            context=context.with_spatial_context(item_context),
        )
        if (
            binding.status == "resolved"
            and item.resolution_status == FurnitureResolutionStatus.RESOLVED
            and item.asset_id == binding.design_asset_id
        ):
            # SceneSpec 已冻结“资产原始朝向 + 品类宽深轴校正”的有效偏移角。
            # 编译阶段重新解析资产会得到目录里的原始角度；若直接写入 manifest，
            # 床、衣柜等需要交换水平轴的模型会丢失 90° 校正，客户端随后按错误
            # 包围盒等比内接，导致模型明显缩小。preview 绑定是逐 slot 输出，应以
            # SceneSpec 的有效角度为准，并让该值进入 bindings / compile hash。
            binding = binding.model_copy(
                update={
                    "default_orientation_deg": float(item.default_orientation_deg),
                }
            )
        bindings.append(binding)
        if binding.status == "unresolved":
            if binding.reason_code == CompileIssueCode.ASSET_NOT_READY.value:
                issues.append(
                    CompileIssue(
                        code=CompileIssueCode.ASSET_NOT_READY.value,
                        severity=CompileIssueSeverity.WARNING,
                        message=(
                            f"exact asset_id {item.asset_id!r} unavailable; no rebinding allowed"
                        ),
                        subject_id=item.slot_id,
                    )
                )
            else:
                issues.append(
                    CompileIssue(
                        code=CompileIssueCode.FURNITURE_UNRESOLVED.value,
                        severity=CompileIssueSeverity.WARNING,
                        message=f"no production-ready candidate for {item.slot_id}",
                        subject_id=item.slot_id,
                    )
                )

    return bindings, issues
