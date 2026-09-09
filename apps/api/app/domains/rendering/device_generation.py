"""已审核设备的有界生成输入；不是新的类别目录，也不提供猜测尺寸。"""

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.domains.rendering.cp_sat_layout import LayoutSolverError

# 生成能力边界，类别定义和匹配仍来自唯一注册表。
GENERATED_DEVICE_CATEGORIES = frozenset(
    {
        "floor_lamp",
        "wall_lamp",
        "kitchen_wall_cabinet",
        "ceiling_lamp",
        "pendant_lamp",
        "table_lamp",
        "vanity",
        "cooktop",
        "kitchen_sink",
        "washbasin",
        "shower",
        "toilet",
        "washing_machine",
    }
)


class DeviceGenerationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    category_code: str
    width_mm: int = Field(gt=0)
    depth_mm: int = Field(gt=0)
    height_mm: int = Field(gt=0)
    source_slot_id: str | None = None

    @field_validator("category_code")
    @classmethod
    def _supported_category(cls, value: str) -> str:
        if value not in GENERATED_DEVICE_CATEGORIES:
            raise ValueError("类别尚无设备生成入口")
        return value

    def slot_id(self, room_id: str) -> str:
        return self.source_slot_id or f"{room_id}:device:{self.category_code}:0"


def snapshot_device_generation(
    records: list[dict],
    *,
    room_id: str,
) -> dict[str, DeviceGenerationInput]:
    result = {}
    for record in records:
        if record.get("room_id") != room_id or record.get("device_generation") is None:
            continue
        try:
            value = DeviceGenerationInput.model_validate(record["device_generation"])
            slot_id = value.slot_id(room_id)
            if (
                slot_id != record.get("slot_id")
                or slot_id in result
                or not slot_id.startswith(f"{room_id}:")
            ):
                raise ValueError("设备槽位不匹配或重复")
            result[slot_id] = value
        except (ValidationError, ValueError) as exc:
            raise LayoutSolverError(
                "LAYOUT_PLACEMENT_UNRESOLVED",
                "设备生成快照无效，请重新 prepare",
                room_id=room_id,
            ) from exc
    return result
