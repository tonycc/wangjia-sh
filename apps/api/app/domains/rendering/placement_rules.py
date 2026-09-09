"""类别驱动的摆放与安装合同。

这个模块只负责把已确认的类别、安装证据和模型尺寸组合成一个可复查的
几何结果。空间推荐仍是软偏好；安装、支撑、净空和高度是硬条件。未提供
必要证据时返回稳定诊断，不能用房间名称或类别标签猜测安装形态。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from shapely.geometry import Polygon

from app.domains.design_assets.category_registry import (
    MountingMode,
    registry_category,
    registry_category_for_furniture_name,
)

if TYPE_CHECKING:
    from app.domains.rendering.furniture_layout import FurnitureItem


PLACEMENT_RULE_VERSION = "semantic-layout-placement-rules-v1"
VERTICAL_CONTACT_TOLERANCE_MM = 1.0


@dataclass(frozen=True, slots=True)
class PlacementEvidence:
    """来自规范化场景/模型元数据的安装事实，不接受显示名称作为证据。"""

    mounting_mode: MountingMode | None = None
    installation_confirmed: bool = False
    floor_support_available: bool = True
    wall_support_available: bool = False
    ceiling_support_available: bool = False
    support_slot_id: str | None = None
    support_top_elevation_mm: float | None = None
    wall_mount_elevation_mm: float | None = None
    ceiling_height_mm: float | None = None
    ceiling_drop_mm: float | None = None
    minimum_bottom_clearance_mm: float | None = None
    confirmed_conditions: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class PlacementContract:
    category_code: str
    placement_profile: str
    mounting_mode: MountingMode
    base_elevation_mm: float
    support_slot_id: str | None = None
    rule_version: str = PLACEMENT_RULE_VERSION


class PlacementResolutionError(ValueError):
    """安装证据不足或与类别合同冲突。"""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _finite_positive(value: float | None, *, code: str, message: str) -> float:
    if value is None or not math.isfinite(value) or value <= 0:
        raise PlacementResolutionError(code, message)
    return float(value)


def _finite_non_negative(value: float, *, code: str, message: str) -> float:
    if not math.isfinite(value) or value < 0:
        raise PlacementResolutionError(code, message)
    return float(value)


def _require_condition(condition: str, evidence: PlacementEvidence) -> None:
    if condition == "floor_support" and not evidence.floor_support_available:
        raise PlacementResolutionError(
            "floor_support_missing",
            "缺少可用的地面支撑，不能生成落地摆放",
        )
    if condition == "wall_support" and not evidence.wall_support_available:
        raise PlacementResolutionError(
            "wall_support_missing",
            "缺少已确认的墙面支撑，不能生成壁挂摆放",
        )
    if condition == "ceiling_support" and not evidence.ceiling_support_available:
        raise PlacementResolutionError(
            "ceiling_support_missing",
            "缺少已确认的天花支撑，不能生成天花摆放",
        )
    if condition in {"installation_evidence", "mounting_mode_evidence"}:
        if not evidence.installation_confirmed:
            raise PlacementResolutionError(
                "installation_evidence_unknown",
                "安装形态或安装条件未由模型/场景证据确认",
            )
    if condition == "support_slot":
        if not (evidence.support_slot_id or "").strip():
            raise PlacementResolutionError(
                "support_slot_required",
                "设备依附关系缺少支撑家具 slot_id",
            )
        _finite_positive(
            evidence.support_top_elevation_mm,
            code="support_height_unknown",
            message="设备依附关系缺少已确认的支撑面高度",
        )
    if condition == "head_clearance" and evidence.ceiling_height_mm is None:
        raise PlacementResolutionError(
            "ceiling_height_unknown",
            "需要头部净空时必须提供已确认的天花高度",
        )
    if condition not in {
        "floor_support",
        "wall_support",
        "ceiling_support",
        "installation_evidence",
        "mounting_mode_evidence",
        "support_slot",
        "head_clearance",
    } and condition not in evidence.confirmed_conditions:
        raise PlacementResolutionError(
            "placement_condition_unknown",
            f"摆放条件 {condition} 未由场景/模型证据确认",
        )


def resolve_placement_contract(
    category_code: str | None,
    *,
    height_mm: float,
    evidence: PlacementEvidence,
) -> PlacementContract:
    """按“基础规则 → 类别条件 → 已确认安装证据”解析摆放合同。"""

    category = registry_category(category_code or "")
    if category is None:
        raise PlacementResolutionError(
            "placement_category_unknown",
            f"未注册的标准类别: {category_code!r}",
        )
    height = _finite_positive(
        height_mm,
        code="model_height_invalid",
        message="模型高度必须是正数",
    )

    mode = evidence.mounting_mode
    if mode is None:
        if len(category.mounting_modes) != 1:
            raise PlacementResolutionError(
                "mounting_mode_required",
                f"类别 {category.code} 支持多种安装形态，必须提供已确认的 mounting_mode",
            )
        mode = category.mounting_modes[0]
    if mode not in category.mounting_modes:
        raise PlacementResolutionError(
            "mounting_mode_not_allowed",
            f"类别 {category.code} 不支持安装形态 {mode!r}",
        )

    for condition in category.required_conditions:
        if condition == "support_slot" and mode != "tabletop":
            continue
        _require_condition(condition, evidence)

    if mode in {"floor", "wall", "ceiling"}:
        _require_condition(f"{mode}_support", evidence)

    if mode == "floor":
        base_elevation = 0.0
        support_slot_id = None
    elif mode == "wall":
        base_elevation = _finite_non_negative(
            _finite_positive(
                evidence.wall_mount_elevation_mm,
                code="wall_mount_height_unknown",
                message="壁挂家具缺少已确认的底部安装高度",
            ),
            code="wall_mount_height_invalid",
            message="壁挂家具底部安装高度不能为负数",
        )
        support_slot_id = None
        if category.code == "kitchen_wall_cabinet":
            ceiling = _finite_positive(
                evidence.ceiling_height_mm, code="ceiling_height_unknown",
                message="厨房吊柜缺少已确认的房间高度",
            )
            if base_elevation + height > ceiling:
                raise PlacementResolutionError("ceiling_clearance_exceeded", "厨房吊柜超出房间高度")
    elif mode == "ceiling":
        ceiling_height = _finite_positive(
            evidence.ceiling_height_mm,
            code="ceiling_height_unknown",
            message="天花安装缺少已确认的房间高度",
        )
        drop = evidence.ceiling_drop_mm
        if category.code == "pendant_lamp" and drop is None:
            raise PlacementResolutionError("ceiling_drop_unknown", "吊灯缺少明确的悬挂距离")
        drop = _finite_non_negative(
            drop if drop is not None else 0.0,
            code="ceiling_drop_invalid", message="悬挂距离必须为非负有限数",
        )
        if category.code == "ceiling_lamp" and drop != 0:
            raise PlacementResolutionError("ceiling_drop_invalid", "吸顶灯不允许额外悬挂距离")
        base_elevation = ceiling_height - height - drop
        if base_elevation < 0:
            raise PlacementResolutionError(
                "ceiling_clearance_exceeded",
                "模型高度超过房间天花高度，不能生成天花摆放",
            )
        support_slot_id = None
        if "head_clearance" in category.required_conditions:
            minimum = _finite_positive(
                evidence.minimum_bottom_clearance_mm, code="head_clearance_unknown",
                message="吊灯缺少已确认的底部净空要求",
            )
            if base_elevation < minimum:
                raise PlacementResolutionError("head_clearance_insufficient", "吊灯底部净空不足")
    elif mode == "tabletop":
        support_slot_id = (evidence.support_slot_id or "").strip()
        if not support_slot_id:
            raise PlacementResolutionError(
                "support_slot_required",
                "台面依附家具必须提供支撑家具 slot_id",
            )
        base_elevation = _finite_non_negative(
            _finite_positive(
                evidence.support_top_elevation_mm,
                code="support_height_unknown",
                message="台面依附家具缺少已确认的支撑面高度",
            ),
            code="support_height_invalid",
            message="支撑面高度不能为负数",
        )
    else:
        raise PlacementResolutionError(
            "mounting_mode_unsupported",
            f"安装形态 {mode!r} 尚无通用摆放合同",
        )

    if evidence.ceiling_height_mm is not None:
        ceiling_height = _finite_positive(
            evidence.ceiling_height_mm, code="ceiling_height_unknown", message="天花高度无效",
        )
        if base_elevation + height > ceiling_height:
            raise PlacementResolutionError("ceiling_clearance_exceeded", "安装后的设备超出天花高度")

    return PlacementContract(
        category_code=category.code,
        placement_profile=category.placement_profile,
        mounting_mode=mode,
        base_elevation_mm=base_elevation,
        support_slot_id=support_slot_id,
    )


def resolve_item_placement(
    item: FurnitureItem,
    evidence: PlacementEvidence,
) -> FurnitureItem:
    """把已解析合同写回布局项；失败时保持 fail-closed。"""

    category_code = item.required_category or registry_category_for_furniture_name(item.name)
    contract = resolve_placement_contract(
        category_code,
        height_mm=item.height_mm,
        evidence=evidence,
    )
    return replace(
        item,
        required_category=item.required_category or contract.category_code,
        mounting_mode=contract.mounting_mode,
        base_elevation_mm=contract.base_elevation_mm,
        support_slot_id=contract.support_slot_id,
        placement_profile=contract.placement_profile,
        placement_rule_version=contract.rule_version,
    )


def validate_resolved_placement(
    category_code: str | None,
    *,
    mounting_mode: str | None,
    base_elevation_mm: float | None,
    height_mm: float,
    support_slot_id: str | None,
    placement_profile: str | None = None,
    placement_rule_version: str | None = None,
) -> None:
    """校验已冻结结果，不重新猜测缺失的安装证据。"""

    category = registry_category(category_code or "")
    if category is None:
        raise PlacementResolutionError(
            "placement_category_unknown",
            f"未注册的标准类别: {category_code!r}",
        )
    if mounting_mode not in category.mounting_modes:
        raise PlacementResolutionError(
            "mounting_mode_not_allowed",
            f"类别 {category.code} 不支持安装形态 {mounting_mode!r}",
        )
    if placement_profile != category.placement_profile:
        raise PlacementResolutionError(
            "placement_profile_mismatch",
            f"类别 {category.code} 的摆放规则不是 {placement_profile!r}",
        )
    if placement_rule_version != PLACEMENT_RULE_VERSION:
        raise PlacementResolutionError(
            "placement_rule_version_mismatch",
            "已冻结摆放结果缺少当前规则版本",
        )
    if base_elevation_mm is None:
        raise PlacementResolutionError(
            "base_elevation_missing",
            "已声明安装形态时必须冻结 base_elevation_mm",
        )
    base = _finite_non_negative(
        float(base_elevation_mm),
        code="base_elevation_invalid",
        message="base_elevation_mm 不能为负数或非有限数",
    )
    height = _finite_positive(
        height_mm,
        code="model_height_invalid",
        message="模型高度必须是正数",
    )
    if mounting_mode == "floor" and base != 0:
        raise PlacementResolutionError(
            "floor_base_elevation_invalid",
            "落地家具的 base_elevation_mm 必须为 0",
        )
    if mounting_mode == "tabletop" and not (support_slot_id or "").strip():
        raise PlacementResolutionError(
            "support_slot_required",
            "台面依附家具必须冻结支撑家具 slot_id",
        )
    if mounting_mode == "ceiling" and base + height <= 0:
        raise PlacementResolutionError(
            "ceiling_height_invalid",
            "天花家具的竖直区间无效",
        )


def resolved_base_elevation_mm(item: FurnitureItem) -> float:
    value = item.base_elevation_mm
    if value is None:
        return 0.0
    return _finite_non_negative(
        float(value),
        code="base_elevation_invalid",
        message=f"家具 {item.slot_id} 的 base_elevation_mm 无效",
    )


def vertical_interval_mm(item: FurnitureItem) -> tuple[float, float]:
    base = resolved_base_elevation_mm(item)
    height = _finite_positive(
        float(item.height_mm),
        code="model_height_invalid",
        message=f"家具 {item.slot_id} 的高度无效",
    )
    return base, base + height


def allows_support_contact(first: FurnitureItem, second: FurnitureItem) -> bool:
    """仅允许明确声明的台面依附接触，不允许借水平重叠掩盖悬空。"""

    if first.mounting_mode == "tabletop" and first.support_slot_id == second.slot_id:
        first_base, _ = vertical_interval_mm(first)
        _, second_top = vertical_interval_mm(second)
        return (
            abs(first_base - second_top) <= VERTICAL_CONTACT_TOLERANCE_MM
            and _support_footprint_covers(second, first)
        )
    if second.mounting_mode == "tabletop" and second.support_slot_id == first.slot_id:
        second_base, _ = vertical_interval_mm(second)
        _, first_top = vertical_interval_mm(first)
        return (
            abs(second_base - first_top) <= VERTICAL_CONTACT_TOLERANCE_MM
            and _support_footprint_covers(first, second)
        )
    return False


def _support_footprint_covers(support: FurnitureItem, item: FurnitureItem) -> bool:
    """台面必须覆盖被支撑物的完整水平足迹，不能只靠一条边相交。"""

    support_polygon = _horizontal_footprint(support)
    item_polygon = _horizontal_footprint(item)
    return support_polygon.buffer(VERTICAL_CONTACT_TOLERANCE_MM).covers(item_polygon)


def _horizontal_footprint(item: FurnitureItem) -> Polygon:
    theta = math.radians(item.orientation_deg)
    normal_x, normal_y = math.cos(theta), math.sin(theta)
    tangent_x, tangent_y = -normal_y, normal_x
    if item.sofa_geometry is not None:
        return Polygon([
            (item.x_mm + tangent_x * u + normal_x * v,
             item.y_mm + tangent_y * u + normal_y * v)
            for u, v in item.sofa_geometry.local_points()
        ])
    half_width = item.width_mm / 2
    half_depth = item.depth_mm / 2
    return Polygon(
        [
            (
                item.x_mm + normal_x * depth_sign * half_depth
                + tangent_x * width_sign * half_width,
                item.y_mm + normal_y * depth_sign * half_depth
                + tangent_y * width_sign * half_width,
            )
            for depth_sign, width_sign in ((-1, -1), (1, -1), (1, 1), (-1, 1))
        ]
    )


def support_contact_is_valid(
    item: FurnitureItem,
    supports_by_slot: Mapping[str, FurnitureItem],
) -> bool:
    if item.mounting_mode != "tabletop":
        return True
    support = supports_by_slot.get(item.support_slot_id or "")
    return support is not None and allows_support_contact(item, support)


def context_priority(
    category_code: str | None,
    *,
    room_type_code: str | None,
    zone_type_code: str | None,
) -> int | None:
    """返回同源推荐的软优先级；没有推荐时返回中性 ``None``。"""

    category = registry_category(category_code or "")
    if category is None or not room_type_code:
        return None
    matches = [
        context.priority
        for context in category.recommended_contexts
        if context.room_type_code == room_type_code
        and (context.zone_type_code is None or context.zone_type_code == zone_type_code)
    ]
    return max(matches) if matches else None


__all__ = [
    "PLACEMENT_RULE_VERSION",
    "VERTICAL_CONTACT_TOLERANCE_MM",
    "PlacementContract",
    "PlacementEvidence",
    "PlacementResolutionError",
    "allows_support_contact",
    "context_priority",
    "resolve_item_placement",
    "resolve_placement_contract",
    "resolved_base_elevation_mm",
    "support_contact_is_valid",
    "validate_resolved_placement",
    "vertical_interval_mm",
]
