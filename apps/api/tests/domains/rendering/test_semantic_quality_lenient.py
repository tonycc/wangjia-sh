"""Q3 宽松接收 + 严格归一测试（response_invalid 稳定化）。

模拟真实失败形态：缺字段、多未知字段、decision 缺失/非法、布尔/数值类型漂移、
issues 非数组。钉住：格式漂移但语义可读 → 救回为合法报告（保守默认）；
不可读 → None（调用方判 response_invalid）；归一后仍过生产严格校验。
"""

from __future__ import annotations

import pytest

from app.domains.rendering.semantic_quality import (
    SEMANTIC_QUALITY_REPORT_SCHEMA_VERSION,
    SemanticQualityReportValidationError,
    parse_semantic_quality_report,
    parse_semantic_quality_report_lenient,
)

_SCHEMA = SEMANTIC_QUALITY_REPORT_SCHEMA_VERSION


def _full_payload(**overrides) -> dict:
    base = {
        "schema_version": _SCHEMA,
        "room_type_match": True,
        "visible_opening_recall": 0.9,
        "unexpected_opening_count": 1,
        "opening_position_match": True,
        "core_furniture_recall": 0.8,
        "furniture_position_match": False,
        "camera_composition_match": True,
        "wireframe_or_placeholder_detected": False,
        "severe_structure_drift": False,
        "aesthetic_score": 0.7,
        "confidence": 0.6,
        "issues": [],
        "decision": "PASS",
        "unknown_reason": None,
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# 严格解析（基线：精确字段集才过）
# ---------------------------------------------------------------------------


def test_strict_rejects_extra_field() -> None:
    with pytest.raises(SemanticQualityReportValidationError):
        parse_semantic_quality_report(_full_payload(extra_field=1))


def test_strict_rejects_missing_field() -> None:
    payload = _full_payload()
    del payload["confidence"]
    with pytest.raises(SemanticQualityReportValidationError):
        parse_semantic_quality_report(payload)


# ---------------------------------------------------------------------------
# 宽松归一：救回格式漂移
# ---------------------------------------------------------------------------


def test_lenient_ignores_unknown_fields() -> None:
    report, diag = parse_semantic_quality_report_lenient(
        _full_payload(finish_reason="stop", extra_blob={"x": 1})
    )
    assert report is not None
    assert report.decision == "PASS"
    assert set(diag["ignored_fields"]) == {"finish_reason", "extra_blob"}


def test_lenient_fills_missing_scalar_with_conservative_default() -> None:
    payload = _full_payload()
    del payload["confidence"]
    del payload["wireframe_or_placeholder_detected"]
    report, diag = parse_semantic_quality_report_lenient(payload)
    assert report is not None
    assert report.confidence == 0.0
    assert report.wireframe_or_placeholder_detected is False
    assert "confidence" in diag["filled_fields"]
    assert "wireframe_or_placeholder_detected" in diag["filled_fields"]


def test_lenient_coerces_bool_type_drift_to_false() -> None:
    report, _ = parse_semantic_quality_report_lenient(
        _full_payload(room_type_match="true", severe_structure_drift=1)
    )
    assert report is not None
    assert report.room_type_match is False
    assert report.severe_structure_drift is False


def test_lenient_normalizes_missing_decision_to_unknown() -> None:
    payload = _full_payload()
    del payload["decision"]
    del payload["unknown_reason"]
    report, diag = parse_semantic_quality_report_lenient(payload)
    assert report is not None
    assert report.decision == "UNKNOWN"
    assert report.unknown_reason == "response_invalid"
    assert diag["decision_normalized"] is True


def test_lenient_repairs_issues_non_array() -> None:
    report, _ = parse_semantic_quality_report_lenient(_full_payload(issues=None))
    assert report is not None
    assert report.issues == ()


def test_lenient_result_still_passes_strict_validation() -> None:
    payload = _full_payload()
    del payload["confidence"]
    report, _ = parse_semantic_quality_report_lenient(payload)
    assert report is not None
    # 归一后的报告文档必须能再过一次生产严格解析。
    from app.domains.rendering.semantic_quality import (
        canonical_semantic_quality_report_document,
    )

    reparsed = parse_semantic_quality_report(
        canonical_semantic_quality_report_document(report)
    )
    assert reparsed.decision == report.decision


# ---------------------------------------------------------------------------
# 宽松归一：不可读仍 invalid
# ---------------------------------------------------------------------------


def test_lenient_schema_version_mismatch_unrecoverable() -> None:
    report, diag = parse_semantic_quality_report_lenient(
        _full_payload(schema_version="other-version")
    )
    assert report is None
    assert "schema_version" in diag["error"]


def test_lenient_non_object_unrecoverable() -> None:
    report, _ = parse_semantic_quality_report_lenient([1, 2, 3])  # type: ignore[arg-type]
    assert report is None
