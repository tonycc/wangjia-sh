"""餐区候选纯几何回归；所有审核数据均为合成夹具。"""

import math
from dataclasses import replace

import pytest
from pydantic import ValidationError
from shapely import affinity
from shapely.geometry import Polygon, box

from app.domains.rendering.dining_groups import dining_chair_slot_id, dining_group_id
from app.domains.rendering.dining_seating import (
    DiningTableGeometry,
    DiningTableLeg,
    all_seat_indices,
    seating_variants,
)
from app.domains.rendering.furniture_layout import FurnitureItem, _item_polygon


def evidence(**changes):
    return DiningTableGeometry(
        **{
            "version": "dining-geometry-v1",
            "reviewed": True,
            "shape": "rectangle",
            "tabletop_underside_mm": 680.0,
            "legs": (),
            "chair_seat_height_mm": 450.0,
            "pullback_mm": 450.0,
            "tuck_mm": 100.0,
            "min_seats": 2,
            "max_seats": 8,
            **changes,
        }
    )


def table(**changes):
    return replace(
        FurnitureItem(
            slot_id="table:stable",
            name="名称不提供形状",
            role="dining",
            x_mm=0,
            y_mm=0,
            width_mm=1200,
            depth_mm=800,
            height_mm=750,
            orientation_deg=0,
        ),
        **changes,
    )


def generate(t=None, g=None, dimensions=(450, 450, 850), room_id="room"):
    return seating_variants(t or table(), dimensions, g or evidence(), room_id=room_id)


def test_rectangle_count_dimensions_priority_and_stable_deletion():
    variants = generate()
    assert [len(v.chairs) for v in variants] == [6, 5, 4, 3, 2]
    assert all_seat_indices(evidence()) == tuple(range(8))
    maximum = variants[0]
    assert [(c.x_mm, c.y_mm, c.orientation_deg) for c in maximum.chairs[:4]] == [
        (525, -225, 180),
        (-525, -225, 0),
        (525, 225, 180),
        (-525, 225, 0),
    ]
    assert [(c.x_mm, c.y_mm) for c in maximum.chairs[4:]] == [(0, 725), (0, -725)]
    for v in variants:
        assert v.chairs == maximum.chairs[: len(v.chairs)]
        assert v.seat_indices == tuple(range(len(v.chairs)))
        for index, chair in zip(v.seat_indices, v.chairs, strict=True):
            assert chair.slot_id == dining_chair_slot_id(
                dining_group_id("room", table().slot_id),
                index,
            )
            assert (chair.width_mm, chair.depth_mm, chair.height_mm) == (450, 450, 850)
            assert chair.required_category == "dining_chair"
    assert generate() == variants


@pytest.mark.parametrize("yaw", [0, 37, 90, 180, 270, -90, 450])
def test_rigid_rotation_and_pullback(yaw):
    original = generate()[0]
    moved = generate(table(x_mm=2100, y_mm=-900, orientation_deg=yaw))[0]
    for a, b, pull_a, pull_b in zip(
        original.chairs,
        moved.chairs,
        original.pullback_footprints,
        moved.pullback_footprints,
        strict=True,
    ):
        angle = math.radians(yaw)
        assert b.x_mm == pytest.approx(2100 + a.x_mm * math.cos(angle) - a.y_mm * math.sin(angle))
        assert b.y_mm == pytest.approx(-900 + a.x_mm * math.sin(angle) + a.y_mm * math.cos(angle))
        assert b.orientation_deg == pytest.approx((a.orientation_deg + yaw) % 360)
        transformed = affinity.translate(affinity.rotate(pull_a, yaw, origin=(0, 0)), 2100, -900)
        assert transformed.symmetric_difference(pull_b).area < 1e-6
        assert b.slot_id == a.slot_id


def test_depth_longer_than_width_uses_y_sides_first():
    variant = generate(table(width_mm=800, depth_mm=1200))[0]
    assert [c.orientation_deg for c in variant.chairs[:4]] == [270, 90, 270, 90]


def test_compact_actual_dimensions_and_minimum():
    assert generate(table(width_mm=400, depth_mm=400)) == []
    variants = generate(table(width_mm=600, depth_mm=500))
    assert len(variants[0].chairs) < 6
    assert generate(table(width_mm=600, depth_mm=500), evidence(min_seats=8)) == []
    assert len(generate(table(width_mm=4000, depth_mm=2000))[0].chairs) == 8


@pytest.mark.parametrize("limit", [1, 3, 5, 7, 8])
def test_odd_limits_and_bounded_variants(limit):
    variants = generate(table(width_mm=4000), evidence(min_seats=1, max_seats=limit))
    assert [len(v.chairs) for v in variants] == list(range(limit, 0, -1))


def test_leg_rejection_keeps_index_hole():
    leg = DiningTableLeg(x_mm=350, y_mm=-225, width_mm=100, depth_mm=100)
    variant = generate(g=evidence(legs=(leg,)))[0]
    assert 0 not in variant.seat_indices
    assert 1 in variant.seat_indices
    assert all_seat_indices(evidence(legs=(leg,))) == tuple(range(8))
    obstacle = box(300, -275, 400, -175)
    assert all(_item_polygon(c).intersection(obstacle).area < 1e-6 for c in variant.chairs)


def test_large_leg_can_reject_entire_group():
    leg = DiningTableLeg(x_mm=0, y_mm=0, width_mm=1200, depth_mm=800)
    assert generate(g=evidence(legs=(leg,))) == []


def test_rotated_leg_geometry_is_used():
    narrow = DiningTableLeg(x_mm=350, y_mm=-225, width_mm=20, depth_mm=160, orientation_deg=45)
    assert 0 not in generate(g=evidence(legs=(narrow,)))[0].seat_indices


def test_clearance_is_separate_backwards_and_cannot_hit_other_bodies():
    variant = generate()[0]
    for chair, clearance in zip(variant.chairs, variant.pullback_footprints, strict=True):
        assert clearance.area == pytest.approx(450 * 450)
        assert clearance.intersection(_item_polygon(chair)).area < 1e-6
        nx, ny = (
            math.cos(math.radians(chair.orientation_deg)),
            math.sin(math.radians(chair.orientation_deg)),
        )
        assert (
            (clearance.centroid.x - chair.x_mm) * nx + (clearance.centroid.y - chair.y_mm) * ny
        ) < 0
        assert all(clearance.intersection(_item_polygon(c)).area < 1e-6 for c in variant.chairs)
    assert all(p.is_empty for p in generate(g=evidence(pullback_mm=0))[0].pullback_footprints)


def test_tuck_is_bounded_by_evidence_and_chair_depth():
    for allowed in [0, 50, 1000]:
        c = generate(g=evidence(tuck_mm=allowed))[0].chairs[0]
        actual = table().depth_mm / 2 - (c.x_mm - c.depth_mm / 2)
        assert 0 <= actual <= allowed
        assert actual <= c.depth_mm / 2


@pytest.mark.parametrize("yaw", [0, 33, 90])
def test_round_variants_are_equiangular_face_table_and_collision_free(yaw):
    t = table(width_mm=1400, depth_mm=1400, orientation_deg=yaw, x_mm=300, y_mm=700)
    variants = generate(t, evidence(shape="round"))
    assert [len(v.chairs) for v in variants] == list(range(8, 1, -1))
    for v in variants:
        count = len(v.chairs)
        for i, chair in enumerate(v.chairs):
            angle = math.radians(yaw + i * 360 / count)
            assert chair.x_mm == pytest.approx(300 + 825 * math.cos(angle))
            assert chair.y_mm == pytest.approx(700 + 825 * math.sin(angle))
            assert chair.orientation_deg == pytest.approx((yaw + i * 360 / count + 180) % 360)
            for other in v.chairs[i + 1 :]:
                assert _item_polygon(chair).intersection(_item_polygon(other)).area < 1e-6


def test_round_frontage_limits_seats_and_rejects_ellipse():
    variants = generate(table(width_mm=500, depth_mm=500), evidence(shape="round", tuck_mm=0))
    assert len(variants[0].chairs) == 2
    assert generate(table(width_mm=400, depth_mm=400), evidence(shape="round")) == []
    with pytest.raises(ValueError, match="圆桌"):
        generate(g=evidence(shape="round"))


@pytest.mark.parametrize(
    "changes",
    [
        {"reviewed": False},
        {"reviewed": 1},
        {"version": "unknown"},
        {"shape": "unknown"},
        {"shape": "dining_table"},
        {"max_seats": 9},
        {"max_seats": True},
        {"min_seats": 0},
        {"min_seats": 4, "max_seats": 2},
        {"legs": []},
        {"pullback_mm": -1},
        {"tuck_mm": float("nan")},
        {"chair_seat_height_mm": 680},
        {"tabletop_underside_mm": float("inf")},
        {"unknown": 1},
    ],
)
def test_evidence_rejects_unknown_unreviewed_or_invalid(changes):
    with pytest.raises(ValidationError):
        evidence(**changes)


@pytest.mark.parametrize(
    "field",
    ["version", "reviewed", "shape", "legs", "chair_seat_height_mm", "tabletop_underside_mm"],
)
def test_missing_evidence_refused(field):
    payload = evidence().model_dump()
    del payload[field]
    with pytest.raises(ValidationError):
        DiningTableGeometry.model_validate(payload)


def test_nested_immutability_and_json_round_trip():
    leg = DiningTableLeg(x_mm=0, y_mm=0, width_mm=100, depth_mm=100)
    g = evidence(legs=(leg,))
    with pytest.raises(ValidationError):
        g.tuck_mm = 0
    with pytest.raises(ValidationError):
        g.legs[0].width_mm = 1000
    assert DiningTableGeometry.model_validate_json(g.model_dump_json()) == g
    with pytest.raises(ValidationError):
        generate(g=g.model_copy(update={"reviewed": False}))


@pytest.mark.parametrize(
    "dimensions",
    [
        (0, 450, 800),
        (450, -1, 800),
        (450, 450, float("inf")),
        (450, 450, 400),
        [450, 450, 800],
        (True, 450, 800),
    ],
)
def test_invalid_real_dimensions(dimensions):
    with pytest.raises(ValueError):
        generate(dimensions=dimensions)


def test_height_mismatch_missing_geometry_and_room_identity():
    with pytest.raises(ValueError):
        generate(table(height_mm=650))
    with pytest.raises(ValueError):
        seating_variants(table(), (450, 450, 850), None, room_id="room")
    with pytest.raises(ValueError):
        generate(room_id=" ")
    assert generate(room_id="other")[0].chairs[0].slot_id != generate()[0].chairs[0].slot_id


def test_concave_room_and_external_clearance_are_caller_responsibility():
    variant = generate()[0]
    room = Polygon([(-2000, -2000), (2000, -2000), (2000, 0), (0, 0), (0, 2000), (-2000, 2000)])
    assert any(not room.covers(_item_polygon(c)) for c in variant.chairs)
    obstacle = variant.pullback_footprints[0].centroid.buffer(20)
    assert all(obstacle.intersection(_item_polygon(c)).area == 0 for c in variant.chairs)
    assert obstacle.intersects(variant.pullback_footprints[0])
