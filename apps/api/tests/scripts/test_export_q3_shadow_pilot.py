from __future__ import annotations

from types import SimpleNamespace

import pytest

from scripts.export_q3_shadow_pilot import Q3PilotExportError, semantic_report_payload


def _row(*, decision: str = "PASS", unknown_reason: str | None = None) -> object:
    metrics = {
        "room_type_match": {"value": 1.0},
        "visible_opening_recall": {"value": 1.0},
        "unexpected_opening_count": {"value": 0.0},
        "opening_position_match": {"value": 1.0},
        "core_furniture_recall": {"value": 1.0},
        "furniture_position_match": {"value": 1.0},
        "camera_composition_match": {"value": 1.0},
        "wireframe_or_placeholder_detected": {"value": 0.0},
        "severe_structure_drift": {"value": 0.0},
        "aesthetic_score": {"value": 0.8},
        "confidence": {"value": 0.9},
    }
    if unknown_reason is not None:
        metrics["unknown_reason"] = {"value": unknown_reason}
    return SimpleNamespace(
        schema_version="semantic-quality-report-v1",
        decision=decision,
        metrics_json=metrics,
        issues_json=[],
    )


def test_semantic_report_payload_reconstructs_strict_q3_document() -> None:
    payload = semantic_report_payload(_row())
    assert payload["room_type_match"] is True
    assert payload["unexpected_opening_count"] == 0
    assert payload["unknown_reason"] is None


def test_semantic_report_payload_requires_persisted_unknown_reason() -> None:
    with pytest.raises(Q3PilotExportError, match="unknown_reason"):
        semantic_report_payload(_row(decision="UNKNOWN"))
