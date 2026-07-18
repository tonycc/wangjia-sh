"""SceneSpec canonical JSON 与 content_hash 确定性。"""

from __future__ import annotations

import copy

from app.domains.rendering.furniture_layout import FurnitureItem
from app.domains.scenes.builder import SceneSpecBuildInput, build_scene_spec
from app.domains.scenes.canonical import canonical_json, content_hash, hash_payload
from app.domains.scenes.schemas import SceneSpecV1
from tests.domains.scenes.conftest import (
    rect_room,
    rect_spatial_model,
    sample_layout,
)


def _build(**kwargs) -> SceneSpecV1:
    room = rect_room()
    model = rect_spatial_model(room=room)
    layout = sample_layout(room)
    inp = SceneSpecBuildInput(
        structure_snapshot_id="snap-1",
        structure_hash="struct-hash-1",
        spatial_model=model,
        target_room_id=room.id,
        furniture_layout=layout,
        **kwargs,
    )
    return build_scene_spec(inp)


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


def test_collection_order_does_not_change_hash() -> None:
    room = rect_room()
    model_a = rect_spatial_model(room=room, shuffle_openings=False)
    model_b = rect_spatial_model(room=room, shuffle_openings=True)
    layout = sample_layout(room)
    a = build_scene_spec(
        SceneSpecBuildInput(
            structure_snapshot_id="snap-1",
            structure_hash="struct-hash-1",
            spatial_model=model_a,
            target_room_id=room.id,
            furniture_layout=layout,
        )
    )
    b = build_scene_spec(
        SceneSpecBuildInput(
            structure_snapshot_id="snap-1",
            structure_hash="struct-hash-1",
            spatial_model=model_b,
            target_room_id=room.id,
            furniture_layout=layout,
        )
    )
    assert a.metadata.content_hash == b.metadata.content_hash


def test_polygon_point_order_changes_hash() -> None:
    room = rect_room()
    model = rect_spatial_model(room=room)
    # 旋转多边形点序（几何语义变化）
    rotated = copy.deepcopy(room)
    rotated = type(room)(
        id=room.id,
        name=room.name,
        room_type=room.room_type,
        area=room.area,
        polygon=room.polygon[1:] + room.polygon[:1],
    )
    model_rot = rect_spatial_model(room=rotated)
    layout = sample_layout(room)
    # layout origin 依 bbox，旋转点序后 bbox 不变；但 SceneSpec 多边形点序不同
    layout_rot = sample_layout(rotated)
    a = build_scene_spec(
        SceneSpecBuildInput(
            structure_snapshot_id="snap-1",
            structure_hash="struct-hash-1",
            spatial_model=model,
            target_room_id=room.id,
            furniture_layout=layout,
        )
    )
    b = build_scene_spec(
        SceneSpecBuildInput(
            structure_snapshot_id="snap-1",
            structure_hash="struct-hash-1",
            spatial_model=model_rot,
            target_room_id=rotated.id,
            furniture_layout=layout_rot,
        )
    )
    assert a.metadata.content_hash != b.metadata.content_hash


def test_furniture_move_changes_hash() -> None:
    room = rect_room()
    base_items = sample_layout(room).items
    moved = [
        FurnitureItem(
            slot_id=base_items[0].slot_id,
            name=base_items[0].name,
            role=base_items[0].role,
            x_mm=base_items[0].x_mm + 100,
            y_mm=base_items[0].y_mm,
            width_mm=base_items[0].width_mm,
            depth_mm=base_items[0].depth_mm,
            height_mm=base_items[0].height_mm,
            orientation_deg=base_items[0].orientation_deg,
        ),
        *base_items[1:],
    ]
    a = build_scene_spec(
        SceneSpecBuildInput(
            structure_snapshot_id="snap-1",
            structure_hash="struct-hash-1",
            spatial_model=rect_spatial_model(room=room),
            target_room_id=room.id,
            furniture_layout=sample_layout(room, items=list(base_items)),
        )
    )
    b = build_scene_spec(
        SceneSpecBuildInput(
            structure_snapshot_id="snap-1",
            structure_hash="struct-hash-1",
            spatial_model=rect_spatial_model(room=room),
            target_room_id=room.id,
            furniture_layout=sample_layout(room, items=moved),
        )
    )
    assert a.metadata.content_hash != b.metadata.content_hash


def test_furniture_orientation_and_revision_change_hash() -> None:
    room = rect_room()
    base = sample_layout(room)
    rotated_item = FurnitureItem(
        slot_id=base.items[0].slot_id,
        name=base.items[0].name,
        role=base.items[0].role,
        x_mm=base.items[0].x_mm,
        y_mm=base.items[0].y_mm,
        width_mm=base.items[0].width_mm,
        depth_mm=base.items[0].depth_mm,
        height_mm=base.items[0].height_mm,
        orientation_deg=base.items[0].orientation_deg + 45,
    )
    a = _build()
    b = build_scene_spec(
        SceneSpecBuildInput(
            structure_snapshot_id="snap-1",
            structure_hash="struct-hash-1",
            spatial_model=rect_spatial_model(room=room),
            target_room_id=room.id,
            furniture_layout=sample_layout(room, items=[rotated_item, *base.items[1:]]),
        )
    )
    c = build_scene_spec(
        SceneSpecBuildInput(
            structure_snapshot_id="snap-1",
            structure_hash="struct-hash-1",
            spatial_model=rect_spatial_model(room=room),
            target_room_id=room.id,
            furniture_layout=sample_layout(room, revision=1),
        )
    )
    assert a.metadata.content_hash != b.metadata.content_hash
    assert a.metadata.content_hash != c.metadata.content_hash


def test_camera_change_changes_hash() -> None:
    a = _build()
    b = _build(camera_xy=((1200.0, 1200.0), (3800.0, 2800.0)))
    assert a.metadata.content_hash != b.metadata.content_hash


def test_user_override_slots_change_hash() -> None:
    room = rect_room()
    layout = sample_layout(room)
    a = _build()
    b = _build(user_override_slot_ids=frozenset({layout.items[0].slot_id}))
    assert a.metadata.content_hash != b.metadata.content_hash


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
