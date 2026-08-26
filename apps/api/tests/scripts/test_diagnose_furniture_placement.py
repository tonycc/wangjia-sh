"""diagnose_furniture_placement 纯逻辑测试。"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.diagnose_furniture_placement import (  # noqa: E402
    _compare_layout_to_frozen_spec,
    _compare_layout_to_manifest_nodes,
    _layout_world_position,
)


def test_layout_world_position_plan_y_maps_to_world_z():
    pos = _layout_world_position(1000.0, 2000.0, 500.0, 300.0, 45.0)
    assert pos["world_x_mm"] == 1500.0
    assert pos["world_z_mm"] == 2300.0
    assert pos["orientation_deg"] == 45.0


def test_compare_layout_to_manifest_detects_mismatch():
    room = SimpleNamespace(
        room_id="r1",
        origin_world_x=0.0,
        origin_world_y=0.0,
        items=[
            SimpleNamespace(
                slot_id="sofa-1",
                x_mm=1000.0,
                y_mm=2000.0,
                orientation_deg=0.0,
            )
        ],
    )
    node = SimpleNamespace(
        semantic_id="sofa-1",
        kind="furniture_proxy",
        world_x_mm=1000.0,
        world_z_mm=2000.0,
        orientation_deg=90.0,  # 典型客户端少加 default_orientation 时会差 90°
        extras={},
    )
    findings = _compare_layout_to_manifest_nodes([room], [node], room_id="r1")
    assert any(f.code == "layout_manifest_position_mismatch" for f in findings)


def test_compare_layout_to_manifest_reports_extra_nodes():
    room = SimpleNamespace(
        room_id="r1",
        origin_world_x=0.0,
        origin_world_y=0.0,
        items=[
            SimpleNamespace(
                slot_id="sofa-1",
                x_mm=1000.0,
                y_mm=2000.0,
                orientation_deg=0.0,
            )
        ],
    )
    nodes = [
        SimpleNamespace(
            semantic_id="sofa-1",
            kind="furniture_proxy",
            world_x_mm=1000.0,
            world_z_mm=2000.0,
            orientation_deg=0.0,
            extras={},
        ),
        SimpleNamespace(
            semantic_id="stale-chair",
            kind="furniture_proxy",
            world_x_mm=500.0,
            world_z_mm=500.0,
            orientation_deg=0.0,
            extras={},
        ),
    ]
    findings = _compare_layout_to_manifest_nodes([room], nodes, room_id="r1")
    assert any(f.code == "manifest_extra_furniture_node" for f in findings)
    extra = next(f for f in findings if f.code == "manifest_extra_furniture_node")
    assert extra.details["slot_ids"] == ["stale-chair"]


def test_compare_layout_to_frozen_spec_reports_missing_slots():
    room = SimpleNamespace(
        room_id="r1",
        origin_world_x=0.0,
        origin_world_y=0.0,
        items=[
            SimpleNamespace(
                slot_id="sofa-1",
                x_mm=1000.0,
                y_mm=2000.0,
                orientation_deg=0.0,
            ),
            SimpleNamespace(
                slot_id="table-1",
                x_mm=500.0,
                y_mm=500.0,
                orientation_deg=90.0,
            ),
        ],
    )
    layout = SimpleNamespace(
        layout_revision=0,
        structure_hash="hash-1",
        rooms=[room],
    )
    spec = {
        "design": {
            "layout_revision": 0,
            "layout_structure_hash": "hash-1",
            "furniture_instances": [
                {
                    "slot_id": "sofa-1",
                    "world_x_mm": 1000.0,
                    "world_z_mm": 2000.0,
                    "orientation_deg": 0.0,
                }
            ],
        }
    }
    findings = _compare_layout_to_frozen_spec(layout, spec, room_id="r1")
    assert any(f.code == "layout_frozen_spec_slot_missing" for f in findings)
    missing = next(f for f in findings if f.code == "layout_frozen_spec_slot_missing")
    assert missing.details["slot_ids"] == ["table-1"]
