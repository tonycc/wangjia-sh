from __future__ import annotations

import pytest

from scripts.q3_eval import (
    Q3EvaluationError,
    summarize_q3_attempts,
    summarize_q3_evaluation,
    validate_q3_split_integrity,
)
from scripts.score_q3_semantic import _attempts_for_split, merge_q3_inputs


def _config(*, mode: str = "calibration", frozen: bool = False, **overrides: object) -> dict:
    config = {
        "schema_version": "q3-evaluation-config-v1",
        "mode": mode,
        "frozen": frozen,
        "prompt_template_version": "q3-semantic-prompt-v3",
        "model_config_hash": "a" * 64,
        "semantic_schema_version": "semantic-quality-report-v1",
        "policy_version": "q3-semantic-shadow-v5",
        "threshold_version": "q3-threshold-v1",
        "thresholds": {
            "visible_opening_recall_min": 0.9,
            "unexpected_opening_count_max": 0,
            "core_furniture_recall_min": 0.9,
            "aesthetic_score_min": 0.6,
        },
        "low_confidence_max": 0.5,
    }
    config.update(overrides)
    return config


def _label(*, decision: str = "PASS", room_type_match: bool = True) -> dict:
    return {
        "room_type_match": room_type_match,
        "visible_opening_recall": 1.0,
        "unexpected_opening_count": 0,
        "opening_position_match": True,
        "core_furniture_recall": 1.0,
        "furniture_position_match": True,
        "camera_composition_match": True,
        "wireframe_or_placeholder_detected": False,
        "severe_structure_drift": False,
        "aesthetic_score": 0.8,
        "decision": decision,
    }


def _record(case_id: str, split: str, *, expected: dict, predicted: dict) -> dict:
    return {
        "case_id": case_id,
        "output_ref": {"attempt_alias": "q3-run", "output_index": 0},
        "split": split,
        "strata": {"space_type": "living", "camera": "corner"},
        "expected": expected,
        "predicted": predicted,
    }


def _prediction(
    *, decision: str = "PASS", room_type_match: bool = True, confidence: float = 0.9
) -> dict:
    value = _label(decision=decision, room_type_match=room_type_match)
    value.update({"schema_version": "semantic-quality-report-v1", "confidence": confidence})
    return value


def test_q3_evaluation_rejects_retired_prompt_version() -> None:
    rows = [_record("a", "calibration", expected=_label(), predicted=_prediction())]
    with pytest.raises(Q3EvaluationError, match="prompt_template_version"):
        summarize_q3_evaluation(
            rows,
            frozen_config=_config(prompt_template_version="q3-semantic-prompt-v1"),
            min_sample=1,
        )


def test_q3_summary_reports_field_metrics_errors_confidence_and_strata() -> None:
    rows = [
        _record("a", "calibration", expected=_label(), predicted=_prediction()),
        _record(
            "b",
            "calibration",
            expected=_label(decision="FAIL", room_type_match=False),
            predicted=_prediction(decision="PASS", room_type_match=True, confidence=0.4),
        ),
    ]
    summary = summarize_q3_evaluation(rows, frozen_config=_config(), min_sample=1)
    room_type = summary["fields"]["room_type_match"]
    assert room_type["precision"]["numerator"] == 1
    assert room_type["recall"]["denominator"] == 1
    assert summary["decision_errors"]["fnr"]["numerator"] == 1
    assert summary["confidence_bins"]["0.0-0.5"]["count"] == 1
    assert summary["low_confidence_share"]["numerator"] == 1
    assert summary["strata"]["space_type"]["living"]["sample_count"] == 2


def test_q3_holdout_rejects_unfrozen_or_missing_fingerprint() -> None:
    rows = [_record("a", "holdout", expected=_label(), predicted=_prediction())]
    with pytest.raises(Q3EvaluationError, match="冻结"):
        summarize_q3_evaluation(
            rows, frozen_config=_config(mode="holdout", frozen=False), min_sample=1
        )
    with pytest.raises(Q3EvaluationError, match="fingerprint"):
        summarize_q3_evaluation(
            rows,
            frozen_config={"schema_version": "q3-evaluation-config-v1", "frozen": True},
            min_sample=1,
        )


def test_q3_rejects_calibration_holdout_family_leakage() -> None:
    rows = [
        _record("family-a-c1", "calibration", expected=_label(), predicted=_prediction()),
        _record("family-a-c2", "holdout", expected=_label(), predicted=_prediction()),
    ]
    with pytest.raises(Q3EvaluationError, match="泄漏"):
        summarize_q3_evaluation(
            rows,
            frozen_config=_config(mode="holdout", frozen=True),
            min_sample=1,
        )


def test_q3_rejects_config_mode_mismatch_and_missing_threshold() -> None:
    rows = [_record("a", "calibration", expected=_label(), predicted=_prediction())]
    with pytest.raises(Q3EvaluationError, match="mode"):
        summarize_q3_evaluation(
            rows, frozen_config=_config(mode="holdout", frozen=True), min_sample=1
        )
    config = _config()
    config["thresholds"] = {"visible_opening_recall_min": 0.9}
    with pytest.raises(Q3EvaluationError, match="threshold"):
        summarize_q3_evaluation(rows, frozen_config=config, min_sample=1)


def test_q3_validates_full_annotation_splits_before_single_split_scoring() -> None:
    with pytest.raises(Q3EvaluationError, match="泄漏"):
        validate_q3_split_integrity(
            [
                {"case_id": "family-z-c1", "split": "calibration"},
                {"case_id": "family-z-c2", "split": "holdout"},
            ]
        )


def test_q3_merge_pairs_adjudicated_label_with_strict_provider_report() -> None:
    annotation = {
        "case_id": "family-b-case",
        "output_ref": {"attempt_alias": "q3-run", "output_index": 0},
        "split": "calibration",
        "strata": {"space_type": "living"},
        "adjudication": {"final": _label()},
    }
    report = _prediction()
    report.update({"issues": [], "unknown_reason": None})
    rows = merge_q3_inputs(
        [annotation],
        [{"case_id": "family-b-case", "output_ref": annotation["output_ref"], "report": report}],
        split="calibration",
    )
    assert rows[0]["expected"]["decision"] == "PASS"
    assert rows[0]["predicted"]["schema_version"] == "semantic-quality-report-v1"


def test_q3_attempt_summary_reports_json_validity_and_engineering_metrics() -> None:
    attempts = [
        {
            "case_id": "family-c-case-1",
            "output_ref": {"attempt_alias": "q3-run", "output_index": 0},
            "attempt_type": "quality_vlm",
            "status": "SUCCEEDED",
            "json_valid": True,
            "duration_ms": 120,
            "usage_json": {"image_count": 1},
            "unit_price_snapshot_json": {"per_image": 0.02},
        },
        {
            "case_id": "family-d-case-1",
            "output_ref": {"attempt_alias": "q3-run", "output_index": 0},
            "attempt_type": "quality_vlm",
            "status": "FAILED",
            "json_valid": False,
            "duration_ms": 80,
        },
    ]
    summary = summarize_q3_attempts(attempts, min_sample=1)
    assert summary["json_validity"]["numerator"] == 1
    assert summary["json_validity"]["denominator"] == 2
    assert summary["technical_success_rate"]["estimate"] == pytest.approx(0.5)
    assert summary["p95_duration_ms"] == 120
    assert summary["mean_cost"] == pytest.approx(0.02)


def test_q3_attempt_summary_calculates_token_priced_quality_vlm_cost() -> None:
    attempt = {
        "case_id": "family-token-case-1",
        "output_ref": {"attempt_alias": "q3-run", "output_index": 0},
        "attempt_type": "quality_vlm",
        "status": "SUCCEEDED",
        "json_valid": True,
        "duration_ms": 120,
        "usage_json": {"input_tokens": 1_000, "output_tokens": 100},
        "unit_price_snapshot_json": {
            "per_input_token": 0.0000012,
            "per_output_token": 0.0000072,
        },
    }

    summary = summarize_q3_attempts([attempt], min_sample=1)

    assert summary["mean_cost"] == pytest.approx(0.00192)


def test_q3_attempt_summary_rejects_duplicate_or_wrong_attempt_type() -> None:
    attempt = {
        "case_id": "family-e-case-1",
        "output_ref": {"attempt_alias": "q3-run", "output_index": 0},
        "attempt_type": "quality_vlm",
        "status": "SUCCEEDED",
        "json_valid": True,
    }
    with pytest.raises(Q3EvaluationError, match="重复"):
        summarize_q3_attempts([attempt, dict(attempt)], min_sample=1)
    with pytest.raises(Q3EvaluationError, match="attempt_type"):
        summarize_q3_attempts([{**attempt, "attempt_type": "generation"}], min_sample=1)


def test_q3_attempts_must_match_split_annotation_outputs() -> None:
    attempt = {
        "case_id": "family-f-case-1",
        "output_ref": {"attempt_alias": "q3-run", "output_index": 0},
        "split": "calibration",
    }
    assert _attempts_for_split(
        [attempt], split="calibration", expected_keys={("family-f-case-1", "q3-run", 0)}
    ) == [attempt]
    with pytest.raises(Q3EvaluationError, match="不一致"):
        _attempts_for_split([attempt], split="calibration", expected_keys=set())
