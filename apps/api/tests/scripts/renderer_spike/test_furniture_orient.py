"""RENDER-001: authoritative furniture orientation math (no Blender needed).

Locks the fix for the v1–v4b blind-eval failures: the driver must place each
render_lod from the asset's calibrated native offset + the layout yaw (the same
two facts the mini-program preview uses), not by guessing off the LOD AABB.
"""

from __future__ import annotations

import pytest

from app.domains.design_assets.seed import SEED_FURNITURE_MODELS
from scripts.renderer_spike.blender_driver import (
    _clip_aabb_from_wall,
    declared_fit_ratio,
    declared_footprint_box,
    declared_unit_scale,
    furniture_world_yaw_deg,
    horizontal_fit_ratio,
)


@pytest.mark.parametrize(
    "offset, layout, expected",
    [
        (90, 0, 90),  # sofa, slot yaw 0
        (90, 90, 180),
        (180, 90, 270),
        (90, 270, 0),  # wraps mod 360
        (0, 0, 0),
        (0, 180, 180),  # bed / coffee table, slot yaw 180
    ],
)
def test_world_yaw_sums_offset_and_layout(offset: float, layout: float, expected: float) -> None:
    assert furniture_world_yaw_deg(offset, layout) == pytest.approx(expected)


def test_world_yaw_tolerates_none_and_missing() -> None:
    assert furniture_world_yaw_deg(None, None) == 0.0  # type: ignore[arg-type]
    assert furniture_world_yaw_deg(90, None) == 90.0  # type: ignore[arg-type]


def test_fit_ratio_preserves_aspect_per_axis() -> None:
    # Model long edge aligned to target long edge → uniform factor = 2 (×margin).
    assert horizontal_fit_ratio((2.0, 1.0), (4.0, 2.0), margin=1.0) == pytest.approx(2.0)
    assert horizontal_fit_ratio((2.0, 1.0), (4.0, 2.0), margin=0.96) == pytest.approx(1.92)
    # Non-matching aspect: per-axis min avoids overflowing the short slot edge.
    assert horizontal_fit_ratio((2.0, 1.0), (2.0, 2.0), margin=1.0) == pytest.approx(1.0)
    # Order-independent on each side (largest-edge fit does not assume axis order).
    assert horizontal_fit_ratio((1.0, 2.0), (2.0, 4.0), margin=1.0) == pytest.approx(2.0)


def test_fit_ratio_guards_degenerate_dims() -> None:
    # Zero/!finite model dim floors to 1e-4 instead of div-by-zero.
    assert horizontal_fit_ratio((0.0, 0.0), (1.0, 1.0), margin=1.0) == pytest.approx(1e4)


def test_declared_fit_ratio_uses_real_size_not_measured_aabb() -> None:
    # ratio = declared_target / measured_model (both metres). A clean model whose
    # measured extent equals its declared size → ratio ≈ 1 (×margin): the body keeps
    # its true size and is NOT squashed (the stray-geometry trap is avoided because
    # the divisor is the measured extent, not the declared size).
    assert declared_fit_ratio((2.0, 0.9), (2.0, 0.9), margin=1.0) == pytest.approx(1.0)
    assert declared_fit_ratio((2.0, 0.9), (2.0, 0.9), margin=0.98) == pytest.approx(0.98)
    # mm-model already normalised to metres (0.6×0.6) vs a 1.2 m declared footprint
    # → scale UP ≈ 2× so the body reaches its real size (the coffee-table case).
    assert declared_fit_ratio((0.6, 0.6), (1.2, 1.2), margin=1.0) == pytest.approx(2.0)
    # Per-axis min keeps the larger declared edge from overflowing the smaller
    # measured axis.
    assert declared_fit_ratio((1.0, 1.0), (2.0, 1.0), margin=1.0) == pytest.approx(1.0)


def test_declared_fit_ratio_falls_back_when_size_missing() -> None:
    assert declared_fit_ratio((2.0, 0.9), (0.0, 0.0)) is None
    assert declared_fit_ratio((2.0, 0.9), (2000.0, 0.0)) is None


def test_declared_unit_scale_is_unit_agnostic() -> None:
    # The three real seed models, each in a different native unit; declared_unit_scale
    # uses only the horizontal axes (yaw-independent, sorted desc) so a model whose
    # native up is "lying down" (the bed) still scales right.
    # sofa: native metres (raw ≈ declared_m) → ≈ 1
    sofa = declared_unit_scale((2.0, 0.66, 0.84), (2200.0, 922.0, 850.0), margin=1.0)
    assert sofa == pytest.approx(min(2.2 / 2.0, 0.922 / 0.84))
    # coffee table: native mm (raw ~600) → ~0.0015
    s = declared_unit_scale((625.85, 395.0, 599.6), (1200.0, 757.0, 450.0), margin=1.0)
    assert s == pytest.approx(min(1.2 / 625.85, 0.757 / 599.6))
    # bed: native ~decimetres; raw Z (12.78) is its LENGTH not height, so the
    # horizontal-only pairing maps it to declared depth → ~0.113, NOT the old cm 0.01
    s = declared_unit_scale((17.66, 5.67, 12.78), (2000.0, 1446.0, 900.0), margin=1.0)
    assert s == pytest.approx(min(2.0 / 17.66, 1.446 / 12.78))
    assert 0.10 < s < 0.12


def test_declared_unit_scale_falls_back_when_size_missing() -> None:
    assert declared_unit_scale((2.0, 0.66, 0.84), (0.0, 0.0, 0.0)) is None


# Calibrated native offsets MUST mirror the mini-program MODEL_OFFSETS table
# (apps/wechat-miniapp/miniprogram/lib/gltf/furniture-models.ts). The mini-program
# preview is the accepted-good reference; the render LOD must agree with it or the
# two views of the same SceneSpec diverge.
_EXPECTED_OFFSETS = {
    "closet_m34223": 90.0,
    "coffee_table_marina": 0.0,
    "designer_vessel_on_wooden_vanity_unit": 180.0,
    "dlx_-_wooden_sideboard": 90.0,
    "dining_set": 90.0,
    "double_bed_3": 0.0,
    "lamp": 0.0,
    "low_poly_bedside_table": 90.0,
    "sofa": 90.0,
    "toilet": 0.0,
    "tv_stand_merlin": 90.0,
}


def test_seed_offsets_mirror_miniapp_calibration() -> None:
    seed_offsets = {m.file: float(m.offset_deg) for m in SEED_FURNITURE_MODELS}
    assert seed_offsets == _EXPECTED_OFFSETS


def test_clip_aabb_from_wall_ignores_walls_beside_the_slot() -> None:
    # Regression for the sofa-collapse bug: the south wall spans the full room
    # width in X (overlapping the sofa's X range) but sits ~1.5 m south in Z, so it
    # does NOT overlap the slot in 3D. The old per-axis test carved the sofa's X
    # extent down to a 0.11 m sliver; with the 3D-overlap guard X is untouched and
    # only the genuinely-overlapping Z edge is nudged by the gap.
    lo = (1.55, 0.0, -0.3)
    hi = (2.45, 0.85, 1.9)
    center = (2.0, 0.425, 0.8)
    south_wall_lo = (1.4, 0.0, -0.06)
    south_wall_hi = (5.0, 2.8, 0.06)
    out_lo, out_hi = _clip_aabb_from_wall(
        lo, hi, center, south_wall_lo, south_wall_hi, gap=0.04
    )
    assert out_hi[0] - out_lo[0] == pytest.approx(0.9, abs=1e-6)  # X NOT collapsed
    assert out_lo[2] == pytest.approx(0.1, abs=1e-6)  # Z edge nudged past the wall


def test_clip_aabb_from_wall_still_clips_a_wall_through_the_slot() -> None:
    # A thin wall that truly passes through the slot (overlaps on all axes) must
    # still carve it — the guard only removes the false positives.
    lo = (1.55, 0.0, -0.3)
    hi = (2.45, 0.85, 1.9)
    center = (2.0, 0.425, 0.8)
    through_wall_lo = (1.9, 0.0, -0.3)
    through_wall_hi = (2.0, 0.85, 1.9)
    out_lo, _out_hi = _clip_aabb_from_wall(
        lo, hi, center, through_wall_lo, through_wall_hi, gap=0.04
    )
    # center.x (2.0) >= wall mid (1.95) → lower X pushed to wall hi + gap
    assert out_lo[0] == pytest.approx(2.04, abs=1e-6)


def test_declared_footprint_box_maps_width_depth_by_yaw() -> None:
    # yaw 0: local width→world X, local depth→world Z, height→Y, centred on c.
    lo, hi = declared_footprint_box((2.0, 0.5, 3.0), 0.0, 2200.0, 900.0, 850.0)
    assert (hi[0] - lo[0]) == pytest.approx(2.2)
    assert (hi[2] - lo[2]) == pytest.approx(0.9)
    assert (hi[1] - lo[1]) == pytest.approx(0.85)
    assert (lo[0] + hi[0]) / 2 == pytest.approx(2.0)
    # yaw 90: width/depth swap onto world axes (the sofa's mis-sized-proxy case).
    lo, hi = declared_footprint_box((2.0, 0.5, 3.0), 90.0, 2200.0, 900.0, 850.0)
    assert (hi[0] - lo[0]) == pytest.approx(0.9)
    assert (hi[2] - lo[2]) == pytest.approx(2.2)
    assert (hi[1] - lo[1]) == pytest.approx(0.85)
