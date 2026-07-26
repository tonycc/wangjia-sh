"""阶段 C C3：单对象 bbox 区域构建与类型化 repair 请求测试。

覆盖画布坐标转换、expected/observed 并集、padding/clamp/取整、面积与
保护区 unsafe 判定、版本化中文 prompt、repair input hash 与 region hash 的稳定性。
不调用供应商。
"""

from __future__ import annotations

import pytest

from app.domains.rendering.instance_map import InstanceRecord
from app.domains.rendering.repair import (
    REPAIR_PROMPT_VERSION,
    RepairRegionError,
    build_repair_region,
    build_typed_repair_request,
)


def _hash(letter: str) -> str:
    return letter * 64


def _record(
    bbox: tuple[int, int, int, int] | None = (200, 300, 800, 900),
    visible_pixels: int = 6000,
    occlusion_ratio: float = 0.1,
) -> InstanceRecord:
    return InstanceRecord(
        slot_id="slot-sofa-1",
        name="三人沙发",
        role="sofa",
        color=(10, 20, 30),
        bbox=bbox,
        visible_pixels=visible_pixels,
        ideal_visible_pixels=6500,
        occlusion_ratio=occlusion_ratio,
    )


# ---------------------------------------------------------------------------
# 画布坐标转换与取整
# ---------------------------------------------------------------------------


def test_region_uses_instance_canvas_for_normalization() -> None:
    # 实例图与源候选同尺寸时，normalized = bbox / canvas。
    region = build_repair_region(
        _record(), source_asset_content_hash=_hash("a"),
        source_width=2048, source_height=2048,
        instance_canvas_width=2048, instance_canvas_height=2048,
        padding_ratio=0.0,
    )
    # bbox (200,300,800,900) / 2048
    assert region.normalized_bbox == pytest.approx(
        (200 / 2048, 300 / 2048, 800 / 2048, 900 / 2048)
    )
    assert region.pixel_bbox == (200, 300, 800, 900)
    assert region.coordinate_space == "source_candidate_normalized_v1"


def test_region_rescales_when_instance_canvas_differs_from_source() -> None:
    # 实例图 1024 画布、源候选 2048 画布：归一化用 1024，像素映射到 2048。
    region = build_repair_region(
        _record(bbox=(100, 150, 400, 450)),
        source_asset_content_hash=_hash("a"),
        source_width=2048, source_height=2048,
        instance_canvas_width=1024, instance_canvas_height=1024,
        padding_ratio=0.0,
    )
    assert region.normalized_bbox == pytest.approx(
        (100 / 1024, 150 / 1024, 400 / 1024, 450 / 1024)
    )
    # 归一化坐标 × 2048
    assert region.pixel_bbox == (200, 300, 800, 900)


def test_region_defaults_instance_canvas_to_source_canvas() -> None:
    region = build_repair_region(
        _record(), source_asset_content_hash=_hash("a"),
        source_width=2048, source_height=2048,
        padding_ratio=0.0,
    )
    assert region.pixel_bbox == (200, 300, 800, 900)


def test_padding_expands_then_clamps_to_frame() -> None:
    # 贴边 bbox：padding 后不得越界。
    region = build_repair_region(
        _record(bbox=(0, 0, 100, 100), visible_pixels=10000),
        source_asset_content_hash=_hash("a"),
        source_width=2048, source_height=2048,
        padding_ratio=0.5,
    )
    x1, y1, x2, y2 = region.pixel_bbox
    assert x1 == 0 and y1 == 0
    assert x2 > 100 and y2 > 100
    assert 0 <= x1 < x2 <= 2048 and 0 <= y1 < y2 <= 2048


def test_observed_union_expands_region() -> None:
    base = build_repair_region(
        _record(), source_asset_content_hash=_hash("a"),
        source_width=2048, source_height=2048, padding_ratio=0.0,
    )
    union = build_repair_region(
        _record(), source_asset_content_hash=_hash("a"),
        source_width=2048, source_height=2048, padding_ratio=0.0,
        observed_normalized_bbox=(0.08, 0.13, 0.45, 0.5),
    )
    # 并集应包含原 expected bbox。
    assert union.normalized_bbox[0] <= base.normalized_bbox[0]
    assert union.normalized_bbox[1] <= base.normalized_bbox[1]
    assert union.normalized_bbox[2] >= base.normalized_bbox[2]
    assert union.normalized_bbox[3] >= base.normalized_bbox[3]
    # observed 把 x1 向外扩、x2 保持 expected 右缘。
    assert union.normalized_bbox[0] < base.normalized_bbox[0]


# ---------------------------------------------------------------------------
# unsafe region 判定
# ---------------------------------------------------------------------------


def test_invisible_instance_rejected() -> None:
    with pytest.raises(RepairRegionError, match="not_visible"):
        build_repair_region(
            _record(bbox=None, visible_pixels=0),
            source_asset_content_hash=_hash("a"),
            source_width=2048, source_height=2048,
        )


def test_occluded_instance_rejected() -> None:
    with pytest.raises(RepairRegionError, match="occluded"):
        build_repair_region(
            _record(occlusion_ratio=0.9),
            source_asset_content_hash=_hash("a"),
            source_width=2048, source_height=2048,
        )


def test_protected_structure_intersection_rejected() -> None:
    with pytest.raises(RepairRegionError, match="intersects_protected"):
        build_repair_region(
            _record(),
            source_asset_content_hash=_hash("a"),
            source_width=2048, source_height=2048,
            padding_ratio=0.0,
            protected_normalized_bboxes=((0.3, 0.3, 0.5, 0.5),),
        )


def test_area_outside_safe_band_rejected() -> None:
    # 过小（< min_area_ratio）。
    with pytest.raises(RepairRegionError, match="area_unsafe"):
        build_repair_region(
            _record(bbox=(1000, 1000, 1010, 1010), visible_pixels=100),
            source_asset_content_hash=_hash("a"),
            source_width=2048, source_height=2048,
            padding_ratio=0.0, min_area_ratio=0.002,
        )


def test_invalid_canvas_rejected() -> None:
    with pytest.raises(RepairRegionError, match="invalid_canvas"):
        build_repair_region(
            _record(), source_asset_content_hash=_hash("a"),
            source_width=0, source_height=2048,
        )


# ---------------------------------------------------------------------------
# 类型化请求、prompt 与 hash
# ---------------------------------------------------------------------------


def test_typed_request_prompt_is_versioned_and_object_scoped() -> None:
    region = build_repair_region(
        _record(), source_asset_content_hash=_hash("a"),
        source_width=2048, source_height=2048,
    )
    request = build_typed_repair_request(
        source_asset_content_hash=_hash("a"),
        region=region, object_name="三人沙发", model_config_hash=_hash("b"),
    )
    assert REPAIR_PROMPT_VERSION in request.prompt
    assert "三人沙发" in request.prompt
    assert "保持" in request.prompt and "不变" in request.prompt


def test_repair_input_hash_covers_source_region_prompt_and_model() -> None:
    region = build_repair_region(
        _record(), source_asset_content_hash=_hash("a"),
        source_width=2048, source_height=2048,
    )
    base = build_typed_repair_request(
        source_asset_content_hash=_hash("a"),
        region=region, object_name="三人沙发", model_config_hash=_hash("b"),
    )
    # 同输入 → 同 hash（幂等）。
    same = build_typed_repair_request(
        source_asset_content_hash=_hash("a"),
        region=region, object_name="三人沙发", model_config_hash=_hash("b"),
    )
    assert base.input_hash == same.input_hash
    # 模型配置变化 → hash 变化。
    other_model = build_typed_repair_request(
        source_asset_content_hash=_hash("a"),
        region=region, object_name="三人沙发", model_config_hash=_hash("c"),
    )
    assert base.input_hash != other_model.input_hash


def test_region_hash_is_deterministic() -> None:
    first = build_repair_region(
        _record(), source_asset_content_hash=_hash("a"),
        source_width=2048, source_height=2048,
    )
    second = build_repair_region(
        _record(), source_asset_content_hash=_hash("a"),
        source_width=2048, source_height=2048,
    )
    assert first.region_hash == second.region_hash
    assert len(first.region_hash) == 64
