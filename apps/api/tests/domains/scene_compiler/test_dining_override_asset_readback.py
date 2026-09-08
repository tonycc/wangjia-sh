"""已保存覆盖必须经重建继续固定实际桌椅资产，不能随候选排序换绑。"""

import json
from dataclasses import asdict, replace

import pytest

from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.furniture_layout import FurnitureItem, rebuild_fixed_items
from app.domains.scene_compiler.dining_runtime import prepare_dining_generation
from tests.domains.scene_compiler.test_dining_model_alternatives import (
    _assert_group_geometry,
    _solve,
)
from tests.domains.scene_compiler.test_dining_runtime import asset, inputs


@pytest.mark.parametrize("original_chair_available", [True, False])
def test_saved_group_asset_identity_survives_rebuild_and_actual_selection(original_chair_available):
    room, models, context = inputs()
    original = _solve(room, models, context)
    table, chairs = _assert_group_geometry(room, original)
    before = {item.slot_id: item for item in [table, *chairs]}
    # 模拟内部覆盖 JSON 落库/读取，不能把已有 FurnitureItem 直接传给 runtime。
    document = json.loads(json.dumps({room.id: [asdict(item) for item in before.values()]}))
    fixed = rebuild_fixed_items(document)[room.id]
    assert {item.slot_id: item.asset_id for item in fixed} == {
        slot: item.asset_id for slot, item in before.items()
    }

    new_table = replace(asset("dining_table", "-new"), code="000-table")
    new_chair = replace(asset("dining_chair", "-new"), code="000-chair")
    pool = [new_table, new_chair, *models]
    if not original_chair_available:
        pool = [model for model in pool if model.id != chairs[0].asset_id]
    # 证明新资产确实更优先，且尺寸相同；只比较几何不能发现这次回归。
    _, unpinned, _ = prepare_dining_generation(room, pool, context)
    assert unpinned[table.slot_id].design_asset_id == new_table.id
    assert unpinned[chairs[0].slot_id].design_asset_id == new_chair.id

    if not original_chair_available:
        with pytest.raises(LayoutSolverError) as error:
            _solve(room, pool, context, fixed_items=fixed)
        assert error.value.code == "LAYOUT_DINING_UNRESOLVED"
        return

    replay = _solve(room, pool, context, fixed_items=fixed)
    replay_table, replay_chairs = _assert_group_geometry(room, replay)
    after = {item.slot_id: item for item in [replay_table, *replay_chairs]}
    assert after.keys() == before.keys()
    for slot, item in after.items():
        expected = before[slot]
        assert item.asset_id == expected.asset_id
        assert replay.bindings_by_slot[slot].design_asset_id == expected.asset_id
        assert (item.x_mm, item.y_mm, item.orientation_deg) == (
            expected.x_mm, expected.y_mm, expected.orientation_deg,
        )
        assert (item.group_id, item.parent_slot_id, item.seat_index) == (
            expected.group_id, expected.parent_slot_id, expected.seat_index,
        )
    assert replay.dining_attempts == ()


def test_old_override_without_asset_id_keeps_none():
    legacy = asdict(FurnitureItem("old", "餐桌", "central", 1000, 1000, 1600, 1200, 750, 0))
    del legacy["asset_id"]
    for key in ("group_id", "parent_slot_id", "seat_index", "dining_rule_version"):
        del legacy[key]
    restored = rebuild_fixed_items({"room": [legacy]})["room"][0]
    assert restored.asset_id is None
    assert restored.group_id is None
