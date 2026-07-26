from __future__ import annotations

import pytest

from scripts.q3_eval import Q3EvaluationError
from scripts.score_q3_shadow_pilot import summarize_shadow_pilot


def _report(*, decision: str = "PASS", confidence: float = 0.9) -> dict:
    return {
        "schema_version": "semantic-quality-report-v1",
        "room_type_match": True,
        "visible_opening_recall": 1.0,
        "unexpected_opening_count": 0,
        "opening_position_match": True,
        "core_furniture_recall": 1.0,
        "furniture_position_match": True,
        "camera_composition_match": True,
        "wireframe_or_placeholder_detected": False,
        "severe_structure_drift": False,
        "aesthetic_score": 0.8,
        "confidence": confidence,
        "issues": [],
        "decision": decision,
        "unknown_reason": "low_confidence" if decision == "UNKNOWN" else None,
    }


def _manifest() -> dict:
    return {
        "schema_version": "eval-manifest-v1",
        "eval_set": "q3-pilot-test",
        "cases": [
            {
                "case_id": "gen-fam00-living-corner-p",
                "split": "calibration",
                "outputs_per_case": 3,
            }
        ],
    }


def _prediction(index: int, *, decision: str = "PASS", confidence: float = 0.9) -> dict:
    return {
        "case_id": "gen-fam00-living-corner-p",
        "output_ref": {"attempt_alias": "pilot", "output_index": index},
        "report": _report(decision=decision, confidence=confidence),
    }


def _attempt(index: int, *, valid: bool = True) -> dict:
    return {
        "case_id": "gen-fam00-living-corner-p",
        "output_ref": {"attempt_alias": "pilot", "output_index": index},
        "attempt_type": "quality_vlm",
        "status": "SUCCEEDED",
        "json_valid": valid,
        "duration_ms": 100 + index,
        "usage_json": {"image_count": 1},
        "unit_price_snapshot_json": {"per_image": 0.02},
    }


def test_shadow_pilot_summarizes_reports_and_attempt_metrics() -> None:
    summary = summarize_shadow_pilot(
        _manifest(),
        [_prediction(0), _prediction(1, decision="UNKNOWN", confidence=0.3), _prediction(2)],
        [_attempt(0), _attempt(1), _attempt(2, valid=False)],
    )
    assert summary["output_count"] == 3
    assert summary["decision_counts"] == {"FAIL": 0, "PASS": 2, "UNKNOWN": 1}
    assert summary["unknown_reason_counts"] == {"low_confidence": 1}
    assert summary["engineering"]["json_validity"]["numerator"] == 2
    assert summary["conclusion"] == "EXTEND"


def test_shadow_pilot_rejects_missing_or_duplicate_output_records() -> None:
    predictions = [_prediction(0), _prediction(1), _prediction(2)]
    with pytest.raises(Q3EvaluationError, match="不一致"):
        summarize_shadow_pilot(_manifest(), predictions, [_attempt(0), _attempt(1)])
    with pytest.raises(Q3EvaluationError, match="重复"):
        summarize_shadow_pilot(_manifest(), predictions, [_attempt(0), _attempt(1), _attempt(1)])
