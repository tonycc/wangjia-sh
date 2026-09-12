"""大会客区成组摆位与模型容量诊断回归。"""
import time
from dataclasses import replace

import pytest
from shapely.geometry import box

from app.domains.rendering import furniture_layout as layout


def _draft():
    item = layout.FurnitureItem(
        slot_id="living:primary:0", name="沙发", role="primary",
        required_category="sofa", x_mm=450, y_mm=3000,
        width_mm=2200, depth_mm=900, height_mm=800, orientation_deg=0,
    )
    return layout._CandidateDraft(item, layout._item_polygon(item), 1000, wall_aligned=True)


def _budget():
    return layout._CandidateGenerationBudget("living", time.thread_time() + 10, 10000)


def test_wide_room_groups_sofa_with_tv_and_reserves_rear_aisle():
    drafts = layout._floating_sofa_drafts([_draft()], box(0, 0, 7000, 6000), [], _budget())
    assert len(drafts) == 1
    candidate = drafts[0]
    assert 7000 - 325 - candidate.item.x_mm == 3200
    assert candidate.rear_clearance.area == 2200 * 900
    assert candidate.item.width_mm == 2200


def test_compact_room_keeps_wall_sofa():
    assert not layout._floating_sofa_drafts(
        [_draft()], box(0, 0, 4000, 6000), [], _budget(),
    )


def test_rear_aisle_obstacle_rejects_floating_candidate():
    assert not layout._floating_sofa_drafts(
        [_draft()], box(0, 0, 7000, 6000), [box(2600, 2000, 2800, 4000)], _budget(),
    )


def test_concave_room_does_not_use_wall_across_outside_gap():
    room = box(0, 0, 4000, 6000).union(box(6000, 0, 7000, 6000))
    assert not layout._floating_sofa_drafts([_draft()], room, [], _budget())


def test_deep_model_retains_depth_limit_even_in_large_room():
    candidates = layout._dimension_candidates(
        "沙发", "客厅", 86, model_dimensions=(3500, 2500, 900),
    )
    assert all(depth <= 1350 for _, depth, _ in candidates)
    assert all(abs(width / depth - 1.4) < 0.003 for width, depth, _ in candidates)


def test_capacity_warning_survives_saved_item_and_does_not_claim_success():
    item = layout.FurnitureItem(
        slot_id="living:central:0", name="茶几", role="central",
        required_category="coffee_table", x_mm=3000, y_mm=3000,
        width_mm=913, depth_mm=602, height_mm=750, orientation_deg=0,
    )
    slot = layout._LayoutSlot(
        slot_id=item.slot_id, name=item.name, role=item.role, required_category="coffee_table",
        order=0, dimensions=((913,602,750),), supplemental=False, required=True, zone="living",
    )
    warnings = layout._layout_quality_warnings("客厅",86,[item],[slot],{item.slot_id:item},True)
    assert any("模型比例限制" in warning for warning in warnings)
    assert any("未达到" in warning for warning in warnings)


def test_saved_floating_sofa_keeps_rear_aisle_free():
    from dataclasses import replace

    from app.domains.rendering.control_maps import Point2D, RoomGeometry

    sofa = replace(_draft().item, x_mm=3475)
    chair = replace(sofa, slot_id="chair", name="座椅", role="central",
                    required_category="chair", x_mm=2500, width_mm=600, depth_mm=600)
    room = RoomGeometry(id="living", name="客厅", room_type="living_room", area=42,
                        polygon=[Point2D(0,0),Point2D(7000,0),Point2D(7000,6000),Point2D(0,6000)])
    assert not layout._item_polygon(sofa).intersects(layout._item_polygon(chair))
    assert layout.validate_layout([sofa, chair], room, check_furniture_conflicts=True)


@pytest.mark.parametrize("origin", [(0, 0), (12000, -8000)])
@pytest.mark.parametrize("include_dining_set", [False, True])
@pytest.mark.parametrize(
    ("kind", "door_y", "blocked"),
    [("door", 2600, True), ("door", 4800, False), ("window", 2600, False)],
)
def test_saved_sofa_rear_door_clearance_is_independent_of_dining_set(
    origin, include_dining_set, kind, door_y, blocked,
):
    from app.domains.rendering.control_maps import OpeningGeometry, Point2D, RoomGeometry

    ox, oy = origin
    room = RoomGeometry(
        id="living", name="客厅", room_type="living_room", area=42,
        polygon=[Point2D(ox + x, oy + y) for x, y in
                 [(0, 0), (7000, 0), (7000, 6000), (0, 6000)]],
    )
    sofa = replace(_draft().item, x_mm=1800)
    items = [sofa]
    if include_dining_set:
        items.append(replace(
            sofa, slot_id="living:dining", name="餐桌椅组合", role="central",
            required_category="dining_set", x_mm=5200, y_mm=3500,
            width_mm=1000, depth_mm=1000, height_mm=750,
        ))
    opening = OpeningGeometry(
        id="left-opening", kind=kind, host_ids=[],
        points=[Point2D(ox, oy + door_y), Point2D(ox, oy + door_y + 800)],
    )
    # 沙发本体没有挡门，门区仅侵入离墙后的 900 mm 通道。
    assert layout._item_polygon(sofa).bounds[0] == 1350
    violations = layout.validate_layout(
        items, room, openings=[opening], check_furniture_conflicts=True,
    )
    assert [(v.slot_id, v.kind) for v in violations] == (
        [(sofa.slot_id, "use_clearance")] if blocked else []
    )
