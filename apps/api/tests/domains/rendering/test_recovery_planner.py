import pytest

from app.domains.rendering import error_codes
from app.domains.rendering.recovery_contracts import (
    RECOVERY_ACTION_ACCEPT_PRIMARY,
    RECOVERY_ACTION_DEFER,
    RECOVERY_ACTION_FAIL,
    RECOVERY_ACTION_GLOBAL_REGENERATE,
    RECOVERY_ACTION_LOCAL_BBOX_REPAIR,
    RECOVERY_ACTION_USE_BACKUP_MODEL,
    RECOVERY_MODE_EXECUTE,
    RECOVERY_MODE_PLAN_ONLY,
    RecoveryPolicyV1,
    RepairRegionV1,
)
from app.domains.rendering.recovery_planner import (
    RecoveryPlanningInputV1,
    issue_priority,
    plan_recovery,
)


def _hash(letter: str) -> str:
    return letter * 64


def _policy(mode: str = RECOVERY_MODE_PLAN_ONLY) -> RecoveryPolicyV1:
    values = {"mode": mode, "max_total_cost_fen": 100, "deadline_seconds": 60}
    if mode == RECOVERY_MODE_EXECUTE:
        values.update(
            {
                "quality_admission_decision": "GO",
                "quality_admission_record_hash": _hash("a"),
                "quality_policy_hash": _hash("b"),
                "quality_model_config_hash": _hash("c"),
                "primary_model_config_hash": _hash("d"),
                "repair_model_config_hash": _hash("e"),
            }
        )
    return RecoveryPolicyV1(**values)


def _region() -> RepairRegionV1:
    return RepairRegionV1(
        target_object_id="slot-1",
        source="instance_expected",
        source_asset_content_hash=_hash("a"),
        normalized_bbox=(0.1, 0.1, 0.4, 0.4),
        pixel_bbox=(100, 100, 400, 400),
        source_width=1000,
        source_height=1000,
        padding_policy_version="repair-padding-v1",
    )


def _input(**updates: object) -> RecoveryPlanningInputV1:
    values: dict[str, object] = {
        "source_asset_content_hash": _hash("a"),
        "source_report_hashes": (_hash("b"),),
        "issue_codes": (),
        "projected_cost_fen": 10,
        "budget_remaining_fen": 100,
    }
    values.update(updates)
    return RecoveryPlanningInputV1(**values)


def test_input_or_capability_issue_wins_over_all_other_actions() -> None:
    decision = plan_recovery(
        _policy(),
        _input(
            issue_codes=(
                error_codes.QUALITY_STRUCTURE_FURNITURE_MISSING,
                error_codes.CAPABILITY_MULTI_IMAGE_UNSUPPORTED,
            ),
            repair_region=_region(),
        ),
    )
    assert decision.action == RECOVERY_ACTION_FAIL
    assert decision.reason_code == "input_or_capability_failure"


def test_input_or_capability_issue_wins_over_q3_unknown() -> None:
    decision = plan_recovery(
        _policy(),
        _input(
            issue_codes=(error_codes.CAPABILITY_MULTI_IMAGE_UNSUPPORTED,),
            q3_state="UNKNOWN",
            q3_unknown_reason="low_confidence",
        ),
    )
    assert decision.action == RECOVERY_ACTION_FAIL
    assert decision.reason_code == "input_or_capability_failure"


@pytest.mark.parametrize(
    ("issue_codes", "updates", "expected_action"),
    [
        (
            (error_codes.QUALITY_STRUCTURE_OPENING_MISSING,),
            {},
            RECOVERY_ACTION_GLOBAL_REGENERATE,
        ),
        (
            (error_codes.QUALITY_STRUCTURE_FURNITURE_MISSING,),
            {"repair_region": _region(), "target_object_ids": ("slot-1",)},
            RECOVERY_ACTION_LOCAL_BBOX_REPAIR,
        ),
        (
            (error_codes.QUALITY_STRUCTURE_FURNITURE_MISSING,),
            {"primary_deliverable": True, "budget_remaining_fen": 0},
            RECOVERY_ACTION_ACCEPT_PRIMARY,
        ),
        (
            (error_codes.PROVIDER_TIMEOUT,),
            {"generation_attempts_used": 2, "backup_available": True},
            RECOVERY_ACTION_USE_BACKUP_MODEL,
        ),
    ],
)
def test_issue_combination_matrix(
    issue_codes: tuple[str, ...],
    updates: dict[str, object],
    expected_action: str,
) -> None:
    decision = plan_recovery(_policy(), _input(issue_codes=issue_codes, **updates))
    assert decision.action == expected_action


def test_global_issue_wins_over_local_issue() -> None:
    decision = plan_recovery(
        _policy(),
        _input(
            issue_codes=(
                error_codes.QUALITY_STRUCTURE_FURNITURE_MISSING,
                error_codes.QUALITY_STRUCTURE_OPENING_MISSING,
            ),
            repair_region=_region(),
        ),
    )
    assert decision.action == RECOVERY_ACTION_GLOBAL_REGENERATE


def test_single_local_issue_uses_one_bbox_repair() -> None:
    decision = plan_recovery(
        _policy(),
        _input(
            issue_codes=(error_codes.QUALITY_STRUCTURE_FURNITURE_MISSING,),
            target_object_ids=("slot-1",),
            repair_region=_region(),
        ),
    )
    assert decision.action == RECOVERY_ACTION_LOCAL_BBOX_REPAIR
    assert decision.repair_region is not None


def test_q3_unknown_defers_in_plan_only_and_fails_in_execute() -> None:
    shadow = plan_recovery(
        _policy(),
        _input(q3_state="UNKNOWN", q3_unknown_reason="low_confidence"),
    )
    execute = plan_recovery(
        _policy(RECOVERY_MODE_EXECUTE),
        _input(q3_state="UNKNOWN", q3_unknown_reason="low_confidence"),
    )
    assert shadow.action == RECOVERY_ACTION_DEFER
    assert execute.action == RECOVERY_ACTION_FAIL
    assert execute.reason_code == error_codes.SYSTEM_CANDIDATE_SELECTION_UNCERTAIN


def test_q3_fail_without_actionable_issue_fails_closed() -> None:
    decision = plan_recovery(
        _policy(RECOVERY_MODE_EXECUTE),
        _input(q3_state="FAIL"),
    )

    assert decision.action == RECOVERY_ACTION_FAIL
    assert decision.reason_code == "q3_failed_without_actionable_issue"


def test_action_specific_cost_is_used_for_repair_decision() -> None:
    decision = plan_recovery(
        _policy(),
        _input(
            issue_codes=(error_codes.QUALITY_STRUCTURE_FURNITURE_MISSING,),
            target_object_ids=("slot-1",),
            repair_region=_region(),
            projected_cost_fen=999,
            generation_cost_fen=80,
            repair_cost_fen=40,
            budget_remaining_fen=50,
        ),
    )
    assert decision.action == RECOVERY_ACTION_LOCAL_BBOX_REPAIR
    assert decision.projected_cost_fen == 40


def test_global_recovery_budget_exhaustion_fails_without_backup() -> None:
    decision = plan_recovery(
        _policy(RECOVERY_MODE_EXECUTE),
        _input(
            issue_codes=(error_codes.QUALITY_STRUCTURE_SEVERE_DRIFT,),
            generation_cost_fen=51,
            budget_remaining_fen=50,
        ),
    )
    assert decision.action == RECOVERY_ACTION_FAIL
    assert decision.reason_code == error_codes.SYSTEM_RECOVERY_BUDGET_EXHAUSTED


def test_deadline_blocks_paid_recovery_but_keeps_deliverable_primary() -> None:
    failed = plan_recovery(
        _policy(RECOVERY_MODE_EXECUTE),
        _input(
            issue_codes=(error_codes.QUALITY_STRUCTURE_SEVERE_DRIFT,),
            deadline_exceeded=True,
        ),
    )
    fallback = plan_recovery(
        _policy(RECOVERY_MODE_EXECUTE),
        _input(
            issue_codes=(error_codes.QUALITY_STRUCTURE_SEVERE_DRIFT,),
            deadline_exceeded=True,
            primary_deliverable=True,
        ),
    )
    assert failed.action == RECOVERY_ACTION_FAIL
    assert failed.reason_code == error_codes.SYSTEM_RECOVERY_DEADLINE_EXCEEDED
    assert fallback.action == RECOVERY_ACTION_ACCEPT_PRIMARY


def test_unrepairable_local_issue_keeps_deliverable_primary() -> None:
    decision = plan_recovery(
        _policy(),
        _input(
            issue_codes=(error_codes.QUALITY_WIREFRAME_LEAK_LOCAL,),
            primary_deliverable=True,
            budget_remaining_fen=0,
        ),
    )
    assert decision.action == RECOVERY_ACTION_ACCEPT_PRIMARY


def test_priority_places_global_before_local() -> None:
    assert issue_priority(error_codes.QUALITY_STRUCTURE_OPENING_MISSING) < issue_priority(
        error_codes.QUALITY_STRUCTURE_FURNITURE_MISSING
    )
