"""餐组生成的不可变输入；只消费审核后的真实尺寸，不提供默认占地。"""

from __future__ import annotations

import json
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.dining_seating import DiningTableGeometry

PositiveInt = Annotated[int, Field(gt=0)]
Dimensions = tuple[PositiveInt, PositiveInt, PositiveInt]


class DiningGenerationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    mode: Literal["independent", "complete_set", "unavailable"]
    table_dimensions: Dimensions | None = None
    chair_dimensions: Dimensions | None = None
    geometry: DiningTableGeometry | None = None
    reason_code: str | None = None

    @model_validator(mode="after")
    def _relationships(self) -> Self:
        if self.mode == "unavailable":
            if (
                not self.reason_code
                or not self.reason_code.strip()
                or any(
                    value is not None
                    for value in (self.table_dimensions, self.chair_dimensions, self.geometry)
                )
            ):
                raise ValueError("不可用餐组必须只有明确原因，不得携带几何")
            return self
        if self.reason_code is not None or self.table_dimensions is None:
            raise ValueError("可用餐组必须有真实尺寸且无失败原因")
        if self.mode == "complete_set":
            if self.chair_dimensions is not None or self.geometry is not None:
                raise ValueError("完整套组不得额外生成餐椅")
        else:
            if self.chair_dimensions is None or self.geometry is None:
                raise ValueError("独立餐组缺少椅尺寸或审核几何")
            geometry = DiningTableGeometry.model_validate(self.geometry.model_dump())
            if geometry.tabletop_underside_mm > self.table_dimensions[2]:
                raise ValueError("桌底高超过模型高度")
            if geometry.chair_seat_height_mm > self.chair_dimensions[2]:
                raise ValueError("座高超过椅模型高度")
            if geometry.shape == "round" and self.table_dimensions[0] != self.table_dimensions[1]:
                raise ValueError("圆桌真实宽深不一致")
        return self


def snapshot_dining_generation(records: list[dict], *, room_id: str):
    """从 JSON 冻结字段恢复；JSON 数组转 tuple，但不允许数字/布尔类型强转。"""
    result = {}
    for record in records:
        if record.get("room_id") != room_id or record.get("dining_generation") is None:
            continue
        try:
            slot = record.get("slot_id")
            if (
                not isinstance(slot, str)
                or not slot.startswith(f"{room_id}:")
                or slot in result
                or record.get("parent_slot_id") is not None
                or record.get("seat_index") is not None
                or record.get("required_category") not in (None, "dining_table", "dining_set")
            ):
                raise ValueError("餐桌槽位身份无效或重复")
            result[slot] = DiningGenerationInput.model_validate_json(
                json.dumps(record["dining_generation"], allow_nan=False),
                strict=True,
            )
        except (ValueError, TypeError) as exc:
            raise LayoutSolverError(
                "LAYOUT_PLACEMENT_UNRESOLVED",
                "餐组生成快照无效，请重新 prepare",
                room_id=room_id,
            ) from exc
    return result
