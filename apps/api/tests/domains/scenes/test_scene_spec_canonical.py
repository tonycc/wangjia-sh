"""SceneSpec canonical JSON 与 content_hash 确定性。"""

from __future__ import annotations

from app.domains.scenes.canonical import canonical_json, content_hash, hash_payload
from tests.helpers.frozen_scene import frozen_scene


def _build(**kwargs):
    spec = frozen_scene("rect_room_current")
    if kwargs:
        from app.domains.scenes.validation import validate_scene_spec

        spec.design.style_kit = kwargs["style_kit_config"]
        spec.metadata.style_kit_revision = kwargs["style_kit_revision"]
        spec.metadata.style_kit_content_hash = kwargs["style_kit_content_hash"]
        spec.metadata.content_hash = None
        validate_scene_spec(spec)
    return spec


def test_same_input_same_canonical_and_hash() -> None:
    a = _build()
    b = _build()
    assert canonical_json(a) == canonical_json(b)
    assert a.metadata.content_hash == b.metadata.content_hash
    assert content_hash(a) == a.metadata.content_hash


def test_content_hash_excluded_from_payload() -> None:
    spec = _build()
    payload = hash_payload(spec)
    assert "content_hash" not in payload["metadata"]


def test_negative_zero_same_hash_as_positive_zero() -> None:
    from app.domains.scenes.canonical import quantize_floats

    assert quantize_floats(-0.0) == 0.0
    assert quantize_floats(-0.0) is not True  # keep float
    payload_pos = quantize_floats({"x": 0.0})
    payload_neg = quantize_floats({"x": -0.0})
    assert payload_pos == payload_neg
    import json

    assert json.dumps(payload_pos) == json.dumps(payload_neg)


def test_non_finite_float_rejected_by_canonical() -> None:
    import math

    import pytest

    from app.domains.scenes.canonical import CanonicalError, quantize_floats

    with pytest.raises(CanonicalError):
        quantize_floats(math.nan)
    with pytest.raises(CanonicalError):
        quantize_floats(math.inf)


def test_half_away_from_zero_not_bankers_rounding() -> None:
    """1.2345 在 Python round(,3)=1.234；契约要求 half-away-from-zero → 1.235。"""
    from app.domains.scenes.canonical import round_half_away_from_zero

    assert round(1.2345, 3) == 1.234  # 宿主银行家舍入对照
    assert round_half_away_from_zero(1.2345, 3) == 1.235
    assert round_half_away_from_zero(1.2344, 3) == 1.234
    assert round_half_away_from_zero(-1.2345, 3) == -1.235
    assert round_half_away_from_zero(-0.0, 3) == 0.0


def test_canonical_json_is_stable_byte_string() -> None:
    text = canonical_json(_build())
    assert "\n" not in text
    assert text == canonical_json(_build())
    # 映射键已排序：metadata 中 canonical_rules_version 应出现在 content 相关字段稳定位置
    assert '"canonical_rules_version":"scene-canonical-v1"' in text


def test_new_style_kit_optional_nones_omitted_from_canonical() -> None:
    """STYLE-001 新增字段为 None 时不得出现在 canonical，以免改变历史 hash。"""
    spec = _build()
    payload = hash_payload(spec)
    assert "style_kit" not in payload["design"]
    assert "style_kit_revision" not in payload["metadata"]
    assert "style_kit_content_hash" not in payload["metadata"]
    # 既有可空字段仍保留 null
    assert "style_prompt_config" in payload["design"]
    text = canonical_json(spec)
    assert '"style_kit"' not in text
    assert "style_kit_revision" not in text


def test_style_kit_presence_changes_content_hash() -> None:
    from app.domains.styles.style_kit import (
        default_style_kit_for_code,
        style_kit_content_hash,
    )

    base = _build()
    kit = default_style_kit_for_code("modern_minimal")
    with_kit = _build(
        style_kit_config=kit.model_dump(mode="python"),
        style_kit_revision=1,
        style_kit_content_hash=style_kit_content_hash(kit),
    )
    assert with_kit.design.style_kit is not None
    assert with_kit.metadata.style_kit_revision == 1
    assert content_hash(with_kit) != content_hash(base)
    assert '"style_kit"' in canonical_json(with_kit)


def test_scene_spec_rejects_forged_or_incomplete_style_kit() -> None:
    import pytest

    from app.domains.scenes.validation import SceneSpecValidationError
    from app.domains.styles.style_kit import (
        default_style_kit_for_code,
        style_kit_content_hash,
    )

    kit = default_style_kit_for_code("modern_minimal")
    digest = style_kit_content_hash(kit)

    with pytest.raises(SceneSpecValidationError) as incomplete:
        _build(
            style_kit_config=kit.model_dump(mode="python"),
            style_kit_revision=1,
            style_kit_content_hash=None,
        )
    assert incomplete.value.code == "incomplete_style_kit"

    with pytest.raises(SceneSpecValidationError) as forged:
        _build(
            style_kit_config=kit.model_dump(mode="python"),
            style_kit_revision=1,
            style_kit_content_hash="0" * 64,
        )
    assert forged.value.code == "style_kit_hash_mismatch"

    drifted = kit.model_copy(
        update={
            "lighting_rig": kit.lighting_rig.model_copy(update={"intensity": 0.42}),
        }
    )
    with pytest.raises(SceneSpecValidationError) as mismatch:
        _build(
            style_kit_config=drifted.model_dump(mode="python"),
            style_kit_revision=1,
            style_kit_content_hash=digest,
        )
    assert mismatch.value.code == "style_kit_hash_mismatch"


def test_collection_order_preserves_hash_but_geometry_and_pose_do_not():
    base = _build()
    changed = base.model_copy(deep=True)
    changed.structure.walls.reverse()
    changed.structure.openings.reverse()
    changed.design.furniture_instances.reverse()
    assert content_hash(changed) == content_hash(base)
    changed.structure.rooms[0].polygon.reverse()
    assert content_hash(changed) != content_hash(base)
    changed = base.model_copy(deep=True)
    changed.design.furniture_instances[0].orientation_deg += 90
    assert content_hash(changed) != content_hash(base)
    changed = base.model_copy(deep=True)
    changed.design.furniture_instances[0].x_mm += 10
    changed.design.furniture_instances[0].world_x_mm += 10
    assert content_hash(changed) != content_hash(base)
