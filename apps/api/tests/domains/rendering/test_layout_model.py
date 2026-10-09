"""渲染合同抽取回归：独立导入、冻结回放和真实水平支撑范围。"""

import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from app.domains.rendering.layout_model import FurnitureItem, item_polygon
from app.domains.rendering.placement_contract import allows_support_contact, vertical_interval_mm
from app.domains.scenes.canonical import content_hash
from app.domains.scenes.rehydration import furniture_layout_from_scene_spec_v2
from app.domains.scenes.schemas_v2 import SceneSpecV2
from app.domains.scenes.validation import validate_scene_spec

GOLDEN = Path(__file__).parents[1] / "scenes" / "golden"


def test_render_contracts_import_without_solver_or_scene_compiler():
    result = subprocess.run(
        [sys.executable, "-c", """
import importlib.abc
import sys
class RejectLegacy(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        blocked = (
            "app.domains.rendering.furniture_layout",
            "app.domains.rendering.placement_rules",
            "app.domains.scene_compiler",
            "ortools",
        )
        if any(fullname == name or fullname.startswith(name + ".") for name in blocked):
            raise AssertionError(fullname)
sys.meta_path.insert(0, RejectLegacy())
from app.domains.rendering.layout_model import FurnitureItem
from app.domains.rendering.placement_contract import PlacementEvidence
assert FurnitureItem and PlacementEvidence
"""],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("name", ["rect_room_v2", "l_room_v2"])
def test_frozen_scene_replay_keeps_pose_versions_and_hash(name):
    spec = SceneSpecV2.model_validate_json((GOLDEN / f"{name}.scene.json").read_text())
    expected_hash = (GOLDEN / f"{name}.content_hash.txt").read_text().strip()
    assert spec.metadata.content_hash == content_hash(spec) == expected_hash
    validate_scene_spec(spec)
    before = spec.model_dump(mode="json")
    layout = furniture_layout_from_scene_spec_v2(spec)
    assert layout is not None
    assert len(layout.items) == len(spec.design.furniture_instances) == 2
    for item, frozen in zip(layout.items, spec.design.furniture_instances, strict=True):
        assert (item.slot_id, item.x_mm, item.y_mm, item.width_mm,
                item.depth_mm, item.height_mm, item.orientation_deg) == (
            frozen.slot_id, frozen.x_mm, frozen.y_mm, frozen.width_mm,
            frozen.depth_mm, frozen.height_mm, frozen.orientation_deg,
        )
        assert item_polygon(item).area == pytest.approx(item.width_mm * item.depth_mm)
    assert (layout.schema_version, layout.catalog_version, layout.ruleset_version) == (
        spec.design.layout_schema_version, spec.design.layout_catalog_version,
        spec.design.layout_ruleset_version,
    )
    assert layout.structure_hash == spec.design.layout_structure_hash
    assert spec.model_dump(mode="json") == before
    assert content_hash(spec) == expected_hash


def test_item_footprint_keeps_width_depth_axes_after_rotation():
    item = FurnitureItem("desk", "书桌", "desk", 1000, 2000, 1200, 600, 750, 0)
    assert item_polygon(item).bounds == pytest.approx((700, 1400, 1300, 2600))
    assert item_polygon(replace(item, orientation_deg=90)).bounds == pytest.approx(
        (400, 1700, 1600, 2300)
    )


def test_tabletop_contact_requires_height_and_full_footprint_support():
    support = FurnitureItem("desk", "书桌", "desk", 0, 0, 1200, 600, 750, 0)
    item = FurnitureItem(
        "lamp", "台灯", "fixture", 0, 0, 200, 200, 400, 0,
        mounting_mode="tabletop", base_elevation_mm=750, support_slot_id="desk",
    )
    assert vertical_interval_mm(item) == (750, 1150)
    assert allows_support_contact(item, support)
    assert allows_support_contact(support, item)
    assert not allows_support_contact(replace(item, base_elevation_mm=760), support)
    assert not allows_support_contact(replace(item, x_mm=250), support)
    assert not allows_support_contact(replace(item, support_slot_id="other"), support)
