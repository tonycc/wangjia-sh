import pytest
from ortools.sat.python import cp_model

from app.domains.rendering.cp_sat_layout import (
    CpSatPlacementCandidate,
    LayoutSolverError,
    select_layout_candidates,
)


def _candidate(
    candidate_id: str,
    slot_id: str,
    score: int,
    *,
    requires: str | None = None,
    area_mm2: int = 0,
) -> CpSatPlacementCandidate:
    return CpSatPlacementCandidate(
        candidate_id=candidate_id,
        slot_id=slot_id,
        score=score,
        area_mm2=area_mm2,
        requires_candidate_id=requires,
    )


def test_selects_best_global_non_conflicting_combination() -> None:
    selected = select_layout_candidates(
        [
            _candidate("sofa-best", "sofa", 10),
            _candidate("sofa-second", "sofa", 6),
            _candidate("table", "table", 8),
        ],
        {("sofa-best", "table")},
        room_id="living-room",
    )

    assert selected == {"sofa-second", "table"}


def test_dependent_candidate_requires_its_anchor_candidate() -> None:
    selected = select_layout_candidates(
        [
            _candidate("sofa-a", "sofa", 1),
            _candidate("sofa-b", "sofa", 50),
            _candidate("coffee-a", "coffee", 100, requires="sofa-a"),
        ],
        set(),
        room_id="living-room",
    )

    assert selected == {"sofa-a", "coffee-a"}


def test_anchor_candidate_requires_matching_dependent_slot_when_group_is_complete() -> None:
    selected = select_layout_candidates(
        [
            _candidate("table-a", "table", 10),
            _candidate("table-b", "table", 100),
            _candidate("sideboard-a", "sideboard", 20, requires="table-a"),
        ],
        set(),
        room_id="dining-room",
        required_slot_ids=frozenset({"table"}),
        dependent_slot_requirements=frozenset({("table", "sideboard")}),
    )

    assert selected == {"table-a", "sideboard-a"}


def test_required_slot_and_minimum_area_are_hard_constraints() -> None:
    selected = select_layout_candidates(
        [
            _candidate("sofa-small", "sofa", 100, area_mm2=100),
            _candidate("sofa-large", "sofa", 10, area_mm2=500),
            _candidate("optional", "decor", 1, area_mm2=50),
        ],
        set(),
        room_id="living-room",
        required_slot_ids=frozenset({"sofa"}),
        minimum_selected_area_mm2=500,
    )

    assert "sofa-large" in selected


def test_missing_required_slot_is_reported_as_infeasible() -> None:
    with pytest.raises(LayoutSolverError) as exc_info:
        select_layout_candidates(
            [_candidate("decor", "decor", 1)],
            set(),
            room_id="living-room",
            required_slot_ids=frozenset({"sofa"}),
        )

    assert exc_info.value.code == "LAYOUT_SOLVER_INFEASIBLE"
    assert exc_info.value.room_id == "living-room"


@pytest.mark.parametrize(
    ("candidates", "conflicts"),
    [
        (
            [_candidate("duplicate", "a", 1), _candidate("duplicate", "b", 2)],
            set(),
        ),
        ([_candidate("known", "a", 1, requires="missing")], set()),
        ([_candidate("known", "a", 1)], {("known", "missing")}),
    ],
)
def test_rejects_invalid_candidate_model(
    candidates: list[CpSatPlacementCandidate],
    conflicts: set[tuple[str, str]],
) -> None:
    with pytest.raises(LayoutSolverError) as exc_info:
        select_layout_candidates(candidates, conflicts, room_id="room-1")

    assert exc_info.value.code == "LAYOUT_SOLVER_MODEL_INVALID"
    assert exc_info.value.room_id == "room-1"


@pytest.mark.parametrize("solver_status", [cp_model.UNKNOWN, cp_model.FEASIBLE])
def test_incomplete_solve_is_reported_without_returning_partial_layout(
    monkeypatch,
    solver_status: int,
) -> None:
    monkeypatch.setattr(
        cp_model.CpSolver,
        "solve",
        lambda _solver, _model: solver_status,
    )

    with pytest.raises(LayoutSolverError) as exc_info:
        select_layout_candidates(
            [_candidate("candidate", "slot", 1)],
            set(),
            room_id="room-timeout",
        )

    assert exc_info.value.code == "LAYOUT_SOLVER_TIMEOUT"
    assert exc_info.value.retryable is True
    assert exc_info.value.room_id == "room-timeout"
