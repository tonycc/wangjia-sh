"""RENDER-001 canonical furniture matrix and asset calibration tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.renderer_spike.furniture_authority import (
    calibrate_asset,
    canonical_world_matrix,
    multiply_matrix,
    source_world_matrix,
    transform_point,
    transform_vector,
)

ASSET_ROOT = (
    Path(__file__).resolve().parents[3]
    / "eval"
    / "renderer-fixtures"
    / "_asset-cache"
    / "furniture"
)


def test_column_major_matrix_composition_and_forward() -> None:
    world = canonical_world_matrix(
        origin_m=(3.0, 0.0, 2.0),
        forward_world=(-1.0, 0.0, 0.0),
    )
    assert transform_point(world, (0.0, 0.0, 0.0)) == pytest.approx((3.0, 0.0, 2.0))
    assert transform_vector(world, (0.0, 0.0, 1.0)) == pytest.approx(
        (-1.0, 0.0, 0.0), abs=1e-9
    )
    source_to_canonical = canonical_world_matrix(
        origin_m=(0.0, 0.0, 0.0),
        forward_world=(0.0, 0.0, 1.0),
    )
    assert source_world_matrix(world, source_to_canonical) == pytest.approx(
        multiply_matrix(world, source_to_canonical)
    )


@pytest.mark.skipif(not ASSET_ROOT.is_dir(), reason="seed GLB cache unavailable")
def test_audited_sofa_and_bed_frames_have_functional_dimensions() -> None:
    sofa = calibrate_asset(
        code="sofa",
        glb_path=ASSET_ROOT / "sofa.glb",
        declared_width_mm=2200.0,
        declared_depth_mm=922.5678,
        native_yaw_deg=0.0,
    )
    assert sofa.width_m == pytest.approx(2.2, abs=1e-5)
    assert sofa.depth_m == pytest.approx(0.9225678, abs=1e-5)
    assert sofa.canonical_bounds_min[1] == 0.0

    # The source bed's head→foot axis is +X. Audited -90° maps it to canonical
    # +Z, so width and functional depth are no longer reversed.
    bed = calibrate_asset(
        code="double_bed_3",
        glb_path=ASSET_ROOT / "double_bed_3.glb",
        declared_width_mm=2000.0,
        declared_depth_mm=1446.9695,
        native_yaw_deg=-90.0,
    )
    assert bed.width_m == pytest.approx(1.4469695, abs=1e-5)
    assert bed.depth_m == pytest.approx(2.0, abs=1e-5)
    assert bed.canonical_bounds_min[1] == 0.0


@pytest.mark.skipif(not ASSET_ROOT.is_dir(), reason="seed GLB cache unavailable")
def test_wardrobe_height_is_audited_before_layout() -> None:
    wardrobe = calibrate_asset(
        code="closet_m34223",
        glb_path=ASSET_ROOT / "closet_m34223.glb",
        declared_width_mm=1800.0,
        declared_depth_mm=807.5696,
        native_yaw_deg=0.0,
        max_height_mm=2400.0,
    )
    assert wardrobe.height_m == pytest.approx(2.4, abs=1e-5)
    assert wardrobe.width_m > 1.4
    assert wardrobe.depth_m < 0.7
