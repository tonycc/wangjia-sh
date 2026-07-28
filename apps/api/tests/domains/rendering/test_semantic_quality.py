"""SemanticQualityReportV1 contract tests (Stage B2 / Task B2.1)."""

import copy
import json
from pathlib import Path

import pytest

from app.domains.rendering.semantic_quality import (
    SEMANTIC_ISSUE_CODES,
    SemanticQualityIssueV1,
    SemanticQualityReportValidationError,
    canonical_semantic_quality_report_document,
    compute_semantic_quality_report_hash,
    normalize_semantic_quality_report,
    parse_semantic_quality_report,
)
from tests.eval.eval_schema_helpers import load_schema, validate

FIXTURES_DIR = Path(__file__).parent / "fixtures"
GOLDEN_PATH = FIXTURES_DIR / "semantic_quality_report_v1_golden.json"


def _payload() -> dict:
    return json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))


def test_golden_report_parses_and_matches_schema() -> None:
    payload = _payload()
    report = parse_semantic_quality_report(payload)

    assert canonical_semantic_quality_report_document(report) == payload
    validate(payload, load_schema("semantic-quality-report-v1"))


def test_same_attempt_response_reparse_has_same_hash() -> None:
    payload = _payload()
    first = parse_semantic_quality_report(payload)
    second = parse_semantic_quality_report(json.loads(json.dumps(payload)))

    assert compute_semantic_quality_report_hash(
        first, "quality-attempt-01"
    ) == compute_semantic_quality_report_hash(second, "quality-attempt-01")


def test_reports_from_independent_attempts_are_only_independently_parseable() -> None:
    # Q3 is an external, nondeterministic judgement. No cross-attempt equality or
    # inequality assertion belongs here; provenance joins each report to its attempt.
    assert parse_semantic_quality_report(_payload()).decision == "PASS"
    assert parse_semantic_quality_report(_payload()).confidence == 0.93


@pytest.mark.parametrize(
    "mutate",
    [
        lambda item: item.pop("confidence"),
        lambda item: item.__setitem__("unexpected", True),
        lambda item: item.__setitem__("visible_opening_recall", True),
        lambda item: item.__setitem__("decision", "REVIEW"),
        lambda item: item.__setitem__("unknown_reason", "low_confidence"),
    ],
)
def test_report_parser_rejects_invalid_content(mutate: object) -> None:
    payload = _payload()
    mutate(payload)  # type: ignore[operator]
    with pytest.raises(SemanticQualityReportValidationError):
        parse_semantic_quality_report(payload)


def test_unknown_report_requires_frozen_reason() -> None:
    payload = _payload()
    payload.update({"decision": "UNKNOWN", "unknown_reason": "low_confidence"})

    assert parse_semantic_quality_report(payload).decision == "UNKNOWN"

    payload["unknown_reason"] = "model_feels_unsure"
    with pytest.raises(SemanticQualityReportValidationError, match="unknown_reason"):
        parse_semantic_quality_report(payload)


def test_issue_location_and_stable_codes_are_frozen() -> None:
    payload = _payload()
    payload.update(
        {
            "decision": "FAIL",
            "issues": [
                {
                    "code": "quality_structure_furniture_missing",
                    "severity": "error",
                    "confidence": 0.91,
                    "expected_id": "bed-01",
                    "observed_bbox": [0.22, 0.44, 0.78, 0.96],
                    "evidence_refs": ["effect-image", "instance-map"],
                }
            ],
        }
    )
    report = parse_semantic_quality_report(payload)
    issue = report.issues[0]

    assert issue.code in SEMANTIC_ISSUE_CODES
    assert issue.expected_id == "bed-01"
    assert issue.observed_bbox == (0.22, 0.44, 0.78, 0.96)


def test_issue_with_unknown_code_or_invalid_bbox_is_rejected() -> None:
    payload = _payload()
    payload["issues"] = [
        {"code": "quality_structure_unfrozen", "severity": "error", "confidence": 0.8}
    ]
    with pytest.raises(SemanticQualityReportValidationError, match="issue.code"):
        parse_semantic_quality_report(payload)

    payload = _payload()
    payload["issues"] = [
        {
            "code": "quality_structure_opening_missing",
            "severity": "error",
            "confidence": 0.8,
            "observed_bbox": [0.8, 0.1, 0.2, 0.4],
        }
    ]
    with pytest.raises(SemanticQualityReportValidationError, match="x1 < x2"):
        parse_semantic_quality_report(payload)


def test_schema_rejects_version_incompatibility() -> None:
    payload = copy.deepcopy(_payload())
    payload["schema_version"] = "semantic-quality-report-v2"
    with pytest.raises(AssertionError, match="const"):
        validate(payload, load_schema("semantic-quality-report-v1"))


def test_server_policy_derives_fail_from_metrics_and_ignores_provider_pass() -> None:
    report = parse_semantic_quality_report(
        {
            **_payload(),
            "room_type_match": False,
            "decision": "PASS",
        }
    )

    normalized, diagnostics = normalize_semantic_quality_report(
        report, wireframe_drives_fail=False
    )

    assert normalized.decision == "FAIL"
    assert normalized.issues[0].code == "quality_structure_room_type_mismatch"
    assert normalized.issues[0].severity == "error"
    assert diagnostics["provider_decision"] == "PASS"
    assert diagnostics["decision_changed"] is True


def test_server_policy_turns_fail_without_blocking_evidence_into_pass() -> None:
    report = parse_semantic_quality_report({**_payload(), "decision": "FAIL"})

    normalized, diagnostics = normalize_semantic_quality_report(
        report, wireframe_drives_fail=False
    )

    assert normalized.decision == "PASS"
    assert normalized.issues == ()
    assert diagnostics["decision_changed"] is True


def test_server_policy_keeps_warning_non_blocking_without_failed_metric() -> None:
    report = parse_semantic_quality_report(
        {
            **_payload(),
            "issues": [
                {
                    "code": "quality_structure_severe_drift",
                    "severity": "warning",
                    "confidence": 0.8,
                }
            ],
        }
    )

    normalized, _diagnostics = normalize_semantic_quality_report(
        report, wireframe_drives_fail=False
    )

    assert normalized.decision == "PASS"
    assert normalized.issues == (
        SemanticQualityIssueV1(
            code="quality_structure_severe_drift",
            severity="warning",
            confidence=0.8,
        ),
    )


def test_wireframe_downgrade_preserves_raw_calibration_observation() -> None:
    report = parse_semantic_quality_report(
        {
            **_payload(),
            "wireframe_or_placeholder_detected": True,
            "decision": "FAIL",
            "issues": [
                {
                    "code": "quality_structure_wireframe_or_placeholder",
                    "severity": "error",
                    "confidence": 0.97,
                }
            ],
        }
    )

    normalized, diagnostics = normalize_semantic_quality_report(
        report, wireframe_drives_fail=False
    )

    assert normalized.decision == "PASS"
    assert normalized.wireframe_or_placeholder_detected is False
    assert normalized.issues == ()
    assert diagnostics["raw_observation"] == {
        "wireframe_or_placeholder_detected": True,
        "wireframe_issue_present": True,
        "wireframe_issue_confidences": [0.97],
    }
