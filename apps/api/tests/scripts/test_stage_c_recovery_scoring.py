from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import stage_c_recovery_scoring
from scripts.score_stage_c_recovery_calibration import _verify_hash, export_db_evidence
from tests.eval.eval_schema_helpers import (
    assert_no_forbidden_content,
    load_schema,
    validate,
)

HASHES = {
    "annotations_sha256": "a" * 64,
    "reveal_map_sha256": "b" * 64,
    "bindings_sha256": "c" * 64,
    "manifest_sha256": "d" * 64,
}
API_ROOT = Path(__file__).resolve().parents[2]
ADMISSION_PROFILE_PATH = (
    API_ROOT / "eval/policies/d6c-controlled-manual-review-v1.json"
)


def _label(panel_id: str, deliverable: bool | None, improved: bool | None) -> dict:
    return {
        "panel_id": panel_id,
        "deliverable": deliverable,
        "target_issue_improved": improved,
        "protected_region_drift": False if improved is not None else None,
    }


def _documents() -> tuple[dict, dict, dict]:
    output_a = {"attempt_alias": "run-case-a-0", "output_index": 0}
    output_b = {"attempt_alias": "run-case-b-0", "output_index": 0}
    annotations = {
        "schema_version": "stage-c-recovery-human-annotation-v1",
        "eval_set": "stage-c-recovery-execute-v1",
        "records": [
            {
                "case_id": "case-a",
                "output_ref": output_a,
                "split": "calibration",
                "strata": {"space_type": "living_room"},
                "target_issue_group": "no_blocking_issue",
                "panels": [{"panel_id": "panel-a1b2c3"}],
                "raters": [],
                "adjudication": {
                    "status": "agree",
                    "final": {
                        "panels": [_label("panel-a1b2c3", True, None)],
                        "final_selection": "panel-a1b2c3",
                    },
                },
            },
            {
                "case_id": "case-b",
                "output_ref": output_b,
                "split": "calibration",
                "strata": {"space_type": "bedroom"},
                "target_issue_group": "single_furniture_missing",
                "panels": [
                    {"panel_id": "panel-d4e5f6"},
                    {"panel_id": "panel-123abc"},
                ],
                "raters": [],
                "adjudication": {
                    "status": "agree",
                    "final": {
                        "panels": [
                            _label("panel-d4e5f6", False, False),
                            _label("panel-123abc", True, True),
                        ],
                        "final_selection": "panel-123abc",
                    },
                },
            },
        ],
    }
    reveal = {
        "schema_version": "stage-c-recovery-reveal-map-v1",
        "eval_set": "stage-c-recovery-execute-v1",
        "run_label": "stage-c-calibration-test",
        "split": "calibration",
        "records": [
            {
                "case_id": "case-a",
                "output_ref": output_a,
                "panels": [
                    {
                        "panel_id": "panel-a1b2c3",
                        "render_asset_id": "asset-a",
                        "action": "PRIMARY",
                        "variant": "ai_primary",
                        "status": "selected",
                    }
                ],
            },
            {
                "case_id": "case-b",
                "output_ref": output_b,
                "panels": [
                    {
                        "panel_id": "panel-d4e5f6",
                        "render_asset_id": "asset-b1",
                        "action": "PRIMARY",
                        "variant": "ai_primary",
                        "status": "candidate",
                    },
                    {
                        "panel_id": "panel-123abc",
                        "render_asset_id": "asset-b2",
                        "action": "GLOBAL_REGENERATE",
                        "variant": "ai_regenerated",
                        "status": "selected",
                    },
                ],
            },
        ],
    }
    bindings = {
        "schema_version": "stage-c-recovery-run-bindings-v1",
        "eval_set": "stage-c-recovery-execute-v1",
        "run_label": "stage-c-calibration-test",
        "split": "calibration",
        "recovery_mode": "execute",
        "bindings": [
            {
                "case_id": "case-a",
                "output_ref": output_a,
                "render_scene_id": "scene-a",
                "scene_status": "SUCCEEDED",
                "candidates": [
                    {
                        "render_asset_id": "asset-a",
                        "variant": "ai_primary",
                        "status": "selected",
                    }
                ],
            },
            {
                "case_id": "case-b",
                "output_ref": output_b,
                "render_scene_id": "scene-b",
                "scene_status": "SUCCEEDED",
                "candidates": [
                    {
                        "render_asset_id": "asset-b1",
                        "variant": "ai_primary",
                        "status": "candidate",
                    },
                    {
                        "render_asset_id": "asset-b2",
                        "variant": "ai_regenerated",
                        "status": "selected",
                    },
                ],
            },
        ],
    }
    for record in annotations["records"]:
        final_label = record["adjudication"]["final"]
        record["raters"] = [
            {"rater_alias": "rater-a", "label": deepcopy(final_label)},
            {"rater_alias": "rater-b", "label": deepcopy(final_label)},
        ]
    return annotations, reveal, bindings


def _attempts() -> list[dict]:
    key_a = ("case-a", "run-case-a-0", 0)
    key_b = ("case-b", "run-case-b-0", 0)

    def row(
        key: tuple[str, str, int],
        attempt_type: str,
        action: str,
        attempt_no: int,
        *,
        input_hash: str,
    ) -> dict:
        return {
            "key": key,
            "attempt_type": attempt_type,
            "action": action,
            "attempt_no": attempt_no,
            "status": "SUCCEEDED",
            "duration_ms": attempt_no * 100,
            "usage_json": {"image_count": 1},
            "unit_price_snapshot_json": {"currency": "CNY", "per_image": "0.10"},
            "input_hash": input_hash,
            "provider_receipt": True,
            "error_code": None,
        }

    return [
        row(key_a, "generation", "PRIMARY", 1, input_hash="gen-a"),
        row(key_a, "quality_vlm", "PRIMARY", 1, input_hash="q3-a"),
        row(key_b, "generation", "PRIMARY", 1, input_hash="gen-b"),
        row(key_b, "quality_vlm", "PRIMARY", 1, input_hash="q3-b"),
        row(key_b, "generation", "GLOBAL_REGENERATE", 2, input_hash="gen-b"),
        row(key_b, "quality_vlm", "GLOBAL_REGENERATE", 2, input_hash="q3-b2"),
    ]


def _provenance() -> dict:
    return {
        ("case-a", "run-case-a-0", 0): {
            "selected": True,
            "complete": True,
            "missing_categories": [],
        },
        ("case-b", "run-case-b-0", 0): {
            "selected": True,
            "complete": True,
            "missing_categories": [],
        },
    }


def _score(
    *,
    annotations: dict | None = None,
    reveal: dict | None = None,
    bindings: dict | None = None,
    attempts: list[dict] | None = None,
) -> dict:
    default_annotations, default_reveal, default_bindings = _documents()
    return stage_c_recovery_scoring.score_calibration(
        annotations=annotations or default_annotations,
        reveal_map=reveal or default_reveal,
        bindings=bindings or default_bindings,
        required_problem_groups=[
            "single_furniture_missing",
            "q3_timeout_invalid_or_low_confidence",
        ],
        attempts=attempts or _attempts(),
        provenance=_provenance(),
        frozen_hashes=HASHES,
    )


def _sync_agree(record: dict) -> None:
    final_label = record["adjudication"]["final"]
    for rater in record["raters"]:
        rater["label"] = deepcopy(final_label)


def _admission_profile() -> tuple[dict, str]:
    profile = json.loads(ADMISSION_PROFILE_PATH.read_text(encoding="utf-8"))
    profile_hash = hashlib.sha256(ADMISSION_PROFILE_PATH.read_bytes()).hexdigest()
    return profile, profile_hash


def _ready_v1_summary() -> dict:
    summary = _score()
    summary["frozen_inputs"]["output_count"] = 39
    summary["human_evaluation"]["unknown_label_count"] = 0
    summary["human_evaluation"]["unknown_selection_count"] = 0
    summary["human_evaluation"]["by_action"].pop("GLOBAL_REGENERATE", None)
    summary["human_evaluation"]["by_action"]["LOCAL_BBOX_REPAIR"] = {
        "candidate_count": 1,
        "deliverable_rate": {
            "numerator": 1,
            "denominator": 1,
        },
        "target_issue_improved_rate": {
            "numerator": 1,
            "denominator": 1,
        },
        "protected_region_drift_rate": {
            "numerator": 0,
            "denominator": 1,
        },
    }
    summary["selection"]["human_no_result_rate"].update(
        {"numerator": 3, "denominator": 39}
    )
    required = summary["coverage"]["required_problem_groups"]
    summary["coverage"]["directly_covered_required_groups"] = required
    summary["coverage"]["missing_required_problem_groups"] = []
    summary["coverage"]["local_repair_candidate_count"] = 1
    operations = summary["operations"]
    operations["output_latency_ms"]["p95"] = 100_000
    operations["cost"].update(
        {
            "currency": "CNY",
            "known_total": 10.0,
            "unknown_cost_attempts": 0,
            "fully_costed_outputs": 39,
            "mean_per_fully_costed_output": 0.3,
        }
    )
    operations["duplicate_paid_calls"].update(
        {"unexpected_count": 0, "paid_after_success_count": 0}
    )
    operations["selected_provenance"]["selected_output_count"] = 39
    operations["selected_provenance"]["complete"].update(
        {"numerator": 39, "denominator": 39}
    )
    return summary


def _blocked_v1_summary() -> dict:
    summary = _ready_v1_summary()
    summary["selection"]["human_no_result_rate"].update(
        {"numerator": 5, "denominator": 39}
    )
    required = summary["coverage"]["required_problem_groups"]
    summary["coverage"]["directly_covered_required_groups"] = required[1:]
    summary["coverage"]["missing_required_problem_groups"] = required[:1]
    summary["coverage"]["local_repair_candidate_count"] = 0
    summary["human_evaluation"]["by_action"].pop("LOCAL_BBOX_REPAIR")
    summary["human_evaluation"]["by_action"]["GLOBAL_REGENERATE"] = (
        _score()["human_evaluation"]["by_action"]["GLOBAL_REGENERATE"]
    )
    summary["operations"]["cost"]["unknown_cost_attempts"] = 1
    return summary


def test_calibration_summary_scores_actions_selection_and_schema() -> None:
    summary = _score()

    validate(summary, load_schema("stage-c-recovery-calibration-summary-v1"))
    assert summary["calibration_verdict"] == "EXTEND"
    assert summary["human_evaluation"]["by_action"]["PRIMARY"]["candidate_count"] == 2
    assert (
        summary["human_evaluation"]["by_action"]["GLOBAL_REGENERATE"][
            "target_issue_improved_rate"
        ]["numerator"]
        == 1
    )
    assert summary["selection"]["system_selection_match_rate"]["numerator"] == 2
    assert summary["coverage"]["missing_required_problem_groups"] == [
        "q3_timeout_invalid_or_low_confidence"
    ]
    assert "local_repair_candidates_missing" in summary["blockers"]
    assert_no_forbidden_content(summary)
    serialized = json.dumps(summary, sort_keys=True)
    for forbidden in ("asset-a", "scene-a", "https://", "provider_request"):
        assert forbidden not in serialized


def test_controlled_admission_profile_and_summary_v2_are_schema_valid() -> None:
    profile, profile_hash = _admission_profile()
    validate(profile, load_schema("d6c-controlled-admission-profile-v1"))

    summary = stage_c_recovery_scoring.apply_controlled_admission_profile(
        _ready_v1_summary(),
        admission_profile=profile,
        admission_profile_sha256=profile_hash,
    )

    validate(summary, load_schema("stage-c-recovery-calibration-summary-v2"))
    assert summary["calibration_verdict"] == "READY_FOR_HOLDOUT"
    assert summary["blockers"] == []
    assert summary["admission_profile"] == {
        "profile_name": "d6c-controlled-manual-review-v1",
        "release_tier": "controlled_manual_review",
        "automatic_user_delivery_enabled": False,
        "manual_review_rate": 1.0,
        "statistical_claim_scope": "controlled_operational_evidence_only",
        "public_production_thresholds_status": "UNPROVEN_NOT_WAIVED",
    }
    assert summary["frozen_inputs"]["admission_profile_sha256"] == profile_hash


def test_old_calibration_remains_extend_under_controlled_profile() -> None:
    profile, profile_hash = _admission_profile()

    summary = stage_c_recovery_scoring.apply_controlled_admission_profile(
        _blocked_v1_summary(),
        admission_profile=profile,
        admission_profile_sha256=profile_hash,
    )

    assert summary["calibration_verdict"] == "EXTEND"
    assert {
        "human_deliverable_rate_below_threshold",
        "required_problem_group_coverage_incomplete",
        "local_repair_evidence_missing",
        "cost_evidence_incomplete",
        "disabled_global_regeneration_observed",
    } <= set(summary["blockers"])


def test_controlled_summary_uses_no_go_for_observed_protected_drift() -> None:
    profile, profile_hash = _admission_profile()
    summary = _ready_v1_summary()
    summary["human_evaluation"]["by_action"]["LOCAL_BBOX_REPAIR"][
        "protected_region_drift_rate"
    ]["numerator"] = 1

    result = stage_c_recovery_scoring.apply_controlled_admission_profile(
        summary,
        admission_profile=profile,
        admission_profile_sha256=profile_hash,
    )

    assert result["calibration_verdict"] == "NO_GO"
    assert "local_repair_protected_region_drift_exceeded" in result["blockers"]


def test_controlled_profile_cannot_waive_public_production_thresholds() -> None:
    profile, profile_hash = _admission_profile()
    profile["public_production_thresholds"]["final_technical_success_rate_min"] = 0.9

    with pytest.raises(
        stage_c_recovery_scoring.StageCRecoveryScoringError,
        match="不得被受控 profile 降级",
    ):
        stage_c_recovery_scoring.apply_controlled_admission_profile(
            _ready_v1_summary(),
            admission_profile=profile,
            admission_profile_sha256=profile_hash,
        )


def test_unknown_labels_are_not_counted_as_pass() -> None:
    annotations, reveal, bindings = _documents()
    annotations["records"][0]["adjudication"]["final"]["panels"][0]["deliverable"] = None
    _sync_agree(annotations["records"][0])
    summary = _score(annotations=annotations, reveal=reveal, bindings=bindings)

    primary = summary["human_evaluation"]["by_action"]["PRIMARY"]["deliverable_rate"]
    assert primary["numerator"] == 0
    assert primary["denominator"] == 1
    assert primary["unknown_count"] == 1
    assert "human_unknown_labels_present" in summary["blockers"]


def test_zero_deliverable_regeneration_is_an_explicit_blocker() -> None:
    annotations, reveal, bindings = _documents()
    alternative = annotations["records"][1]["adjudication"]["final"]["panels"][1]
    alternative["deliverable"] = False
    alternative["target_issue_improved"] = False
    annotations["records"][1]["adjudication"]["final"]["final_selection"] = "panel-d4e5f6"
    _sync_agree(annotations["records"][1])

    summary = _score(annotations=annotations, reveal=reveal, bindings=bindings)

    assert "global_regeneration_positive_benefit_not_observed" in summary["blockers"]


def test_reveal_panel_or_binding_identity_drift_fails_closed() -> None:
    annotations, reveal, bindings = _documents()
    reveal["records"][0]["panels"][0]["panel_id"] = "panel-ffffff"
    with pytest.raises(
        stage_c_recovery_scoring.StageCRecoveryScoringError,
        match="panel 集合或顺序",
    ):
        _score(annotations=annotations, reveal=reveal, bindings=bindings)

    annotations, reveal, bindings = _documents()
    bindings["bindings"][1]["candidates"][1]["status"] = "candidate"
    with pytest.raises(
        stage_c_recovery_scoring.StageCRecoveryScoringError,
        match="candidate 身份漂移",
    ):
        _score(annotations=annotations, reveal=reveal, bindings=bindings)


def test_agree_annotation_must_match_both_raters_and_final() -> None:
    annotations, reveal, bindings = _documents()
    annotations["records"][0]["raters"][1]["label"]["final_selection"] = "none"

    with pytest.raises(
        stage_c_recovery_scoring.StageCRecoveryScoringError,
        match="agree 标签与 final 不一致",
    ):
        _score(annotations=annotations, reveal=reveal, bindings=bindings)


def test_invalid_response_retry_is_allowed_but_third_paid_call_is_duplicate() -> None:
    attempts = _attempts()
    retry = deepcopy(attempts[3])
    retry["status"] = "FAILED"
    retry["error_code"] = "quality_vlm_response_invalid"
    attempts[3] = retry
    second = deepcopy(retry)
    second["attempt_no"] = 2
    second["status"] = "SUCCEEDED"
    second["error_code"] = None
    attempts.append(second)
    summary = _score(attempts=attempts)
    duplicate = summary["operations"]["duplicate_paid_calls"]
    assert duplicate["allowed_quality_invalid_retry_count"] == 1
    assert duplicate["unexpected_count"] == 0

    third = deepcopy(second)
    third["attempt_no"] = 3
    attempts.append(third)
    summary = _score(attempts=attempts)
    duplicate = summary["operations"]["duplicate_paid_calls"]
    assert duplicate["unexpected_count"] == 1
    assert duplicate["paid_after_success_count"] == 1
    assert "duplicate_paid_calls_detected" in summary["blockers"]


def test_missing_cost_is_reported_not_zero_filled() -> None:
    attempts = _attempts()
    attempts[0]["usage_json"] = None
    summary = _score(attempts=attempts)

    cost = summary["operations"]["cost"]
    assert cost["unknown_cost_attempts"] == 1
    assert cost["fully_costed_outputs"] == 1
    assert "cost_evidence_incomplete" in summary["blockers"]


def test_frozen_hash_mismatch_fails_before_scoring(tmp_path) -> None:
    path = tmp_path / "input.json"
    path.write_text("{}\n", encoding="utf-8")
    actual = hashlib.sha256(path.read_bytes()).hexdigest()

    assert _verify_hash(path, actual) == actual
    with pytest.raises(
        stage_c_recovery_scoring.StageCRecoveryScoringError,
        match="SHA-256 漂移",
    ):
        _verify_hash(path, "0" * 64)


class _FakeScalars:
    def __init__(self, values: list[SimpleNamespace]) -> None:
        self._values = values

    def all(self) -> list[SimpleNamespace]:
        return self._values


class _FakeSession:
    def __init__(self, pages: list[list[SimpleNamespace]]) -> None:
        self._pages = iter(pages)

    def scalars(self, _statement: object) -> _FakeScalars:
        return _FakeScalars(next(self._pages))


def test_db_export_maps_attempts_and_checks_selected_provenance() -> None:
    _, reveal, bindings = _documents()
    scenes = [
        SimpleNamespace(id="scene-a", status="SUCCEEDED", selected_asset_id="asset-a"),
        SimpleNamespace(id="scene-b", status="SUCCEEDED", selected_asset_id="asset-b2"),
    ]

    def asset(asset_id: str, scene_id: str, status: str, variant: str) -> SimpleNamespace:
        return SimpleNamespace(
            id=asset_id,
            render_scene_id=scene_id,
            status=status,
            variant=variant,
            content_hash="1" * 64,
            object_path=f"safe/{asset_id}.png",
            render_input_hash="2" * 64,
            renderer_config_hash="3" * 64,
            provenance_manifest_json={
                "generation_attempt_id": f"attempt-{asset_id}",
                "quality_reports": ["report"],
            },
        )

    assets = [
        asset("asset-a", "scene-a", "selected", "ai_primary"),
        asset("asset-b1", "scene-b", "candidate", "ai_primary"),
        asset("asset-b2", "scene-b", "selected", "ai_regenerated"),
    ]

    def attempt(
        attempt_id: str,
        scene_id: str,
        attempt_type: str,
        attempt_no: int,
        asset_id: str,
    ) -> SimpleNamespace:
        return SimpleNamespace(
            id=attempt_id,
            render_scene_id=scene_id,
            attempt_type=attempt_type,
            attempt_no=attempt_no,
            status="SUCCEEDED",
            duration_ms=100,
            usage_json={"image_count": 1},
            unit_price_snapshot_json={"currency": "CNY", "per_image": "0.1"},
            input_hash=f"input-{asset_id}",
            provider_request_id="receipt",
            error_code=None,
            asset_id=asset_id,
        )

    attempts = [
        attempt("attempt-asset-a", "scene-a", "generation", 1, "asset-a"),
        attempt("q3-a", "scene-a", "quality_vlm", 1, "asset-a"),
        attempt("attempt-asset-b1", "scene-b", "generation", 1, "asset-b1"),
        attempt("q3-b1", "scene-b", "quality_vlm", 1, "asset-b1"),
        attempt("attempt-asset-b2", "scene-b", "generation", 2, "asset-b2"),
        attempt("q3-b2", "scene-b", "quality_vlm", 2, "asset-b2"),
    ]
    reports = [
        SimpleNamespace(
            render_scene_id=asset_row.render_scene_id,
            render_asset_id=asset_row.id,
            source_attempt_id=f"q3-{asset_row.id.removeprefix('asset-')}",
            report_type=report_type,
        )
        for asset_row in assets
        for report_type in ("deterministic", "semantic")
    ]
    decisions = [
        SimpleNamespace(id="decision-a", render_scene_id="scene-a"),
        SimpleNamespace(id="decision-b", render_scene_id="scene-b"),
    ]
    fake = _FakeSession([scenes, assets, attempts, reports, decisions])

    attempt_rows, provenance = export_db_evidence(
        fake,  # type: ignore[arg-type]
        bindings=bindings,
        reveal_map=reveal,
    )

    assert len(attempt_rows) == 6
    assert {row["action"] for row in attempt_rows} == {
        "PRIMARY",
        "GLOBAL_REGENERATE",
    }
    assert all(value["complete"] for value in provenance.values())
