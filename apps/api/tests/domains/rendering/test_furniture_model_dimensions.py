"""真实家具模型尺寸与默认朝向校正测试。"""

import pytest

from app.domains.rendering.furniture_model_dimensions import (
    oriented_model_dimensions,
    snapshot_model_dimensions_by_slot,
)


def test_oriented_model_dimensions_swaps_width_depth_at_ninety_degrees() -> None:
    dimensions = oriented_model_dimensions(
        width_mm=2000.0,
        depth_mm=1000.0,
        height_mm=800.0,
        default_orientation_deg=90.0,
    )

    assert dimensions is not None
    assert dimensions == pytest.approx((1000.0, 2000.0, 800.0), abs=1e-6)


def test_snapshot_model_dimensions_restores_pinned_asset_profile() -> None:
    records = [
        {
            "slot_id": "r1:primary:0",
            "room_id": "r1",
            "status": "resolved",
            "asset_width_mm": 2000.0,
            "asset_depth_mm": 1000.0,
            "asset_height_mm": 800.0,
            "default_orientation_deg": 90.0,
        },
        {
            "slot_id": "r2:primary:0",
            "room_id": "r2",
            "status": "resolved",
            "asset_width_mm": 3000.0,
            "asset_depth_mm": 1200.0,
            "asset_height_mm": 900.0,
            "default_orientation_deg": 0.0,
        },
    ]

    dimensions = snapshot_model_dimensions_by_slot(records, room_id="r1")

    assert set(dimensions) == {"r1:primary:0"}
    assert dimensions["r1:primary:0"] == pytest.approx(
        (1000.0, 2000.0, 800.0),
        abs=1e-6,
    )
