"""Q3 wireframe_or_placeholder 降级测试（评审后降级，2026-07-27）。

钉住：默认降级时，wireframe 字段置 False、对应 issue 被过滤且重新推导
decision；原始观测由 worker runtime metadata 留存；开启时字段与 issue 参与 FAIL。
"""

from __future__ import annotations

import app.workers.quality_tasks as quality_tasks
from app.domains.rendering.semantic_quality import (
    SemanticQualityIssueV1,
    SemanticQualityReportV1,
)


def _report(*, wireframe: bool, issues: tuple = ()) -> SemanticQualityReportV1:
    return SemanticQualityReportV1(
        room_type_match=True,
        visible_opening_recall=0.9,
        unexpected_opening_count=0,
        opening_position_match=True,
        core_furniture_recall=0.9,
        furniture_position_match=True,
        camera_composition_match=True,
        wireframe_or_placeholder_detected=wireframe,
        severe_structure_drift=False,
        aesthetic_score=0.8,
        confidence=0.9,
        issues=issues,
        decision="FAIL" if wireframe else "PASS",
        unknown_reason=None,
    )


def test_downgrade_suppresses_wireframe_field_and_issue(monkeypatch) -> None:
    monkeypatch.setattr(quality_tasks, "Q3_WIREFRAME_DRIVES_FAIL", False)
    report = _report(
        wireframe=True,
        issues=(
            SemanticQualityIssueV1(
                code="quality_structure_wireframe_or_placeholder",
                severity="error", confidence=0.99,
            ),
            SemanticQualityIssueV1(
                code="quality_structure_severe_drift", severity="error", confidence=0.97,
            ),
        ),
    )
    result = quality_tasks._downgrade_q3_wireframe(report)
    assert result.wireframe_or_placeholder_detected is False
    assert all(
        issue.code != "quality_structure_wireframe_or_placeholder"
        for issue in result.issues
    )
    # 其他 issue 与 decision 保留（VLM 基于真实结构问题判的 FAIL 不动）。
    assert any(issue.code == "quality_structure_severe_drift" for issue in result.issues)
    assert result.decision == "FAIL"


def test_downgrade_recomputes_sole_wireframe_fail_to_pass(monkeypatch) -> None:
    monkeypatch.setattr(quality_tasks, "Q3_WIREFRAME_DRIVES_FAIL", False)
    report = _report(
        wireframe=True,
        issues=(
            SemanticQualityIssueV1(
                code="quality_structure_wireframe_or_placeholder",
                severity="error",
                confidence=0.99,
            ),
        ),
    )

    result = quality_tasks._downgrade_q3_wireframe(report)

    assert result.decision == "PASS"
    assert result.wireframe_or_placeholder_detected is False
    assert result.issues == ()


def test_downgrade_noop_when_no_wireframe(monkeypatch) -> None:
    monkeypatch.setattr(quality_tasks, "Q3_WIREFRAME_DRIVES_FAIL", False)
    report = _report(wireframe=False)
    result = quality_tasks._downgrade_q3_wireframe(report)
    assert result is report


def test_enabled_passthrough_when_calibrated(monkeypatch) -> None:
    monkeypatch.setattr(quality_tasks, "Q3_WIREFRAME_DRIVES_FAIL", True)
    report = _report(
        wireframe=True,
        issues=(
            SemanticQualityIssueV1(
                code="quality_structure_wireframe_or_placeholder",
                severity="error", confidence=0.99,
            ),
        ),
    )
    result = quality_tasks._downgrade_q3_wireframe(report)
    assert result is report
    assert result.wireframe_or_placeholder_detected is True
