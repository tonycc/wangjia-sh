"""已保存完整餐组经 JSON 重建后固定实际资产，不因候选排序变化而换绑。"""

import json
from dataclasses import asdict

import pytest

from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.furniture_layout import FurnitureItem, rebuild_fixed_items
from app.domains.scene_compiler.dining_runtime import prepare_dining_generation
from tests.domains.scene_compiler.test_dining_model_alternatives import (
    _assert_complete_set_geometry,
    _set,
    _solve,
)
from tests.domains.scene_compiler.test_dining_runtime import inputs


@pytest.mark.parametrize("original_available", [True, False])
def test_saved_set_asset_identity_survives_rebuild_and_actual_selection(original_available):
    room, independent, context = inputs()
    original_model = _set("zzz")
    original = _solve(room, [original_model, *independent], context)
    before = _assert_complete_set_geometry(room, original)
    # 模拟覆盖 JSON 落库/读取，不能把已有 FurnitureItem 直接传给 runtime。
    document = json.loads(json.dumps({room.id: [asdict(before)]}))
    fixed = rebuild_fixed_items(document)[room.id]
    assert len(fixed) == 1 and fixed[0].asset_id == before.asset_id

    preferred = _set("000")
    pool = [preferred, *independent]
    if original_available:
        pool.append(original_model)
    _, unpinned, _ = prepare_dining_generation(room, pool, context)
    assert unpinned[before.slot_id].design_asset_id == preferred.id
    if not original_available:
        with pytest.raises(LayoutSolverError) as error:
            _solve(room, pool, context, fixed_items=fixed)
        assert error.value.code == "LAYOUT_DINING_UNRESOLVED"
        return

    replay = _solve(room, pool, context, fixed_items=fixed)
    after = _assert_complete_set_geometry(room, replay)
    assert after.slot_id == before.slot_id
    assert after.asset_id == before.asset_id != preferred.id
    assert replay.bindings_by_slot[after.slot_id].design_asset_id == before.asset_id
    assert (after.x_mm, after.y_mm, after.orientation_deg) == (
        before.x_mm, before.y_mm, before.orientation_deg,
    )
    assert (after.group_id, after.parent_slot_id, after.seat_index) == (
        before.group_id, before.parent_slot_id, before.seat_index,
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
