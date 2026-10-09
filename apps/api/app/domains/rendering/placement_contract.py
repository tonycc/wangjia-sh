"""冻结安装状态的渲染校验合同，不包含布局推荐或安装推断。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from shapely.geometry import Polygon

from app.domains.design_assets.category_registry import MountingMode, registry_category

if TYPE_CHECKING:
    from app.domains.rendering.layout_model import FurnitureItem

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
