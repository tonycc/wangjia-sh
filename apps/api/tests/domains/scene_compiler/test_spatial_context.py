"""SEM-LAYOUT-002：规范空间类型、功能区与上下文身份。"""

from app.domains.scene_compiler.spatial_context import (
    normalize_room_type,
    normalize_spatial_context,
    normalize_zone_type,
)


def test_room_type_normalization_does_not_treat_dining_as_living() -> None:
    assert normalize_room_type("餐厅") == "dining"
    assert normalize_room_type("客餐厅") == "living_dining"
    assert normalize_room_type("living_room") == "living"


def test_context_hash_is_room_and_zone_scoped() -> None:
    dining = normalize_spatial_context(
        room_id="room-1",
        room_type="餐厅",
        zone_type="就餐区",
        condition_source="structure_snapshot",
        condition_version="v1",
    )
    other_room = normalize_spatial_context(
        room_id="room-2",
        room_type="餐厅",
        zone_type="就餐区",
        condition_source="structure_snapshot",
        condition_version="v1",
    )
    assert dining.room_type_code == "dining"
    assert dining.zone_type_code == "dining"
    assert dining.zone_id == "room-1:dining"
    assert dining.content_hash != other_room.content_hash


def test_unknown_zone_is_neutral_and_does_not_invent_identity() -> None:
    context = normalize_spatial_context(
        room_id="room-1",
        room_type="书房",
        zone_type="未登记功能区",
    )
    assert context.room_type_code == "study"
    assert context.zone_type_code is None
    assert context.zone_id is None
    assert normalize_zone_type("general") is None
