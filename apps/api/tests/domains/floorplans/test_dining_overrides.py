"""餐组覆盖的服务边界：当前成员权威、刚体变换与最终求解事务回滚。"""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import models as db_models
from app.db.base import Base
from app.domains.floorplans import service as module
from app.domains.floorplans.schemas import (
    FurnitureItemView,
    RoomLayoutOverrideInput,
    SaveLayoutOverrideRequest,
)
from app.domains.rendering.cp_sat_layout import LayoutSolverError


def _item(slot, x, y, *, parent=None, seat=None, grouped=True):
    return FurnitureItemView(
        slot_id=slot, name=slot, role="central", x_mm=x, y_mm=y,
        width_mm=400, depth_mm=400, height_mm=700, orientation_deg=0,
        required_category="dining_chair" if parent else "dining_table",
        group_id="opaque-group" if grouped else None,
        parent_slot_id=parent, seat_index=seat,
        dining_rule_version="dining-v1" if grouped else None,
        spatial_context_hash="spatial-current",
    )


@pytest.fixture
def context(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        service = module.FloorPlanService(db, adapter=None, cache=None)
        items = [
            _item("opaque-root", 2000, 2000),
            _item("opaque-seat-A", 2600, 2000, parent="opaque-root", seat=0),
            _item("opaque-seat-Z", 1400, 2000, parent="opaque-root", seat=3),
            _item("other", 4000, 4000, grouped=False),
        ]
        source = {"rooms": []}
        structure_hash = module.layout_structure_hash(source)
        current = SimpleNamespace(
            rooms=[SimpleNamespace(room_id="room", items=items)],
            ruleset_version=module.RULESET_VERSION, structure_hash=structure_hash,
        )
        monkeypatch.setattr(
            service, "_get_accessible_structure_snapshot",
            lambda *a: SimpleNamespace(id="snapshot", edit_revision=0),
        )
        monkeypatch.setattr(module, "structure_snapshot_source", lambda row: source)
        model = SimpleNamespace(
            rooms=[SimpleNamespace(id="room", polygon=[0, 1, 2, 3])],
            walls=[], structural_elements=[], openings=[],
        )
        monkeypatch.setattr(
            module, "SpatialModelBuilder", lambda: SimpleNamespace(build=lambda s: model),
        )
        monkeypatch.setattr(module, "validate_layout", lambda *a, **kw: [])
        monkeypatch.setattr(service, "get_structure_layout", lambda *a, **kw: current)
        yield SimpleNamespace(db=db, service=service, current=current, items=items)
    engine.dispose()


def _request(context, items, *, version=True, revision=0):
    return SaveLayoutOverrideRequest(
        expected_revision=revision,
        expected_ruleset_version=context.current.ruleset_version if version else None,
        expected_structure_hash=context.current.structure_hash if version else None,
        rooms=[RoomLayoutOverrideInput(room_id="room", items=items)],
    )


def _saved(context):
    return context.db.query(db_models.FurnitureLayoutOverride).one()


@pytest.mark.parametrize("chairs", ["omitted", "unchanged", "transformed"])
def test_move_root_expands_current_group_and_preserves_other_items(context, chairs):
    root = context.items[0].model_copy(update={
        "x_mm": 3000, "y_mm": 2500, "orientation_deg": 90,
        "group_id": "forged", "width_mm": 9999,
    })
    changes = [root]
    if chairs == "unchanged":
        changes.extend(context.items[1:3])
    elif chairs == "transformed":
        changes.extend([
            context.items[1].model_copy(update={"x_mm": 3000, "y_mm": 3100, "orientation_deg": 90}),
            context.items[2].model_copy(update={"x_mm": 3000, "y_mm": 1900, "orientation_deg": 90}),
        ])
    context.service.save_layout_override("snapshot", "user", _request(context, changes))
    rows = _saved(context).overrides["room"]
    assert len(rows) == 4
    for row, expected_y in zip(rows[:3], [2500, 3100, 1900], strict=True):
        assert row["x_mm"] == pytest.approx(3000)
        assert row["y_mm"] == pytest.approx(expected_y)
        assert row["orientation_deg"] == pytest.approx(90)
        assert row["group_id"] == "opaque-group"
        assert row["width_mm"] == 400
    assert rows[2]["seat_index"] == 3
    assert rows[3] == context.items[3].model_dump()
    assert context.items[0].x_mm == 2000


@pytest.mark.parametrize("change", [
    {"x_mm": 2700}, {"orientation_deg": 15}, {"x_mm": float("nan")},
])
@pytest.mark.parametrize("with_root", [False, True])
def test_independent_chair_pose_rejected_even_with_forged_identity(context, change, with_root):
    chair = context.items[1].model_copy(update={
        **change, "group_id": None, "parent_slot_id": None,
        "seat_index": None, "dining_rule_version": None,
    })
    changes = [chair]
    if with_root:
        changes.append(context.items[0].model_copy(update={"x_mm": 3000}))
    with pytest.raises(module.LayoutValidationError) as error:
        context.service.save_layout_override("snapshot", "user", _request(context, changes))
    assert "dining_chair_pose_locked" in {v.kind for v in error.value.violations}
    assert context.db.query(db_models.FurnitureLayoutOverride).count() == 0


@pytest.mark.parametrize("missing", ["both", "expected_ruleset_version", "expected_structure_hash"])
def test_revision_zero_group_requires_current_identity(context, missing):
    request = _request(context, [context.items[0]], version=missing != "both")
    if missing != "both":
        request = request.model_copy(update={missing: None})
    with pytest.raises(module.LayoutValidationError) as error:
        context.service.save_layout_override("snapshot", "user", request)
    assert error.value.violations[0].kind == "layout_context_stale"
    assert context.db.query(db_models.FurnitureLayoutOverride).count() == 0


@pytest.mark.parametrize("field,value", [
    ("expected_ruleset_version", -1), ("expected_structure_hash", "old"),
])
def test_stale_group_context_rejected(context, field, value):
    request = _request(context, [context.items[0]]).model_copy(update={field: value})
    with pytest.raises(module.LayoutValidationError):
        context.service.save_layout_override("snapshot", "user", request)


def test_legacy_non_group_save_without_context_remains_supported(context):
    context.current.rooms[0].items = [context.items[3]]
    request = _request(context, [context.items[3].model_copy(update={"x_mm": 4100})], version=False)
    context.service.save_layout_override("snapshot", "user", request)
    assert _saved(context).overrides["room"][0]["x_mm"] == 4100


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("failure", ["fixed_member_count", "fixed_member_pose"])
def test_final_solver_group_validation_failure_rolls_back(context, monkeypatch, existing, failure):
    before = None
    if existing:
        context.service.save_layout_override(
            "snapshot", "user", _request(context, [context.items[0]]),
        )
        before = deepcopy(_saved(context).overrides)
    calls = []

    def final_solver(*args, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return context.current
        # 最终求解器负责固定组成员数量/姿态复验；模拟其拒绝，检查真实 flush 后回滚。
        pending = _saved(context)
        assert pending.layout_revision == (2 if existing else 1)
        assert pending.overrides["room"][1]["x_mm"] == pytest.approx(3100)
        raise LayoutSolverError("LAYOUT_SOLVER_INFEASIBLE", failure, room_id="room")

    monkeypatch.setattr(context.service, "get_structure_layout", final_solver)
    request = _request(
        context, [context.items[0].model_copy(update={"x_mm": 2500})], revision=int(existing),
    )
    with pytest.raises(LayoutSolverError, match=failure):
        context.service.save_layout_override("snapshot", "user", request)
    assert len(calls) == 2
    assert all(call["allow_partial"] is False for call in calls)
    if existing:
        assert _saved(context).layout_revision == 1
        assert _saved(context).overrides == before
    else:
        assert context.db.query(db_models.FurnitureLayoutOverride).count() == 0


def test_view_item_round_trip_preserves_four_group_fields(context):
    for view in context.items:
        restored = module._item_to_view(module._view_to_item(view))
        for field in ("group_id", "parent_slot_id", "seat_index", "dining_rule_version"):
            assert getattr(restored, field) == getattr(view, field)
