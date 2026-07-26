"""Q3 生产准入评估器测试（阶段 B2.7 / 上位设计 §17.3）。

钉住判定纪律：区间界对门槛、样本不足→indeterminate、不可判定→EXTEND、
任一结构 fail→NO_GO、不用美观度抵消、运营预算未确认→不得 GO。
"""

from __future__ import annotations

import pytest

from scripts.q3_admission import (
    Q3AdmissionError,
    evaluate_q3_admission,
    render_admission_record,
)


def _est(numerator: int, denominator: int, bound: float) -> dict:
    return {
        "numerator": numerator, "denominator": denominator,
        "estimate": numerator / denominator, "ci_bound": bound,
    }


def _insufficient() -> dict:
    return {"estimate": "INSUFFICIENT_SAMPLE", "ci_bound": "INSUFFICIENT_SAMPLE"}


def _field(precision=None, recall=None) -> dict:
    return {
        "precision": precision or _insufficient(),
        "recall": recall or _insufficient(),
    }


def _summary(**field_overrides) -> dict:
    fields = {
        "room_type_match": _field(recall=_est(98, 100, 0.985)),
        "opening_position_match": _field(recall=_est(96, 100, 0.96)),
        "furniture_position_match": _field(recall=_est(97, 100, 0.965)),
        "severe_structure_drift": _field(precision=_est(1, 100, 0.005)),
    }
    fields.update(field_overrides)
    return {
        "eval_set": "q3-holdout-v1", "sample_count": 300, "fields": fields,
        "config": {"frozen": True},
        "latency_ms": {"p95": 8000}, "unit_cost": {"mean": 0.01},
    }


_GATES = {
    "thresholds": {
        "room_type_accuracy_min": 0.98,
        "visible_opening_pass_min": 0.95,
        "core_furniture_pass_min": 0.95,
        "severe_structure_error_max": 0.01,
    },
    "operational_budget": {"confirmed": True, "p95_latency_ms": 10000, "max_unit_cost": 0.02},
}


def test_go_when_all_gates_pass() -> None:
    doc = evaluate_q3_admission(_summary(), _GATES)
    assert doc["decision"] == "GO"
    assert all(g["status"] == "pass" for g in doc["gates"])


def test_no_go_when_structural_gate_fails() -> None:
    summary = _summary(room_type_match=_field(recall=_est(90, 100, 0.91)))
    doc = evaluate_q3_admission(summary, _GATES)
    assert doc["decision"] == "NO_GO"
    failed = [g for g in doc["gates"] if g["status"] == "fail"]
    assert any(g["gate"] == "room_type_accuracy_min" for g in failed)


def test_extend_when_sample_insufficient() -> None:
    summary = _summary(
        room_type_match=_field(
            recall={"estimate": "INSUFFICIENT_SAMPLE", "ci_bound": "INSUFFICIENT_SAMPLE",
                    "numerator": 10, "denominator": 10}
        )
    )
    doc = evaluate_q3_admission(summary, _GATES)
    assert doc["decision"] == "EXTEND"
    indeterminate = [g for g in doc["gates"] if g["status"] == "indeterminate"]
    assert any(g["note"] == "INSUFFICIENT_SAMPLE" for g in indeterminate)


def test_extend_when_operational_budget_unconfirmed() -> None:
    gates = {**_GATES, "operational_budget": {"confirmed": False}}
    doc = evaluate_q3_admission(_summary(), gates)
    assert doc["decision"] == "EXTEND"
    budget = [g for g in doc["gates"] if g["gate"] == "operational_budget"][0]
    assert budget["status"] == "indeterminate"


def test_missing_field_is_indeterminate_not_pass() -> None:
    summary = _summary()
    del summary["fields"]["severe_structure_drift"]
    doc = evaluate_q3_admission(summary, _GATES)
    assert doc["decision"] == "EXTEND"


def test_missing_thresholds_raises() -> None:
    with pytest.raises(Q3AdmissionError):
        evaluate_q3_admission(_summary(), {})


def test_record_mentions_decision_and_no_aesthetic_offset() -> None:
    doc = evaluate_q3_admission(_summary(), _GATES)
    record = render_admission_record(doc, _GATES)
    assert "GO" in record
    assert "美观度" in record
    assert "hard gate" in record
