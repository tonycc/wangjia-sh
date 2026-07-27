from __future__ import annotations

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from scripts import stage_c_recovery_audit
from scripts.audit_stage_c_recovery_calibration import export_quality_evidence
from tests.eval.eval_schema_helpers import (
    assert_no_forbidden_content,
    load_schema,
    validate,
)

HASHES = {
    "summary_sha256": "0" * 64,
    "annotations_sha256": "1" * 64,
    "reveal_map_sha256": "2" * 64,
    "bindings_sha256": "3" * 64,
    "manifest_sha256": "4" * 64,
}


def _label(panel_id: str, deliverable: bool | None) -> dict:
    return {
        "panel_id": panel_id,
        "deliverable": deliverable,
        "target_issue_improved": False if deliverable is not None else None,
        "protected_region_drift": False if deliverable is not None else None,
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
                "target_issue_group": "single_furniture_missing",
                "panels": [
                    {"panel_id": "panel-a1b2c3"},
                    {"panel_id": "panel-d4e5f6"},
                ],
                "raters": [],
                "adjudication": {
                    "status": "agree",
                    "final": {
                        "panels": [
                            _label("panel-a1b2c3", True),
                            _label("panel-d4e5f6", False),
                        ],
                        "final_selection": "panel-a1b2c3",
                    },
                },
            },
            {
                "case_id": "case-b",
                "output_ref": output_b,
                "split": "calibration",
                "strata": {"space_type": "bedroom"},
                "target_issue_group": "q3_timeout_invalid_or_low_confidence",
                "panels": [{"panel_id": "panel-123abc"}],
                "raters": [],
                "adjudication": {
                    "status": "agree",
                    "final": {
                        "panels": [_label("panel-123abc", True)],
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
                        "render_asset_id": "asset-a-primary",
                        "action": "PRIMARY",
                        "variant": "ai_primary",
                        "status": "candidate",
                    },
                    {
                        "panel_id": "panel-d4e5f6",
                        "render_asset_id": "asset-a-global",
                        "action": "GLOBAL_REGENERATE",
                        "variant": "ai_regenerated",
                        "status": "selected",
                    },
                ],
            },
            {
                "case_id": "case-b",
                "output_ref": output_b,
                "panels": [
                    {
                        "panel_id": "panel-123abc",
                        "render_asset_id": "asset-b-primary",
                        "action": "PRIMARY",
                        "variant": "ai_primary",
                        "status": "candidate",
                    }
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
                        "render_asset_id": "asset-a-primary",
                        "variant": "ai_primary",
                        "status": "candidate",
                    },
                    {
                        "render_asset_id": "asset-a-global",
                        "variant": "ai_regenerated",
                        "status": "selected",
                    },
                ],
            },
            {
                "case_id": "case-b",
                "output_ref": output_b,
                "render_scene_id": "scene-b",
                "scene_status": "FAILED",
                "candidates": [
                    {
                        "render_asset_id": "asset-b-primary",
                        "variant": "ai_primary",
                        "status": "candidate",
                    }
                ],
            },
        ],
    }
    for record in annotations["records"]:
        final = record["adjudication"]["final"]
        record["raters"] = [
            {"rater_alias": "rater-a", "label": deepcopy(final)},
            {"rater_alias": "rater-b", "label": deepcopy(final)},
        ]
    return annotations, reveal, bindings


def _quality_evidence() -> dict:
    return {
        ("case-a", "run-case-a-0", 0): {
            "scene_status": "SUCCEEDED",
            "decision_action": "GLOBAL_REGENERATE",
            "decision_reason": "primary_q3_failed",
            "panels": {
                "panel-a1b2c3": {
                    "deterministic_decision": "FAIL",
                    "semantic_decision": "FAIL",
                    "semantic_issue_codes": ["missing_object"],
                    "semantic_unknown_reason": None,
                },
                "panel-d4e5f6": {
                    "deterministic_decision": "PASS",
                    "semantic_decision": "PASS",
                    "semantic_issue_codes": [],
                    "semantic_unknown_reason": None,
                },
            },
        },
        ("case-b", "run-case-b-0", 0): {
            "scene_status": "FAILED",
            "decision_action": "FAIL",
            "decision_reason": "quality_unknown",
            "panels": {
                "panel-123abc": {
                    "deterministic_decision": "PASS",
                    "semantic_decision": "UNKNOWN",
                    "semantic_issue_codes": [],
                    "semantic_unknown_reason": "provider_timeout",
                }
            },
        },
    }


def test_audit_classifies_failures_and_validates_sanitized_schema() -> None:
    annotations, reveal, bindings = _documents()

    audit = stage_c_recovery_audit.audit_calibration(
        annotations=annotations,
        reveal_map=reveal,
        bindings=bindings,
        quality_evidence=_quality_evidence(),
        frozen_hashes=HASHES,
    )

    assert audit["root_cause_counts"] == {
        "deterministic_human_disagreement": 1,
        "false_failure_primary_available": 1,
        "global_regeneration_no_human_benefit": 1,
        "q3_false_negative_primary": 2,
        "q3_false_positive_selected": 1,
        "system_selection_mismatch": 2,
    }
    validate(audit, load_schema("stage-c-recovery-calibration-audit-v1"))
    assert_no_forbidden_content(audit)
    serialized = json.dumps(audit, sort_keys=True)
    for forbidden in (
        "scene-a",
        "asset-a",
        "https://",
        "object_path",
        "provider_request",
        "report_id",
        "decision_id",
    ):
        assert forbidden not in serialized


def test_audit_marks_human_unknown_without_treating_it_as_pass() -> None:
    annotations, reveal, bindings = _documents()
    panel = annotations["records"][1]["adjudication"]["final"]["panels"][0]
    panel["deliverable"] = None
    panel["target_issue_improved"] = None
    panel["protected_region_drift"] = None
    annotations["records"][1]["adjudication"]["final"]["final_selection"] = "unknown"
    for rater in annotations["records"][1]["raters"]:
        rater["label"] = deepcopy(annotations["records"][1]["adjudication"]["final"])

    audit = stage_c_recovery_audit.audit_calibration(
        annotations=annotations,
        reveal_map=reveal,
        bindings=bindings,
        quality_evidence=_quality_evidence(),
        frozen_hashes=HASHES,
    )

    assert audit["root_cause_counts"]["human_unknown"] == 1
    assert audit["records"][1]["human_final_selection_action"] == "unknown"
    assert "q3_false_negative_primary" not in audit["records"][1]["root_causes"]


def test_audit_rejects_quality_identity_or_panel_drift() -> None:
    annotations, reveal, bindings = _documents()
    evidence = _quality_evidence()
    evidence.pop(("case-b", "run-case-b-0", 0))
    with pytest.raises(
        stage_c_recovery_audit.StageCRecoveryAuditError,
        match="身份集合",
    ):
        stage_c_recovery_audit.audit_calibration(
            annotations=annotations,
            reveal_map=reveal,
            bindings=bindings,
            quality_evidence=evidence,
            frozen_hashes=HASHES,
        )

    evidence = _quality_evidence()
    evidence[("case-a", "run-case-a-0", 0)]["panels"].pop("panel-a1b2c3")
    with pytest.raises(
        stage_c_recovery_audit.StageCRecoveryAuditError,
        match="panel 集合",
    ):
        stage_c_recovery_audit.audit_calibration(
            annotations=annotations,
            reveal_map=reveal,
            bindings=bindings,
            quality_evidence=evidence,
            frozen_hashes=HASHES,
        )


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


def test_db_export_uses_latest_quality_reports_and_one_execute_decision() -> None:
    _, reveal, bindings = _documents()
    reports = []
    for asset_id, semantic in (
        ("asset-a-primary", "FAIL"),
        ("asset-a-global", "PASS"),
        ("asset-b-primary", "UNKNOWN"),
    ):
        reports.extend(
            [
                SimpleNamespace(
                    id=f"{asset_id}-q2",
                    render_asset_id=asset_id,
                    report_type="deterministic",
                    created_at=1,
                    decision="PASS",
                    metrics_json={},
                    issues_json=[],
                ),
                SimpleNamespace(
                    id=f"{asset_id}-q3",
                    render_asset_id=asset_id,
                    report_type="semantic",
                    created_at=2,
                    decision=semantic,
                    metrics_json=(
                        {"unknown_reason": {"value": "provider_timeout"}}
                        if semantic == "UNKNOWN"
                        else {}
                    ),
                    issues_json=(
                        [{"code": "missing_object"}] if semantic == "FAIL" else []
                    ),
                ),
            ]
        )
    decisions = [
        SimpleNamespace(
            render_scene_id="scene-a",
            action="GLOBAL_REGENERATE",
            reason_code="primary_q3_failed",
        ),
        SimpleNamespace(
            render_scene_id="scene-b",
            action="FAIL",
            reason_code="quality_unknown",
        ),
    ]

    evidence = export_quality_evidence(
        _FakeSession([reports, decisions]),
        bindings=bindings,
        reveal_map=reveal,
    )

    assert evidence[("case-a", "run-case-a-0", 0)]["decision_action"] == (
        "GLOBAL_REGENERATE"
    )
    assert evidence[("case-b", "run-case-b-0", 0)]["panels"]["panel-123abc"][
        "semantic_unknown_reason"
    ] == "provider_timeout"
