from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from scripts import replay_stage_c_q3_calibration as replay_cli
from scripts import stage_c_q3_conservative_replay as replay

AUDIT_SHA256 = "a" * 64


def _panel(
    panel_id: str,
    *,
    action: str = "PRIMARY",
    deterministic: str = "PASS",
    semantic: str = "PASS",
    issues: list[str] | None = None,
    deliverable: bool | None = True,
) -> dict:
    return {
        "panel_id": panel_id,
        "action": action,
        "system_status": "selected" if action == "PRIMARY" else "candidate",
        "deterministic_decision": deterministic,
        "semantic_decision": semantic,
        "semantic_issue_codes": issues or [],
        "semantic_unknown_reason": "response_invalid" if semantic == "UNKNOWN" else None,
        "human_label": {
            "deliverable": deliverable,
            "protected_region_drift": False if deliverable else None,
            "target_issue_improved": deliverable,
        },
    }


def _record(
    index: int,
    *,
    decision_action: str = "ACCEPT_PRIMARY",
    primary: dict | None = None,
    extra_panels: list[dict] | None = None,
    roots: list[str] | None = None,
    human_selection: str = "PRIMARY",
) -> dict:
    return {
        "case_id": f"case-{index}",
        "target_issue_group": "no_blocking_issue",
        "decision_action": decision_action,
        "decision_reason": "fixture",
        "scene_status": "SUCCEEDED",
        "system_selection_action": (
            "PRIMARY"
            if decision_action == "ACCEPT_PRIMARY"
            else (
                decision_action
                if decision_action
                in {
                    "LOCAL_BBOX_REPAIR",
                    "GLOBAL_REGENERATE",
                    "USE_BACKUP_MODEL",
                }
                else "none"
            )
        ),
        "human_final_selection_action": human_selection,
        "output_ref": {
            "attempt_alias": f"attempt-{index}",
            "output_index": index,
        },
        "root_causes": roots or [],
        "panels": [primary or _panel(f"panel-{index}"), *(extra_panels or [])],
    }


def _audit() -> dict:
    records = [
        _record(0),
        _record(
            1,
            primary=_panel(
                "panel-1",
                issues=["quality_structure_furniture_missing"],
                deliverable=False,
            ),
            roots=["q3_false_positive_selected", "system_selection_mismatch"],
            human_selection="none",
        ),
        _record(
            2,
            decision_action="GLOBAL_REGENERATE",
            primary=_panel(
                "panel-2",
                semantic="FAIL",
                issues=["quality_structure_severe_drift"],
            ),
            extra_panels=[
                _panel(
                    "panel-2-a2",
                    action="GLOBAL_REGENERATE",
                    deliverable=False,
                )
            ],
            roots=[
                "global_regeneration_no_human_benefit",
                "q3_false_negative_primary",
                "q3_false_positive_selected",
                "system_selection_mismatch",
            ],
        ),
        _record(
            3,
            decision_action="FAIL",
            primary=_panel("panel-3", semantic="UNKNOWN"),
            roots=[
                "false_failure_primary_available",
                "q3_false_negative_primary",
                "system_selection_mismatch",
            ],
        ),
        _record(
            4,
            decision_action="FAIL",
            primary=_panel("panel-4", deterministic="FAIL", semantic="FAIL"),
            human_selection="none",
        ),
    ]
    root_counts = {
        cause: sum(cause in record["root_causes"] for record in records)
        for cause in sorted(replay._ROOT_CAUSES)
    }
    return {
        "schema_version": replay.AUDIT_SCHEMA,
        "run_label": "fixture-calibration",
        "split": "calibration",
        "eval_set": "fixture-v1",
        "frozen_inputs": {
            "output_count": len(records),
            "panel_count": sum(len(record["panels"]) for record in records),
            "annotations_sha256": "1" * 64,
            "bindings_sha256": "2" * 64,
            "manifest_sha256": "3" * 64,
            "reveal_map_sha256": "4" * 64,
            "summary_sha256": "5" * 64,
        },
        "root_cause_counts": root_counts,
        "records": records,
    }


def test_replay_routes_non_clean_results_without_global_regeneration() -> None:
    result = replay.replay_calibration(
        _audit(),
        source_audit_sha256=AUDIT_SHA256,
    )

    assert result["recommendation_counts"] == {
        replay.AUTO_ACCEPT_PRIMARY: 1,
        replay.MANUAL_REVIEW: 3,
        replay.STABLE_FAILURE: 1,
    }
    assert [record["recommendation"] for record in result["records"]] == [
        replay.AUTO_ACCEPT_PRIMARY,
        replay.MANUAL_REVIEW,
        replay.MANUAL_REVIEW,
        replay.MANUAL_REVIEW,
        replay.STABLE_FAILURE,
    ]
    assert all(
        record["additional_generation_allowed"] is False
        for record in result["records"]
    )
    assert result["policy"]["recommendation_scope"] == (
        "operational_disposition_only"
    )
    assert result["policy"]["required_d6_b_runtime_constraints"] == {
        "render_recovery_max_generation_attempts": 1,
        "render_backup_model_name": "",
        "automatic_user_delivery_enabled": False,
    }
    assert result["known_error_containment"][
        "known_q3_false_positive_auto_selected"
    ] == 0
    assert result["known_error_containment"][
        "known_q3_false_negative_auto_failed"
    ] == 0
    assert result["internal_rehearsal_gate"] == {
        "verdict": "PASS",
        "blockers": [],
        "scope": "internal_rehearsal_only",
        "stage_c_admission_decision": "EXTEND",
        "ready_for_holdout": False,
    }


def test_human_labels_and_root_causes_do_not_change_policy_recommendations() -> None:
    source = _audit()
    baseline = replay.replay_calibration(
        source,
        source_audit_sha256=AUDIT_SHA256,
    )
    changed = copy.deepcopy(source)
    for record in changed["records"]:
        record["human_final_selection_action"] = "none"
        record["root_causes"] = []
        for panel in record["panels"]:
            panel["human_label"] = {
                "deliverable": None,
                "protected_region_drift": None,
                "target_issue_improved": None,
            }
    changed["root_cause_counts"] = {
        cause: 0 for cause in sorted(replay._ROOT_CAUSES)
    }

    rerun = replay.replay_calibration(
        changed,
        source_audit_sha256=AUDIT_SHA256,
    )

    assert [
        (record["recommendation"], record["reason_code"])
        for record in baseline["records"]
    ] == [
        (record["recommendation"], record["reason_code"])
        for record in rerun["records"]
    ]


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (lambda audit: audit.update(split="holdout"), "禁止读取 holdout"),
        (
            lambda audit: audit["frozen_inputs"].update(output_count=99),
            "output_count",
        ),
        (
            lambda audit: audit["records"][1].update(
                output_ref=audit["records"][0]["output_ref"]
            ),
            "output_ref 重复",
        ),
        (
            lambda audit: audit["root_cause_counts"].update(
                q3_false_negative_primary=99
            ),
            "root_cause_counts",
        ),
    ],
)
def test_replay_fails_closed_on_frozen_input_drift(
    mutation,
    message: str,
) -> None:
    audit = _audit()
    mutation(audit)

    with pytest.raises(replay.StageCQ3ReplayError, match=message):
        replay.replay_calibration(
            audit,
            source_audit_sha256=AUDIT_SHA256,
        )


def test_cli_helpers_verify_hash_and_refuse_overwrite(tmp_path: Path) -> None:
    audit_path = tmp_path / "audit.json"
    payload = json.dumps(_audit(), sort_keys=True).encode()
    audit_path.write_bytes(payload)
    expected_sha256 = hashlib.sha256(payload).hexdigest()

    loaded, actual_sha256 = replay_cli._load_and_verify(
        audit_path,
        expected_sha256,
    )
    assert loaded["run_label"] == "fixture-calibration"
    assert actual_sha256 == expected_sha256

    with pytest.raises(replay.StageCQ3ReplayError, match="SHA-256 不匹配"):
        replay_cli._load_and_verify(audit_path, "f" * 64)

    target = tmp_path / "replay.json"
    replay_cli._write_replay(target, {"verdict": "PASS"})
    with pytest.raises(replay.StageCQ3ReplayError, match="拒绝覆盖"):
        replay_cli._write_replay(target, {"verdict": "BLOCKED"})
