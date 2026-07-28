import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.domains.rendering.recovery_contracts import (
    RECOVERY_ACTION_LOCAL_BBOX_REPAIR,
    RECOVERY_MODE_EXECUTE,
    RECOVERY_MODE_PLAN_ONLY,
    EditComparisonReportV1,
    RecoveryDecisionV1,
    RecoveryPolicyV1,
    RepairRegionV1,
    canonical_recovery_json,
    canonical_recovery_sha256,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"
GOLDEN_PATH = FIXTURES_DIR / "recovery_canonical_v1_golden.json"


def _hash(letter: str) -> str:
    return letter * 64


def _region() -> RepairRegionV1:
    return RepairRegionV1(
        target_object_id="furniture-slot-1",
        source="instance_expected",
        source_asset_content_hash=_hash("a"),
        normalized_bbox=(0.1, 0.2, 0.4, 0.6),
        pixel_bbox=(205, 410, 819, 1229),
        source_width=2048,
        source_height=2048,
        padding_policy_version="repair-padding-v1",
    )


def _execute_policy() -> RecoveryPolicyV1:
    return RecoveryPolicyV1(
        mode=RECOVERY_MODE_EXECUTE,
        max_total_cost_fen=100,
        deadline_seconds=60,
        quality_admission_decision="GO",
        quality_admission_record_hash=_hash("b"),
        quality_policy_hash=_hash("c"),
        quality_model_config_hash=_hash("d"),
        primary_model_config_hash=_hash("e"),
        repair_model_config_hash=_hash("f"),
    )


def test_execute_policy_requires_go_budget_deadline_and_hashes() -> None:
    with pytest.raises(ValidationError):
        RecoveryPolicyV1(mode=RECOVERY_MODE_EXECUTE)

    policy = _execute_policy()
    assert policy.mode == RECOVERY_MODE_EXECUTE
    assert len(policy.policy_hash) == 64


def test_execute_policy_without_q3_requires_only_generation_hashes() -> None:
    policy = RecoveryPolicyV1(
        mode=RECOVERY_MODE_EXECUTE,
        max_total_cost_fen=100,
        deadline_seconds=60,
        primary_model_config_hash=_hash("e"),
        repair_model_config_hash=_hash("f"),
        q3_required=False,
    )

    assert policy.q3_required is False
    assert policy.quality_admission_decision == "EXTEND"


def test_repair_region_is_bound_to_source_candidate_canvas() -> None:
    region = _region()
    assert len(region.region_hash) == 64

    with pytest.raises(ValidationError):
        RepairRegionV1.model_validate(
            {**region.model_dump(), "pixel_bbox": (0, 0, 2050, 1229)}
        )


def test_decision_hash_is_stable_and_mode_is_part_of_canonical_document() -> None:
    base = {
        "policy_version": "recovery-v1",
        "action": RECOVERY_ACTION_LOCAL_BBOX_REPAIR,
        "scope": "local",
        "source_asset_content_hash": _hash("a"),
        "source_report_hashes": (_hash("c"), _hash("b")),
        "issue_codes": (
            "quality_structure_furniture_missing",
            "quality_wireframe_leak_local",
        ),
        "target_object_ids": ("slot-b", "slot-a"),
        "repair_region": _region(),
        "generation_attempts_used": 1,
        "repair_attempts_used": 0,
        "projected_cost_fen": 10,
        "budget_remaining_fen": 90,
        "reason_code": "eligible_single_object_local_issue",
    }
    plan_only = RecoveryDecisionV1(mode=RECOVERY_MODE_PLAN_ONLY, **base)
    reordered = RecoveryDecisionV1(
        mode=RECOVERY_MODE_PLAN_ONLY,
        **{**base, "source_report_hashes": tuple(reversed(base["source_report_hashes"]))},
    )
    execute = RecoveryDecisionV1(mode=RECOVERY_MODE_EXECUTE, **base)

    assert plan_only.decision_hash == reordered.decision_hash
    assert plan_only.decision_hash != execute.decision_hash
    assert plan_only.canonical_document()["mode"] == RECOVERY_MODE_PLAN_ONLY


def test_canonical_json_normalizes_keys_and_floats_and_rejects_nonfinite_values() -> None:
    assert canonical_recovery_json({"b": 1.0, "a": 0.12345678}) == (
        '{"a":0.123457,"b":1.0}'
    )
    with pytest.raises(ValueError):
        canonical_recovery_json({"value": float("nan")})


def test_canonical_json_matches_golden_fixture() -> None:
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    assert canonical_recovery_json(golden["payload"]) == golden["canonical_json"]
    assert canonical_recovery_sha256(golden["payload"]) == golden["sha256"]


def test_edit_comparison_hash_ignores_issue_input_order() -> None:
    report = EditComparisonReportV1(
        policy_version="edit-comparison-v1",
        source_asset_content_hash=_hash("a"),
        candidate_asset_content_hash=_hash("b"),
        repair_region_hash=_hash("c"),
        dimension_match=True,
        crop_and_fov_match=True,
        target_region_improvement="pass",
        protected_region_pixel_drift=0.0,
        protected_region_edge_drift=0.0,
        opening_structure_result="pass",
        q3_candidate_result="pass",
        decision="EDIT_ACCEPTED",
        issue_codes=("quality_edit_rejected_drift", "quality_edit_region_invalid"),
    )
    reordered = EditComparisonReportV1.model_validate(
        {**report.model_dump(), "issue_codes": tuple(reversed(report.issue_codes))}
    )
    assert report.report_hash == reordered.report_hash
