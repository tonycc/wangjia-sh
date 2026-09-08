from dataclasses import replace

import pytest

from app.domains.rendering.cp_sat_layout import LayoutSolverError
from app.domains.rendering.placement_rules import PlacementEvidence
from app.domains.rendering.placement_snapshot import (
    placement_evidence_document,
    snapshot_placement_evidence_by_slot,
)


def _record(evidence=None, **values):
    return {
        "room_id": "r1",
        "slot_id": "s1",
        "placement_evidence": placement_evidence_document(evidence),
        **values,
    }


def test_snapshot_roundtrip_keeps_only_confirmed_inputs_including_skipped_slots():
    evidence = PlacementEvidence(
        mounting_mode="wall",
        installation_confirmed=True,
        wall_support_available=True,
        wall_mount_elevation_mm=1200,
        confirmed_conditions=frozenset({"condition-b", "condition-a"}),
    )
    document = placement_evidence_document(evidence)
    assert document["confirmed_conditions"] == ["condition-a", "condition-b"]
    record = _record(evidence, selected_in_layout=False)
    restored = snapshot_placement_evidence_by_slot([record], room_id="r1")
    assert restored == {"s1": evidence}
    assert snapshot_placement_evidence_by_slot([record], room_id="r2") == {}


@pytest.mark.parametrize("record", [{"room_id": "r1", "slot_id": "s1"}, _record()])
def test_absent_evidence_never_creates_confirmation(record):
    assert snapshot_placement_evidence_by_slot([record], room_id="r1") == {}


@pytest.mark.parametrize(
    "changes",
    [
        {"schema_version": 2},
        {"installation_confirmed": "false"},
        {"floor_support_available": 1},
        {"wall_mount_elevation_mm": float("nan")},
        {"support_top_elevation_mm": -1},
        {"mounting_mode": "unknown"},
        {"unknown": True},
        {"confirmed_conditions": [1]},
    ],
)
def test_malformed_snapshot_fails_closed(changes):
    record = _record(PlacementEvidence())
    record["placement_evidence"].update(changes)
    with pytest.raises(LayoutSolverError) as error:
        snapshot_placement_evidence_by_slot([record], room_id="r1")
    assert error.value.code == "LAYOUT_PLACEMENT_UNRESOLVED"


def test_snapshot_does_not_default_missing_confirmation():
    record = _record(PlacementEvidence())
    del record["placement_evidence"]["installation_confirmed"]
    with pytest.raises(LayoutSolverError):
        snapshot_placement_evidence_by_slot([record], room_id="r1")


def test_duplicate_slot_is_not_silently_overwritten():
    evidence = PlacementEvidence()
    with pytest.raises(LayoutSolverError):
        snapshot_placement_evidence_by_slot(
            [_record(evidence), _record(replace(evidence, installation_confirmed=True))],
            room_id="r1",
        )
