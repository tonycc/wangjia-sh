import math

import pytest
from pydantic import ValidationError

from app.domains.rendering.dining_groups import (
    DiningGroup,
    DiningGroupMove,
    dining_chair_slot_id,
    dining_group_id,
    propose_dining_group_move,
)


def group_payload():
    group_id = dining_group_id("room:1", "existing:central:0")
    table = dict(
        slot_id="existing:central:0",
        required_category="dining_table",
        status="selected",
        x_mm=1000.0,
        y_mm=2000.0,
        orientation_deg=0.0,
        width_mm=1200.0,
        depth_mm=700.0,
        height_mm=750.0,
    )
    chairs = tuple(
        dict(
            slot_id=dining_chair_slot_id(group_id, index),
            required_category="dining_chair",
            parent_slot_id=table["slot_id"],
            seat_index=index,
            status=status,
            x_mm=1000.0,
            y_mm=y,
            orientation_deg=angle,
            width_mm=450.0,
            depth_mm=500.0,
            height_mm=900.0,
        )
        for index, status, y, angle in [
            (0, "selected", 2600.0, 270.0),
            (3, "skipped", 1400.0, 90.0),
        ]
    )
    return dict(
        group_id=group_id,
        room_id="room:1",
        table_slot_id=table["slot_id"],
        zone_id="stable-zone",
        zone_type_code="dining",
        spatial_context_hash="context-v1",
        layout_revision=2,
        mode="independent",
        members=(table, *chairs),
    )


def test_identity_is_structured_and_not_ambiguous():
    assert dining_group_id("a:b", "c") != dining_group_id("a", "b:c")
    assert dining_group_id("a", "b") == dining_group_id("a", "b")


def test_snapshot_roundtrip_preserves_skipped_seats_and_order_independence():
    payload = group_payload()
    group = DiningGroup.model_validate(payload)
    restored = DiningGroup.model_validate_json(group.model_dump_json())
    assert restored == group
    payload["members"] = tuple(reversed(payload["members"]))
    assert DiningGroup.model_validate(payload).canonical_payload() == group.canonical_payload()
    assert [m["seat_index"] for m in group.canonical_payload()["members"]] == [None, 0, 3]


@pytest.mark.parametrize(
    "change",
    [
        {"group_id": "wrong"},
        {"room_id": "other"},
        {"zone_id": None},
        {"zone_type_code": "living"},
        {"layout_revision": -1},
        {"layout_revision": True},
        {"spatial_context_hash": " "},
        {"mode": "complete_set"},
        {"members": ()},
        {"contract_version": "future"},
        {"unexpected": True},
    ],
)
def test_invalid_group_rejected(change):
    with pytest.raises(ValidationError):
        DiningGroup.model_validate(group_payload() | change)


@pytest.mark.parametrize(
    "change",
    [
        {"parent_slot_id": "foreign"},
        {"seat_index": 1},
        {"slot_id": "foreign"},
        {"required_category": "chair"},
        {"required_category": "dining_table"},
        {"seat_index": -1},
        {"seat_index": True},
        {"parent_slot_id": None},
        {"width_mm": 0},
        {"depth_mm": -1},
        {"height_mm": math.inf},
        {"x_mm": math.nan},
        {"orientation_deg": math.inf},
        {"status": "unknown"},
    ],
)
def test_invalid_member_rejected(change):
    payload = group_payload()
    table, chair, skipped = payload["members"]
    payload["members"] = (table, chair | change, skipped)
    with pytest.raises(ValidationError):
        DiningGroup.model_validate(payload)


def test_orphan_and_duplicate_chairs_rejected():
    payload = group_payload()
    table, chair, skipped = payload["members"]
    for members in [
        (chair, skipped),
        (table, chair, chair),
        (table | {"status": "skipped"}, chair),
    ]:
        with pytest.raises(ValidationError):
            DiningGroup.model_validate(payload | {"members": members})


def test_complete_set_is_explicit_and_legacy_dining_is_not_guessed():
    payload = group_payload()
    table = payload["members"][0]
    valid = payload | {
        "mode": "complete_set",
        "members": (table | {"required_category": "dining_set"},),
    }
    assert len(DiningGroup.model_validate(valid).members) == 1
    for category in ["dining", "dining_table"]:
        with pytest.raises(ValidationError):
            DiningGroup.model_validate(
                valid | {"members": (table | {"required_category": category},)}
            )


def test_missing_zone_is_explicit_and_missing_group_is_not_legacy_migration():
    assert (
        DiningGroup.model_validate(
            group_payload() | {"zone_id": None, "zone_type_code": None}
        ).zone_id
        is None
    )
    with pytest.raises(ValidationError):
        DiningGroup.model_validate({"members": group_payload()["members"]})


@pytest.mark.parametrize("angle", [0.0, 90.0, -90.0, 180.0, 360.0, 37.5])
def test_group_move_rotates_every_member_without_scaling_or_reindexing(angle):
    group = DiningGroup.model_validate(group_payload())
    move = DiningGroupMove(
        expected_layout_revision=2,
        expected_spatial_context_hash="context-v1",
        table_x_mm=3000.0,
        table_y_mm=4000.0,
        table_orientation_deg=angle,
    )
    result = propose_dining_group_move(group, move)
    assert result.layout_revision == group.layout_revision
    assert result.group_id == group.group_id
    for original, moved in zip(group.members, result.members, strict=True):
        assert moved.slot_id == original.slot_id
        assert moved.status == original.status
        assert (moved.width_mm, moved.depth_mm, moved.height_mm) == (
            original.width_mm,
            original.depth_mm,
            original.height_mm,
        )
        assert math.hypot(moved.x_mm - 3000, moved.y_mm - 4000) == pytest.approx(
            abs(original.y_mm - 2000)
        )
        assert moved.orientation_deg == pytest.approx((original.orientation_deg + angle) % 360)
    if angle == 90:
        assert (result.members[1].x_mm, result.members[1].y_mm) == pytest.approx((2400, 4000))
    assert group.members[0].x_mm == 1000


@pytest.mark.parametrize("revision,context", [(1, "context-v1"), (3, "context-v1"), (2, "changed")])
def test_stale_move_requires_reconfirmation(revision, context):
    move = DiningGroupMove(
        expected_layout_revision=revision,
        expected_spatial_context_hash=context,
        table_x_mm=0.0,
        table_y_mm=0.0,
        table_orientation_deg=0.0,
    )
    with pytest.raises(ValueError, match="重新确认"):
        propose_dining_group_move(DiningGroup.model_validate(group_payload()), move)


@pytest.mark.parametrize("index", [-1, True, 1.5, "1"])
def test_invalid_seat_identity_rejected(index):
    with pytest.raises(ValueError):
        dining_chair_slot_id("group", index)


def test_inverse_move_restores_nonzero_initial_orientation():
    payload = group_payload()
    payload["members"] = tuple(
        member | {"orientation_deg": member["orientation_deg"] + 21.5}
        for member in payload["members"]
    )
    group = DiningGroup.model_validate(payload)
    common = dict(expected_layout_revision=2, expected_spatial_context_hash="context-v1")
    moved = propose_dining_group_move(
        group,
        DiningGroupMove(
            **common,
            table_x_mm=-320.0,
            table_y_mm=700.0,
            table_orientation_deg=-118.3,
        ),
    )
    restored = propose_dining_group_move(
        moved,
        DiningGroupMove(
            **common,
            table_x_mm=1000.0,
            table_y_mm=2000.0,
            table_orientation_deg=21.5,
        ),
    )
    for original, final in zip(group.members, restored.members, strict=True):
        assert (final.x_mm, final.y_mm, final.orientation_deg) == pytest.approx(
            (original.x_mm, original.y_mm, original.orientation_deg)
        )


def test_group_and_members_are_immutable():
    group = DiningGroup.model_validate(group_payload())
    with pytest.raises(ValidationError):
        group.layout_revision = 4
    with pytest.raises(ValidationError):
        group.members[0].x_mm = 0


def test_move_overflow_is_rejected_instead_of_freezing_infinity():
    payload = group_payload()
    table, chair, skipped = payload["members"]
    payload["members"] = (table | {"x_mm": -1e308}, chair | {"x_mm": 1e308}, skipped)
    group = DiningGroup.model_validate(payload)
    move = DiningGroupMove(
        expected_layout_revision=2,
        expected_spatial_context_hash="context-v1",
        table_x_mm=0.0,
        table_y_mm=0.0,
        table_orientation_deg=0.0,
    )
    with pytest.raises(ValidationError):
        propose_dining_group_move(group, move)
