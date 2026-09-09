"""六类可选物品的模型尺寸输入；类别仍以唯一注册表为准。"""

import math

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.domains.design_assets.category_registry import registry_category
from app.domains.rendering.cp_sat_layout import LayoutSolverError

SUPPLEMENTAL_ROLES = {
    "armchair": "central",
    "stool": "central",
    "side_table": "central",
    "console_table": "storage",
    "display_cabinet": "storage",
    "dresser": "storage",
    "rug": "central",
}


class SupplementalFurnitureInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    category_code: str
    asset_id: str = Field(min_length=1)
    width_mm: int = Field(gt=0)
    depth_mm: int = Field(gt=0)
    height_mm: int = Field(gt=0)

    @field_validator("category_code")
    @classmethod
    def supported(cls, value):
        if value not in SUPPLEMENTAL_ROLES:
            raise ValueError("不支持的可选物品类别")
        return value

    @field_validator("height_mm")
    @classmethod
    def floor_covering_height(cls, value, info):
        if info.data.get("category_code") == "rug" and value > 30:
            raise ValueError("地毯厚度必须不超过 30mm，不能用类别绕过实体碰撞")
        return value

    def slot_id(self, room_id):
        return f"{room_id}:optional:{self.category_code}:0"

    @property
    def required_category(self):
        return self.category_code

    @property
    def role(self):
        return SUPPLEMENTAL_ROLES[self.category_code]


def supplemental_dimensions(category_code, width, depth, height, yaw):
    # 延迟导入：输入数据模块不在求解器初始化时反向导入求解器。
    from app.domains.rendering.furniture_layout import align_model_dimensions_to_category
    from app.domains.rendering.furniture_model_dimensions import oriented_model_dimensions

    values = (width, depth, height, yaw)
    if (
        any(
            isinstance(v, bool) or not isinstance(v, (float, int)) or not math.isfinite(v)
            for v in values
        )
        or min(width, depth, height) <= 0
    ):
        raise ValueError("模型尺寸或朝向无效")
    dimensions = oriented_model_dimensions(
        width_mm=width,
        depth_mm=depth,
        height_mm=height,
        default_orientation_deg=yaw,
    )
    dimensions, _ = align_model_dimensions_to_category(
        registry_category(category_code).label,
        dimensions,
    )
    return tuple(max(1, math.ceil(round(v, 6))) for v in dimensions)


def snapshot_supplemental_generation(records, *, room_id):
    result = {}
    for record in records:
        if record.get("room_id") != room_id or record.get("supplemental_generation") is None:
            continue
        try:
            value = SupplementalFurnitureInput.model_validate(record["supplemental_generation"])
            slot = value.slot_id(room_id)
            dimensions = supplemental_dimensions(
                value.category_code,
                record.get("asset_width_mm"),
                record.get("asset_depth_mm"),
                record.get("asset_height_mm"),
                record.get("default_orientation_deg"),
            )
            if (
                slot != record.get("slot_id")
                or slot in result
                or value.asset_id != record.get("design_asset_id")
                or dimensions != (value.width_mm, value.depth_mm, value.height_mm)
            ):
                raise ValueError("可选物品绑定或几何不一致")
            result[slot] = value
        except (ValidationError, ValueError, TypeError) as exc:
            raise LayoutSolverError(
                "LAYOUT_SUPPLEMENTAL_INVALID",
                "可选物品生成快照无效，请重新准备",
                room_id=room_id,
            ) from exc
    return result
