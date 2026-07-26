"""阶段 C 单对象局部修复区域与供应商无关请求契约。"""

from __future__ import annotations

from dataclasses import dataclass

from app.domains.rendering.instance_map import InstanceRecord
from app.domains.rendering.recovery_contracts import RepairRegionV1, canonical_recovery_sha256

REPAIR_PROMPT_VERSION = "repair-prompt-zh-v1"


class RepairRegionError(ValueError):
    pass


@dataclass(frozen=True)
class TypedRepairRequestV1:
    source_asset_content_hash: str
    region: RepairRegionV1
    prompt: str
    model_config_hash: str

    @property
    def input_hash(self) -> str:
        return canonical_recovery_sha256({
            "source_asset_content_hash": self.source_asset_content_hash,
            "region_hash": self.region.region_hash,
            "prompt": self.prompt,
            "model_config_hash": self.model_config_hash,
        })


def build_repair_region(
    record: InstanceRecord,
    *,
    source_asset_content_hash: str,
    source_width: int,
    source_height: int,
    instance_canvas_width: int | None = None,
    instance_canvas_height: int | None = None,
    observed_normalized_bbox: tuple[float, float, float, float] | None = None,
    protected_normalized_bboxes: tuple[tuple[float, float, float, float], ...] = (),
    padding_ratio: float = 0.08,
    min_area_ratio: float = 0.002,
    max_area_ratio: float = 0.55,
) -> RepairRegionV1:
    if record.bbox is None or record.visible_pixels <= 0:
        raise RepairRegionError("repair_region_instance_not_visible")
    if record.occlusion_ratio > 0.5:
        raise RepairRegionError("repair_region_instance_occluded")
    x1, y1, x2, y2 = record.bbox
    if source_width <= 0 or source_height <= 0:
        raise RepairRegionError("repair_region_invalid_canvas")
    canvas_width = instance_canvas_width or source_width
    canvas_height = instance_canvas_height or source_height
    if canvas_width <= 0 or canvas_height <= 0:
        raise RepairRegionError("repair_region_invalid_instance_canvas")
    normalized = (x1 / canvas_width, y1 / canvas_height, x2 / canvas_width, y2 / canvas_height)
    if observed_normalized_bbox is not None:
        normalized = (
            min(normalized[0], observed_normalized_bbox[0]),
            min(normalized[1], observed_normalized_bbox[1]),
            max(normalized[2], observed_normalized_bbox[2]),
            max(normalized[3], observed_normalized_bbox[3]),
        )
    padx = (normalized[2] - normalized[0]) * padding_ratio
    pady = (normalized[3] - normalized[1]) * padding_ratio
    normalized = (
        max(0.0, normalized[0] - padx), max(0.0, normalized[1] - pady),
        min(1.0, normalized[2] + padx), min(1.0, normalized[3] + pady),
    )
    if any(_intersects(normalized, protected) for protected in protected_normalized_bboxes):
        raise RepairRegionError("repair_region_intersects_protected_structure")
    px1, py1 = round(normalized[0] * source_width), round(normalized[1] * source_height)
    px2, py2 = round(normalized[2] * source_width), round(normalized[3] * source_height)
    area = (px2 - px1) * (py2 - py1) / (source_width * source_height)
    if not (min_area_ratio <= area <= max_area_ratio):
        raise RepairRegionError("repair_region_area_unsafe")
    return RepairRegionV1(
        target_object_id=record.slot_id, source="instance_expected",
        source_asset_content_hash=source_asset_content_hash,
        normalized_bbox=normalized,
        pixel_bbox=(px1, py1, px2, py2),
        source_width=source_width,
        source_height=source_height,
        padding_policy_version="repair-padding-v1",
    )


def _intersects(
    left: tuple[float, float, float, float], right: tuple[float, float, float, float]
) -> bool:
    horizontal = max(left[0], right[0]) < min(left[2], right[2])
    vertical = max(left[1], right[1]) < min(left[3], right[3])
    return horizontal and vertical


def build_typed_repair_request(
    *,
    source_asset_content_hash: str,
    region: RepairRegionV1,
    object_name: str,
    model_config_hash: str,
) -> TypedRepairRequestV1:
    prompt = (
        f"[{REPAIR_PROMPT_VERSION}] 仅在指定区域修复{object_name}，保持房间结构、"
        "开口、相机视角和区域外家具不变。"
    )
    return TypedRepairRequestV1(source_asset_content_hash, region, prompt, model_config_hash)
