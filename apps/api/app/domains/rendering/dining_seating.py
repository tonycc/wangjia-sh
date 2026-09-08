"""餐区纯几何候选；房间、凹区域及外部物体由组合求解器统一校验。

所有尺寸为实际模型毫米值。局部 X 是桌的正面，Y 是面宽方向。
拉椅足迹仅表示椅背之外的扫掠增量：净空之间允许共享，净空与物体不允许。
本模块不读取类别默认尺寸，不写入组合字段，不修改输入餐桌。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from shapely.geometry import Polygon

from app.domains.rendering.dining_groups import dining_chair_slot_id, dining_group_id

if TYPE_CHECKING:
    from app.domains.rendering.furniture_layout import FurnitureItem

PositiveMm = Annotated[float, Field(gt=0, allow_inf_nan=False)]
NonnegativeMm = Annotated[float, Field(ge=0, allow_inf_nan=False)]
FiniteMm = Annotated[float, Field(allow_inf_nan=False)]
_AREA_EPSILON = 1e-6


class DiningTableLeg(BaseModel):
    """审核后的桌局部矩形腿柱；X 进深、Y 面宽，绕局部原点定位。"""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    x_mm: FiniteMm
    y_mm: FiniteMm
    width_mm: PositiveMm
    depth_mm: PositiveMm
    orientation_deg: FiniteMm = 0.0


class DiningTableGeometry(BaseModel):
    """版本化审核证据；legs=() 必须显式提供，表示审核确认无腿部障碍。

    underside 和 chair_seat_height 都相对地面；证据须对应传入模型尺寸。
    不保存单桌或整组的默认尺寸。tuck 是允许的最大收纳深度。
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    version: Literal["dining-geometry-v1"]
    reviewed: bool
    shape: Literal["rectangle", "round"]
    tabletop_underside_mm: PositiveMm
    legs: tuple[DiningTableLeg, ...] = Field(max_length=32)
    chair_seat_height_mm: PositiveMm
    pullback_mm: NonnegativeMm
    tuck_mm: NonnegativeMm
    min_seats: int = Field(ge=1, le=8)
    max_seats: int = Field(ge=1, le=8)

    @model_validator(mode="after")
    def _evidence(self) -> Self:
        if not self.reviewed:
            raise ValueError("餐桌几何资料必须明确审核通过")
        if self.min_seats > self.max_seats:
            raise ValueError("最少座位数不得超过最多座位数")
        if self.chair_seat_height_mm >= self.tabletop_underside_mm:
            raise ValueError("椅座必须严格低于桌底")
        return self


@dataclass(frozen=True)
class SeatingVariant:
    chairs: list[FurnitureItem]
    seat_indices: tuple[int, ...]
    pullback_footprints: tuple[Polygon, ...]


def all_seat_indices(geometry: DiningTableGeometry) -> tuple[int, ...]:
    """全部预留身份，包括尺寸、桌腿或减座剔除的座位；不按候选重编号。"""
    geometry = DiningTableGeometry.model_validate(geometry.model_dump())
    return tuple(range(geometry.max_seats))


def _rectangle(x: float, y: float, width: float, depth: float, yaw: float) -> Polygon:
    angle = math.radians(yaw % 360)
    c, s = math.cos(angle), math.sin(angle)
    return Polygon(
        [
            (x + dx * c - dy * s, y + dx * s + dy * c)
            for dx, dy in (
                (-depth / 2, -width / 2),
                (depth / 2, -width / 2),
                (depth / 2, width / 2),
                (-depth / 2, width / 2),
            )
        ]
    )


def _overlap(first: Polygon, second: Polygon) -> bool:
    return first.intersection(second).area > _AREA_EPSILON


def _rectangular_positions(
    width: float,
    depth: float,
    chair_width: float,
    chair_depth: float,
    tuck: float,
    limit: int,
) -> list[tuple[float, float, float]]:
    # 每条长边优先；对边交错，使前缀减座仍优先保留两侧。
    along_y = width >= depth
    long_edge, short_edge = (width, depth) if along_y else (depth, width)
    positions = []
    for length, across, is_y in (
        (long_edge, short_edge, along_y),
        (short_edge, long_edge, not along_y),
    ):
        per_side = min((limit + 1) // 2, int(length // chair_width))
        if not per_side:
            continue
        for i in range(per_side):
            tangent = (i - (per_side - 1) / 2) * chair_width
            offset = across / 2 + chair_depth / 2 - tuck
            for sign in (1, -1):
                if is_y:
                    positions.append((sign * offset, tangent, 180.0 if sign == 1 else 0.0))
                else:
                    positions.append((tangent, sign * offset, 270.0 if sign == 1 else 90.0))
    return positions[:limit]


def seating_variants(
    table: FurnitureItem,
    chair_dimensions: tuple[float, float, float],
    geometry: DiningTableGeometry,
    *,
    room_id: str,
) -> list[SeatingVariant]:
    """返回至多 8 个候选，座位数递减；证据无效抛 ValueError，无几何解返回 []。

    矩形按最大布局固定位置/索引删除末位，碰腿座位保留身份空洞。
    圆形逐数量等角重排，索引仍取固定前缀。圆形要求真实宽深相等。
    净空仅检查其它椅身（可与其它净空共享），外部桌椅物体由调用方校验。
    """
    # furniture_layout 会经 dining_generation 导入本模块，不能在模块顶层导入。
    from app.domains.rendering.furniture_layout import FurnitureItem

    if not isinstance(geometry, DiningTableGeometry):
        raise ValueError("缺少经过审核的餐桌几何证据")
    # 防止 model_copy(update=...) 绕过 Pydantic 约束。
    geometry = DiningTableGeometry.model_validate(geometry.model_dump())
    group_id = dining_group_id(room_id, table.slot_id)
    if not isinstance(chair_dimensions, tuple) or len(chair_dimensions) != 3:
        raise ValueError("必须提供椅子的真实宽深高 tuple")
    values = (*chair_dimensions, table.width_mm, table.depth_mm, table.height_mm)
    if any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in values):
        raise ValueError("桌椅真实尺寸必须为有限正数")
    if any(not math.isfinite(v) for v in (table.x_mm, table.y_mm, table.orientation_deg)):
        raise ValueError("餐桌姿态必须有限")
    cw, cd, ch = chair_dimensions
    if geometry.tabletop_underside_mm >= table.height_mm or geometry.chair_seat_height_mm > ch:
        raise ValueError("桌底或椅座证据与真实模型高度不匹配")
    if geometry.shape == "round" and not math.isclose(
        table.width_mm,
        table.depth_mm,
        rel_tol=0,
        abs_tol=1e-6,
    ):
        raise ValueError("圆桌证据与真实宽深不匹配")
    # 最多收纳半个椅身，背部保持在桌外；永不超过明确审核上限。
    tuck = min(geometry.tuck_mm, cd / 2)
    legs = [
        _rectangle(leg.x_mm, leg.y_mm, leg.width_mm, leg.depth_mm, leg.orientation_deg)
        for leg in geometry.legs
    ]
    theta = math.radians(table.orientation_deg % 360)
    c, s = math.cos(theta), math.sin(theta)

    def build(positions: list[tuple[int, float, float, float]]) -> SeatingVariant:
        chairs, pullbacks = [], []
        for index, x, y, yaw in positions:
            wx, wy = table.x_mm + c * x - s * y, table.y_mm + s * x + c * y
            world_yaw = (table.orientation_deg + yaw) % 360
            if not math.isfinite(wx) or not math.isfinite(wy):
                raise ValueError("餐椅坐标溢出")
            chairs.append(
                FurnitureItem(
                    slot_id=dining_chair_slot_id(group_id, index),
                    name="餐椅",
                    role="chair",
                    x_mm=wx,
                    y_mm=wy,
                    width_mm=cw,
                    depth_mm=cd,
                    height_mm=ch,
                    orientation_deg=world_yaw,
                    required_category="dining_chair",
                )
            )
            offset = (cd + geometry.pullback_mm) / 2
            angle = math.radians(world_yaw)
            pullbacks.append(
                _rectangle(
                    wx - math.cos(angle) * offset,
                    wy - math.sin(angle) * offset,
                    cw,
                    geometry.pullback_mm,
                    world_yaw,
                )
                if geometry.pullback_mm
                else Polygon()
            )
        return SeatingVariant(chairs, tuple(p[0] for p in positions), tuple(pullbacks))

    def valid_positions(raw: list[tuple[float, float, float]]) -> list:
        accepted, bodies, clearances = [], [], []
        for index, (x, y, yaw) in enumerate(raw):
            body = _rectangle(x, y, cw, cd, yaw)
            angle = math.radians(yaw)
            offset = (cd + geometry.pullback_mm) / 2
            clearance = (
                _rectangle(
                    x - math.cos(angle) * offset,
                    y - math.sin(angle) * offset,
                    cw,
                    geometry.pullback_mm,
                    yaw,
                )
                if geometry.pullback_mm
                else Polygon()
            )
            if any(_overlap(body, leg) or _overlap(clearance, leg) for leg in legs):
                continue
            if any(_overlap(body, other) for other in bodies + clearances):
                continue
            if any(_overlap(clearance, other) for other in bodies):
                continue
            accepted.append((index, x, y, yaw))
            bodies.append(body)
            clearances.append(clearance)
        return accepted

    if geometry.shape == "rectangle":
        positions = valid_positions(
            _rectangular_positions(
                table.width_mm,
                table.depth_mm,
                cw,
                cd,
                tuck,
                geometry.max_seats,
            )
        )
        return [
            build(positions[:count])
            for count in range(
                len(positions),
                geometry.min_seats - 1,
                -1,
            )
        ]

    radius = table.width_mm / 2
    if cw > table.width_mm:
        return []
    variants = []
    for count in range(geometry.max_seats, geometry.min_seats - 1, -1):
        # 桌面分配弦宽，不用椅子中心外圈周长虚增席位。
        if count > 1 and cw > 2 * radius * math.sin(math.pi / count) + 1e-6:
            continue
        offset = radius + cd / 2 - tuck
        raw = [
            (
                offset * math.cos(2 * math.pi * i / count),
                offset * math.sin(2 * math.pi * i / count),
                (360 * i / count + 180) % 360,
            )
            for i in range(count)
        ]
        positions = valid_positions(raw)
        # 不从圆形中直接挖洞，减少数量后重新等角生成。
        if len(positions) == count:
            variants.append(build(positions))
    return variants
