from dataclasses import replace

import numpy as np
import pytest

from app.domains.rendering.furniture_layout import (
    FurnitureItem,
    _dimension_name_for_item,
    _dining_use_clearance_polygon,
    _item_polygon,
    _item_use_clearance,
    _items_have_forbidden_collision,
)
from app.domains.rendering.glb_rasterizer import GlbMesh, placement_matrix, transform_vertices
from app.domains.rendering.placement_rules import (
    PlacementEvidence,
    PlacementResolutionError,
    allows_support_contact,
    context_priority,
    resolve_item_placement,
    resolve_placement_contract,
    support_contact_is_valid,
)


def _item(
    slot_id: str,
    category: str,
    *,
    height_mm: int = 200,
    base_elevation_mm: float | None = None,
    mounting_mode: str | None = None,
    support_slot_id: str | None = None,
) -> FurnitureItem:
    return FurnitureItem(
        slot_id=slot_id,
        name=category,
        role="fixture",
        x_mm=1000,
        y_mm=1000,
        width_mm=500,
        depth_mm=500,
        height_mm=height_mm,
        orientation_deg=0,
        required_category=category,
        base_elevation_mm=base_elevation_mm,
        mounting_mode=mounting_mode,
        support_slot_id=support_slot_id,
    )


def test_wall_lamp_requires_wall_evidence_and_uses_wall_rule() -> None:
    contract = resolve_placement_contract(
        "wall_lamp",
        height_mm=180,
        evidence=PlacementEvidence(
            mounting_mode="wall",
            installation_confirmed=True,
            wall_support_available=True,
            wall_mount_elevation_mm=1450,
        ),
    )

    assert contract.placement_profile == "wall_mount"
    assert contract.mounting_mode == "wall"
    assert contract.base_elevation_mm == 1450


def test_wall_lamp_cannot_consume_ceiling_rule() -> None:
    with pytest.raises(PlacementResolutionError) as error:
        resolve_placement_contract(
            "wall_lamp",
            height_mm=180,
            evidence=PlacementEvidence(
                mounting_mode="ceiling",
                installation_confirmed=True,
                ceiling_support_available=True,
                ceiling_height_mm=2800,
            ),
        )

    assert error.value.code == "mounting_mode_not_allowed"


def test_ceiling_lamp_height_comes_from_ceiling_evidence() -> None:
    contract = resolve_placement_contract(
        "ceiling_lamp",
        height_mm=220,
        evidence=PlacementEvidence(
            installation_confirmed=True,
            ceiling_support_available=True,
            ceiling_height_mm=2800,
        ),
    )

    assert contract.mounting_mode == "ceiling"
    assert contract.base_elevation_mm == 2580

    with pytest.raises(PlacementResolutionError) as error:
        resolve_placement_contract(
            "ceiling_lamp",
            height_mm=3000,
            evidence=PlacementEvidence(
                installation_confirmed=True,
                ceiling_support_available=True,
                ceiling_height_mm=2800,
            ),
        )
    assert error.value.code == "ceiling_clearance_exceeded"


def test_multi_mounting_fixture_rejects_unknown_shape() -> None:
    with pytest.raises(PlacementResolutionError) as error:
        resolve_placement_contract(
            "kitchen_sink",
            height_mm=850,
            evidence=PlacementEvidence(),
        )
    assert error.value.code == "mounting_mode_required"

    with pytest.raises(PlacementResolutionError) as error:
        resolve_placement_contract(
            "kitchen_sink",
            height_mm=850,
            evidence=PlacementEvidence(
                mounting_mode="floor",
                support_slot_id="cabinet-slot",
                support_top_elevation_mm=850,
            ),
        )
    assert error.value.code == "installation_evidence_unknown"


@pytest.mark.parametrize("category", ["vanity", "washbasin", "cooktop", "kitchen_sink"])
def test_self_supported_floor_fixture_does_not_require_a_tabletop(category):
    contract = resolve_placement_contract(
        category,
        height_mm=800,
        evidence=PlacementEvidence(
            mounting_mode="floor",
            installation_confirmed=True,
            floor_support_available=True,
            confirmed_conditions=frozenset({"passage_clearance"}),
        ),
    )
    assert contract.support_slot_id is None
    assert contract.base_elevation_mm == 0


@pytest.mark.parametrize(
    "changes,code",
    [
        ({"ceiling_drop_mm": None}, "ceiling_drop_unknown"),
        ({"minimum_bottom_clearance_mm": None}, "head_clearance_unknown"),
        ({"ceiling_drop_mm": 1000}, "head_clearance_insufficient"),
        ({"ceiling_drop_mm": -1}, "ceiling_drop_invalid"),
        ({"ceiling_support_available": False}, "ceiling_support_missing"),
    ],
)
def test_pendant_requires_explicit_drop_and_clearance(changes, code):
    facts = PlacementEvidence(
        mounting_mode="ceiling",
        installation_confirmed=True,
        ceiling_support_available=True,
        ceiling_height_mm=2800,
        ceiling_drop_mm=200,
        minimum_bottom_clearance_mm=2100,
    )
    assert (
        resolve_placement_contract("pendant_lamp", height_mm=300, evidence=facts).base_elevation_mm
        == 2300
    )
    with pytest.raises(PlacementResolutionError) as error:
        resolve_placement_contract(
            "pendant_lamp", height_mm=300, evidence=replace(facts, **changes)
        )
    assert error.value.code == code


def test_wall_vanity_cannot_use_height_without_wall_support():
    with pytest.raises(PlacementResolutionError) as error:
        resolve_placement_contract(
            "vanity",
            height_mm=300,
            evidence=PlacementEvidence(
                mounting_mode="wall",
                installation_confirmed=True,
                wall_mount_elevation_mm=900,
                confirmed_conditions=frozenset({"passage_clearance"}),
            ),
        )
    assert error.value.code == "wall_support_missing"


def test_unconfirmed_clearance_condition_is_fail_closed() -> None:
    with pytest.raises(PlacementResolutionError) as error:
        resolve_placement_contract(
            "sofa",
            height_mm=800,
            evidence=PlacementEvidence(),
        )

    assert error.value.code == "placement_condition_unknown"
    contract = resolve_placement_contract(
        "sofa",
        height_mm=800,
        evidence=PlacementEvidence(confirmed_conditions=frozenset({"passage_clearance"})),
    )
    assert contract.placement_profile == "seating_basic"


def test_tabletop_support_is_explicit_and_vertical_collision_allows_only_contact() -> None:
    support = _item("desk-slot", "desk", height_mm=750, base_elevation_mm=0, mounting_mode="floor")
    lamp = resolve_item_placement(
        _item("lamp-slot", "table_lamp", height_mm=300),
        PlacementEvidence(
            installation_confirmed=True,
            support_slot_id="desk-slot",
            support_top_elevation_mm=750,
        ),
    )

    assert lamp.mounting_mode == "tabletop"
    assert lamp.base_elevation_mm == 750
    assert allows_support_contact(lamp, support)
    assert not _items_have_forbidden_collision(lamp, support)

    floating = _item(
        "floating-lamp",
        "table_lamp",
        height_mm=300,
        base_elevation_mm=900,
        mounting_mode="tabletop",
        support_slot_id="desk-slot",
    )
    assert not allows_support_contact(floating, support)
    assert not support_contact_is_valid(floating, {support.slot_id: support})

    partially_supported = replace(lamp, x_mm=1250)
    assert not allows_support_contact(partially_supported, support)
    assert not support_contact_is_valid(
        partially_supported,
        {support.slot_id: support},
    )


def test_context_priority_is_soft_and_category_driven() -> None:
    assert (
        context_priority(
            "desk",
            room_type_code="study",
            zone_type_code="study",
        )
        == 10
    )
    assert (
        context_priority(
            "desk",
            room_type_code="study",
            zone_type_code="meeting",
        )
        is None
    )


def test_display_name_does_not_change_category_rule_or_dimension_key() -> None:
    original = _item("table-slot", "dining_table", height_mm=750, mounting_mode="floor")
    renamed = replace(original, name="餐区工作台")
    original_clearance = _item_use_clearance(
        original,
        _item_polygon(original),
        room_key="餐厅",
        area_m2=18,
    )
    renamed_clearance = _item_use_clearance(
        renamed,
        _item_polygon(renamed),
        room_key="餐厅",
        area_m2=18,
    )

    assert _dimension_name_for_item(renamed) == "餐桌"
    assert renamed_clearance is not None
    assert original_clearance is not None
    assert renamed_clearance.equals(original_clearance)
    assert renamed_clearance.equals(_dining_use_clearance_polygon(renamed))


def test_model_bottom_offset_is_compensated_before_world_elevation() -> None:
    mesh = GlbMesh(
        vertices=np.array(
            [[0.0, 0.25, 0.0], [0.5, 1.25, 0.5]],
            dtype=np.float32,
        ),
        triangles=np.array([[0, 1, 1]], dtype=np.int64),
    )
    world = transform_vertices(
        mesh,
        placement_matrix(
            orientation_deg=0,
            world_x_m=0,
            world_z_m=0,
            world_y_m=1.0,
            model_min_y_m=0.25,
        ),
    )

    assert world[:, 1].min() == pytest.approx(1.0)
