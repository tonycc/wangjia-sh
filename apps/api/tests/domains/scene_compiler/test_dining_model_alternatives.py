"""真实选模、整房求解与餐组重试回归，不替换几何求解结果。"""

import math
import time
from copy import deepcopy
from dataclasses import replace
from itertools import combinations

import pytest
from shapely.geometry import Polygon

from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.dining_seating import seating_variants
from app.domains.rendering.furniture_layout import _item_polygon
from app.domains.scene_compiler import model_aware_layout as runtime
from app.domains.scene_compiler.dining_runtime import prepare_dining_generation
from tests.domains.scene_compiler.test_dining_runtime import asset, inputs


def _table(code, dimensions):
    model = asset("dining_table", "-" + code)
    document = deepcopy(model.dining_metadata)
    document["model_dimensions_mm"] = list(dimensions)
    return replace(
        model,
        code=code,
        width_mm=dimensions[0],
        depth_mm=dimensions[1],
        height_mm=dimensions[2],
        dining_metadata=document,
    )


def _solve(room, models, context, **kwargs):
    return runtime.solve_model_aware_room_layout(
        room,
        "alternative-model-structure",
        room_label=None,
        ready_assets=models,
        context=context,
        **kwargs,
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


def _assert_group_geometry(room, result):
    tables = [i for i in result.layout.items if i.required_category == "dining_table"]
    chairs = [i for i in result.layout.items if i.required_category == "dining_chair"]
    assert len(tables) == 1 and len(chairs) >= 2
    table = tables[0]
    descriptor = result.dining_generation_by_slot[table.slot_id]
    assert (table.width_mm, table.depth_mm, table.height_mm) == descriptor.table_dimensions
    boundary = Polygon([(p.x, p.y) for p in room.polygon])
    for item in result.layout.items:
        assert boundary.buffer(1e-6).covers(_item_polygon(item))
    for first, second in combinations(result.layout.items, 2):
        if first.parent_slot_id == second.slot_id or second.parent_slot_id == first.slot_id:
            continue
        assert _item_polygon(first).intersection(_item_polygon(second)).area < 1e-6
    for chair in chairs:
        assert chair.parent_slot_id == table.slot_id and chair.group_id == table.group_id
        assert chair.asset_id == result.bindings_by_slot[chair.slot_id].design_asset_id
        assert (chair.width_mm, chair.depth_mm, chair.height_mm) == descriptor.chair_dimensions
        yaw = math.radians(chair.orientation_deg)
        nx, ny = math.cos(yaw), math.sin(yaw)
        assert (table.x_mm - chair.x_mm) * nx + (table.y_mm - chair.y_mm) * ny > 0
        pullback = Polygon(
            [
                (chair.x_mm - nx * back - ny * side, chair.y_mm - ny * back + nx * side)
                for back, side in (
                    (chair.depth_mm / 2, -chair.width_mm / 2),
                    (chair.depth_mm / 2 + descriptor.geometry.pullback_mm, -chair.width_mm / 2),
                    (chair.depth_mm / 2 + descriptor.geometry.pullback_mm, chair.width_mm / 2),
                    (chair.depth_mm / 2, chair.width_mm / 2),
                )
            ]
        )
        assert boundary.buffer(1e-6).covers(pullback)
        assert all(
            pullback.intersection(_item_polygon(other)).area < 1e-6 for other in result.layout.items
        )
    return table, chairs


def test_oversized_valid_first_pair_retries_smaller_model_and_freezes_failed_sources(monkeypatch):
    room, _, context = inputs()
    huge, small = _table("000", (10000.0, 8000.0, 750.0)), _table("999", (1400.2, 800.2, 750.2))
    chair = asset("dining_chair")
    models = [small, chair, huge]
    descriptors, bindings, sources = prepare_dining_generation(room, models, context)
    slot, descriptor = next(iter(descriptors.items()))
    assert descriptor.mode == "independent" and bindings[slot].design_asset_id == huge.id
    # 排除 schema/座位资料本身无效的假重试：首对在纯几何阶段确实有座位。
    from app.domains.rendering.furniture_layout import FurnitureItem

    probe = FurnitureItem(slot, "餐桌", "central", 0, 0, *descriptor.table_dimensions, 0)
    assert seating_variants(
        probe, descriptor.chair_dimensions, descriptor.geometry, room_id=room.id
    )
    calls = _observe_solver(monkeypatch)
    deadline = time.monotonic() + 105
    result = _solve(room, models, context, deadline_monotonic=deadline)
    assert len(calls) == 2
    assert {c["deadline"] for c in calls} == {deadline}
    assert slot not in {i.slot_id for i in calls[0]["layout"].items}
    assert result.bindings_by_slot[slot].design_asset_id == small.id
    assert len(result.dining_attempts) == 1
    trace = result.dining_attempts[0]
    assert trace["inputs"][slot] == descriptor.model_dump(mode="json")
    assert trace["sources"] == sources
    assert trace["reason_code"] == "dining_pair_geometry_infeasible"
    assert slot not in trace["selected_slot_ids"]
    assert result.dining_sources_by_slot[slot]["table"]["asset_id"] == small.id
    assert trace["sources"][slot]["table"]["asset_id"] == huge.id
    _assert_group_geometry(room, result)


@pytest.mark.parametrize("missing", ["all", "chairs", "tables"])
def test_missing_models_returns_unavailable_without_group_or_retry(monkeypatch, missing):
    room, models, context = inputs()
    models = (
        []
        if missing == "all"
        else [
            m
            for m in models
            if m.semantic_category == ("dining_table" if missing == "chairs" else "dining_chair")
        ]
    )
    calls = _observe_solver(monkeypatch)
    result = _solve(room, models, context)
    assert len(calls) == 1 and result.dining_attempts == ()
    assert result.dining_generation_by_slot
    assert all(d.mode == "unavailable" for d in result.dining_generation_by_slot.values())
    assert not result.dining_sources_by_slot
    assert not any(
        i.required_category in {"dining_table", "dining_chair", "dining_set"}
        for i in result.layout.items
    )


def test_feasible_first_model_does_not_retry(monkeypatch):
    room, models, context = inputs()
    models.append(_table("zzz", (1500.0, 900.0, 750.0)))
    calls = _observe_solver(monkeypatch)
    result = _solve(room, models, context)
    assert len(calls) == 1 and result.dining_attempts == ()
    table, _ = _assert_group_geometry(room, result)
    assert table.asset_id == models[0].id


def test_real_expired_deadline_propagates_timeout_without_pair_retry(monkeypatch):
    room, models, context = inputs()
    models.append(_table("zzz", (1500.0, 900.0, 750.0)))
    calls = _observe_solver(monkeypatch)
    deadline = time.monotonic() - 1
    with pytest.raises(LayoutSolverError) as error:
        _solve(room, models, context, deadline_monotonic=deadline)
    assert error.value.code == "LAYOUT_SOLVER_TIMEOUT"
    assert len(calls) == 1 and calls[0]["deadline"] == deadline


def test_fixed_chair_binding_survives_new_higher_ranked_same_size_model():
    room, models, context = inputs()
    first = _solve(room, models, context)
    table, chairs = _assert_group_geometry(room, first)
    preferred = replace(asset("dining_chair", "-new"), code="000")
    # 非固定 prepare 确实会选新椅，验证本例实际触发了排序变化。
    _, bindings, _ = prepare_dining_generation(room, [preferred, *models], context)
    assert bindings[chairs[0].slot_id].design_asset_id == preferred.id
    result = _solve(room, [preferred, *models], context, fixed_items=[table, *chairs])
    _, replay = _assert_group_geometry(room, result)
    assert result.dining_attempts == ()
    before = {c.slot_id: c for c in chairs}
    assert set(before) == {c.slot_id for c in replay}
    for chair in replay:
        assert chair.asset_id == before[chair.slot_id].asset_id != preferred.id
        assert (chair.x_mm, chair.y_mm, chair.orientation_deg) == (
            before[chair.slot_id].x_mm,
            before[chair.slot_id].y_mm,
            before[chair.slot_id].orientation_deg,
        )


def test_whole_layout_pair_attempts_are_bounded_and_all_failures_retained(monkeypatch):
    room, _, context = inputs()
    models = [_table(f"{i:03}", (10000.0, 8000.0, 750.0)) for i in range(10)]
    models.append(asset("dining_chair"))
    calls = _observe_solver(monkeypatch)
    result = _solve(room, models, context)
    assert 2 <= len(calls) <= 8
    assert len({c["deadline"] for c in calls}) == 1
    assert all(
        not any(i.required_category in {"dining_table", "dining_chair"} for i in c["layout"].items)
        for c in calls
    )
    assert len(result.dining_attempts) == len(calls)
    failed_tables = [
        next(iter(t["sources"].values()))["table"]["asset_id"] for t in result.dining_attempts
    ]
    assert len(set(failed_tables)) == len(calls)
