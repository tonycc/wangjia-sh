"""会客组合候选依赖及组内摆位回归。"""
import math
import time
from dataclasses import replace

from shapely.geometry import box

from app.domains.rendering import furniture_layout as layout


def _slot(category, order):
    return layout._LayoutSlot(order=order, slot_id=f"living:{category}", name=category,
                             required_category=category, role="central",
                             dimensions=((650,650,900),),
                             supplemental=False, required=False, zone="living")


def _table():
    return layout.FurnitureItem(slot_id="living:coffee_table", name="茶几", role="central",
                                required_category="coffee_table", x_mm=5000,y_mm=4000,
                                width_mm=913,depth_mm=602,height_mm=750,orientation_deg=0)


def test_living_chairs_depend_on_same_coffee_table_candidate():
    sofa, table, chair = _slot("sofa",0), _slot("coffee_table",1), _slot("chair",2)
    fixed = _table()
    anchors = layout._dependent_anchor_choices(chair,[sofa,table,chair],
                                               {fixed.slot_id:fixed},
                                               {fixed.slot_id:layout._item_polygon(fixed)}, {})
    assert len(anchors) == 1
    assert anchors[0].item.required_category == "coffee_table"
    # 茶几无候选时不再绕沙发另外生成孤立座椅。
    assert not layout._dependent_anchor_choices(chair,[sofa,table,chair],{}, {}, {})


def test_chairs_face_coffee_table_with_bounded_distance_and_dependency():
    table = _table()
    anchor = layout._AnchorChoice(table, layout._item_polygon(table), "coffee@7")
    drafts = layout._living_chair_candidate_drafts(
        _slot("chair",2), anchor, 0, box(0,0,9000,8000), [anchor.footprint],
        layout._CandidateGenerationBudget("living",time.thread_time()+10,10000),
    )
    assert len(drafts) == 6
    for draft in drafts:
        chair = draft.item
        distance = math.dist((chair.x_mm,chair.y_mm),(table.x_mm,table.y_mm))
        assert 1300 < distance < 1500
        assert draft.requires_candidate_id == "coffee@7"
        facing = math.radians(chair.orientation_deg)
        assert (math.cos(facing)*(table.x_mm-chair.x_mm)
                + math.sin(facing)*(table.y_mm-chair.y_mm)) / distance > .999


def test_coffee_table_keeps_compact_fallback_and_preferred_group_gap():
    sofa = replace(_table(),slot_id="sofa",name="沙发",required_category="sofa",
                   x_mm=3000,width_mm=3300,depth_mm=1350)
    anchor = layout._AnchorChoice(sofa,layout._item_polygon(sofa),"sofa@0")
    slot = replace(_slot("coffee_table",1),dimensions=((913,602,750),))
    drafts = layout._coffee_table_candidate_drafts(
        slot,anchor,0,box(0,0,9000,8000),[anchor.footprint],
        layout._CandidateGenerationBudget("living",time.thread_time()+10,10000),
    )
    gaps = [round(d.item.x_mm-sofa.x_mm-(sofa.depth_mm+d.item.depth_mm)/2) for d in drafts]
    assert 495 in gaps
    assert 300 in gaps
    preferred = max(drafts,key=lambda draft:draft.score)
    assert preferred.item.x_mm-sofa.x_mm-(sofa.depth_mm+preferred.item.depth_mm)/2 == 495
