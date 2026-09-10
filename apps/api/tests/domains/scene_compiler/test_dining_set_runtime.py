"""整套选模策略与历史独立餐组隔离，不伪造内部审核信息。"""

from dataclasses import replace

import pytest

from app.domains.rendering.dining_groups import dining_group_id
from app.domains.rendering.furniture_layout import FurnitureItem
from app.domains.scene_compiler.assets import ReadyLod
from app.domains.scene_compiler.dining_runtime import (
    dining_source_document,
    prepare_dining_generation,
)
from tests.domains.scene_compiler.test_dining_runtime import asset, inputs


def complete_set():
    return replace(
        asset("dining_set"),
        dining_metadata=None,
        derivation_job_id="set-job",
        plan_2d=ReadyLod("top", "plan_2d", "storage://top", "top-hash", "1", "webp"),
    )


def test_new_layout_binds_only_one_complete_model_without_internal_review():
    room, independent, context = inputs()
    model = complete_set()
    descriptors, bindings, sources = prepare_dining_generation(
        room, [*independent, model], context,
    )
    assert len(descriptors) == len(bindings) == len(sources) == 1
    slot = next(iter(descriptors))
    assert descriptors[slot].mode == "complete_set"
    assert descriptors[slot].chair_dimensions is None
    assert bindings[slot].design_asset_id == model.id
    assert sources[slot]["chair"] is None
    assert sources[slot]["table"]["metadata"] is None
    assert "confirmed" not in str(sources)


def test_new_layout_does_not_fallback_to_independent_models():
    room, assets, context = inputs()
    descriptors, bindings, sources = prepare_dining_generation(room, assets, context)
    assert all(d.mode == "unavailable" for d in descriptors.values())
    assert bindings == sources == {}


@pytest.mark.parametrize("changes", [
    {"derivation_job_id": None}, {"dining_version_id": None},
    {"width_mm": 0}, {"height_mm": float("nan")},
])
def test_incomplete_set_is_not_selected(changes):
    room, _, context = inputs()
    descriptors, bindings, sources = prepare_dining_generation(
        room, [replace(complete_set(), **changes)], context,
    )
    assert all(d.mode == "unavailable" for d in descriptors.values())
    assert bindings == sources == {}


def test_top_view_does_not_change_derived_source():
    model = complete_set()
    before = dining_source_document(model)
    after = dining_source_document(replace(
        model, plan_2d=replace(model.plan_2d, content_hash="changed"),
    ))
    assert before == after
    assert dining_source_document(replace(model, plan_2d=None)) == before


def test_set_without_top_view_is_selected():
    room, _, context = inputs()
    model = replace(complete_set(), plan_2d=None)
    descriptors, bindings, sources = prepare_dining_generation(room, [model], context)
    slot = next(iter(descriptors))
    assert descriptors[slot].mode == "complete_set"
    assert bindings[slot].design_asset_id == model.id
    assert sources[slot]["chair"] is None


def test_fixed_independent_group_keeps_original_assets():
    room, models, context = inputs()
    slot = next(iter(prepare_dining_generation(room, [], context)[0]))
    fixed = FurnitureItem(
        slot_id=slot, name="餐桌", role="central", x_mm=3000, y_mm=2500,
        width_mm=1401, depth_mm=801, height_mm=751, orientation_deg=0,
        asset_id=models[0].id, required_category="dining_table",
        group_id=dining_group_id(room.id, slot),
    )
    descriptors, bindings, sources = prepare_dining_generation(
        room, [*models, complete_set()], context, fixed_items=[fixed],
    )
    assert descriptors[slot].mode == "independent"
    assert bindings[slot].design_asset_id == models[0].id
    assert sources[slot]["chair"]["asset_id"] == models[1].id
