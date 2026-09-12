"""真实完整餐组的选模与整房求解，不用独立桌椅自动补齐缺失素材。"""

import time
from dataclasses import replace
from itertools import combinations

import pytest
from shapely.geometry import Polygon

from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.furniture_layout import _item_polygon
from app.domains.scene_compiler import model_aware_layout as runtime
from app.domains.scene_compiler.dining_runtime import prepare_dining_generation
from tests.domains.scene_compiler.test_dining_runtime import inputs
from tests.domains.scene_compiler.test_dining_set_runtime import complete_set


def _set(code="set", dimensions=(1400.2, 800.2, 750.2)):
    return replace(
        complete_set(), id=f"dining-set-{code}", code=code,
        width_mm=dimensions[0], depth_mm=dimensions[1], height_mm=dimensions[2],
        dining_version_id=f"dining-set-{code}-v1", derivation_job_id=f"set-job-{code}",
    )


def _solve(room, models, context, **kwargs):
    return runtime.solve_model_aware_room_layout(
        room, "alternative-model-structure", room_label=None,
        ready_assets=models, context=context, **kwargs,
    )


def _observe_solver(monkeypatch):
    calls = []
    real = runtime.solve_room_layout

    def observe(*args, **kwargs):
        call = {
            "deadline": kwargs.get("deadline_monotonic"),
            "inputs": kwargs["dining_generation_by_slot"],
        }
        calls.append(call)
        result = real(*args, **kwargs)
        call["layout"] = result
        return result

    monkeypatch.setattr(runtime, "solve_room_layout", observe)
    return calls


def _assert_complete_set_geometry(room, result):
    groups = [i for i in result.layout.items if i.required_category == "dining_set"]
    assert len(groups) == 1
    assert not any(i.required_category in {"dining_table", "dining_chair"}
                   for i in result.layout.items)
    group = groups[0]
    descriptor = result.dining_generation_by_slot[group.slot_id]
    assert descriptor.mode == "complete_set"
    assert descriptor.chair_dimensions is None and descriptor.geometry is None
    assert (group.width_mm, group.depth_mm, group.height_mm) == descriptor.table_dimensions
    assert group.group_id and group.parent_slot_id is None and group.seat_index is None
    assert group.asset_id == result.bindings_by_slot[group.slot_id].design_asset_id
    source = result.dining_sources_by_slot[group.slot_id]
    assert source["table"]["asset_id"] == group.asset_id and source["chair"] is None
    boundary = Polygon([(p.x, p.y) for p in room.polygon])
    for item in result.layout.items:
        assert boundary.buffer(1e-6).covers(_item_polygon(item))
    for first, second in combinations(result.layout.items, 2):
        assert _item_polygon(first).intersection(_item_polygon(second)).area < 1e-6
    return group


def test_oversized_complete_set_retains_source_without_independent_fallback(monkeypatch):
    room, independent, context = inputs()
    huge = _set("000", (10000.0, 8000.0, 750.0))
    models = [*independent, huge]
    descriptors, bindings, sources = prepare_dining_generation(room, models, context)
    slot, descriptor = next(iter(descriptors.items()))
    assert descriptor.mode == "complete_set" and bindings[slot].design_asset_id == huge.id
    calls = _observe_solver(monkeypatch)
    deadline = time.monotonic() + 105
    result = _solve(room, models, context, deadline_monotonic=deadline)
    assert len(calls) == 1 and calls[0]["deadline"] == deadline
    assert slot not in {i.slot_id for i in result.layout.items}
    assert result.dining_generation_by_slot == descriptors
    assert result.dining_sources_by_slot == sources
    assert result.dining_attempts == ()
    assert not any(i.required_category in {"dining_table", "dining_chair"}
                   for i in result.layout.items)


def test_invalid_preferred_set_selects_available_complete_model(monkeypatch):
    room, independent, context = inputs()
    invalid = replace(_set("000"), derivation_job_id=None)
    valid = _set("999")
    calls = _observe_solver(monkeypatch)
    result = _solve(room, [invalid, *independent, valid], context)
    assert len(calls) == 1 and result.dining_attempts == ()
    assert _assert_complete_set_geometry(room, result).asset_id == valid.id
    assert all(source["table"]["asset_id"] != invalid.id
               for source in result.dining_sources_by_slot.values())


@pytest.mark.parametrize("missing", ["all", "chairs", "tables", "complete_set"])
def test_missing_complete_model_returns_unavailable_without_generated_members(monkeypatch, missing):
    room, independent, context = inputs()
    models = independent if missing == "complete_set" else (
        [] if missing == "all" else [
            m for m in independent
            if m.semantic_category == ("dining_table" if missing == "chairs" else "dining_chair")
        ]
    )
    calls = _observe_solver(monkeypatch)
    result = _solve(room, models, context)
    assert len(calls) == 1 and result.dining_attempts == ()
    assert result.dining_generation_by_slot
    assert all(d.mode == "unavailable" for d in result.dining_generation_by_slot.values())
    assert not result.dining_sources_by_slot
    assert not any(i.required_category in {"dining_table", "dining_chair", "dining_set"}
                   for i in result.layout.items)


def test_feasible_first_complete_model_does_not_retry(monkeypatch):
    room, independent, context = inputs()
    first, alternative = _set("000"), _set("zzz", (1500.0, 900.0, 750.0))
    calls = _observe_solver(monkeypatch)
    result = _solve(room, [*independent, first, alternative], context)
    assert len(calls) == 1 and result.dining_attempts == ()
    assert _assert_complete_set_geometry(room, result).asset_id == first.id


def test_real_expired_deadline_propagates_timeout_without_model_retry(monkeypatch):
    room, _, context = inputs()
    calls = _observe_solver(monkeypatch)
    deadline = time.monotonic() - 1
    with pytest.raises(LayoutSolverError) as error:
        _solve(room, [_set()], context, deadline_monotonic=deadline)
    assert error.value.code == "LAYOUT_SOLVER_TIMEOUT"
    assert len(calls) == 1 and calls[0]["deadline"] == deadline


def test_fixed_complete_set_survives_new_higher_ranked_same_size_model():
    room, independent, context = inputs()
    original = _set("zzz")
    first = _solve(room, [original, *independent], context)
    group = _assert_complete_set_geometry(room, first)
    preferred = _set("000")
    _, bindings, _ = prepare_dining_generation(room, [preferred, original, *independent], context)
    assert bindings[group.slot_id].design_asset_id == preferred.id
    replay = _solve(room, [preferred, original, *independent], context, fixed_items=[group])
    restored = _assert_complete_set_geometry(room, replay)
    assert replay.dining_attempts == ()
    assert restored.asset_id == group.asset_id != preferred.id
    assert (restored.x_mm, restored.y_mm, restored.orientation_deg) == (
        group.x_mm, group.y_mm, group.orientation_deg,
    )


def test_unfittable_complete_models_do_not_expand_independent_pair_attempts(monkeypatch):
    room, independent, context = inputs()
    models = [_set(f"{i:03}", (10000.0, 8000.0, 750.0)) for i in range(10)]
    calls = _observe_solver(monkeypatch)
    result = _solve(room, [*models, *independent], context)
    assert len(calls) == 1 and result.dining_attempts == ()
    assert not any(i.required_category in {"dining_set", "dining_table", "dining_chair"}
                   for i in result.layout.items)
    slot = next(iter(result.dining_generation_by_slot))
    assert result.dining_generation_by_slot[slot].mode == "complete_set"
    assert result.dining_sources_by_slot[slot]["table"]["asset_id"] == models[0].id
    assert result.dining_sources_by_slot[slot]["chair"] is None
