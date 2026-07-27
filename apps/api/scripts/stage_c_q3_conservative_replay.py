"""阶段 C C9-R1 Q3 保守策略纯离线回放。"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from typing import Any

AUDIT_SCHEMA = "stage-c-recovery-calibration-audit-v1"
REPLAY_SCHEMA = "stage-c-q3-conservative-replay-v1"
POLICY_NAME = "internal-rehearsal-conservative-v1"

AUTO_ACCEPT_PRIMARY = "AUTO_ACCEPT_PRIMARY"
MANUAL_REVIEW = "MANUAL_REVIEW"
STABLE_FAILURE = "STABLE_FAILURE"

_DECISION_ACTIONS = {
    "ACCEPT_PRIMARY",
    "LOCAL_BBOX_REPAIR",
    "GLOBAL_REGENERATE",
    "USE_BACKUP_MODEL",
    "FAIL",
    "DEFER",
}
_DETERMINISTIC_DECISIONS = {"PASS", "FAIL"}
_SEMANTIC_DECISIONS = {"PASS", "FAIL", "UNKNOWN"}
_SYSTEM_STATUSES = {"selected", "candidate", "rejected"}
_ROOT_CAUSES = {
    "false_failure_primary_available",
    "global_regeneration_no_human_benefit",
    "human_unknown",
    "q3_false_negative_primary",
    "q3_false_positive_selected",
    "system_selection_mismatch",
}
_HASH_LENGTH = 64
_FROZEN_HASH_FIELDS = {
    "annotations_sha256",
    "bindings_sha256",
    "manifest_sha256",
    "reveal_map_sha256",
    "summary_sha256",
}


class StageCQ3ReplayError(ValueError):
    """C9-R1 输入或回放结果不符合冻结约束。"""


def replay_calibration(
    audit: dict[str, Any],
    *,
    source_audit_sha256: str,
) -> dict[str, Any]:
    """仅使用系统证据回放保守策略，人工标签只用于结果验收。"""

    _validate_sha256(source_audit_sha256, "source_audit_sha256")
    records = _validate_audit(audit)
    replayed_records = [_replay_record(record) for record in records]
    recommendation_counts = Counter(
        record["recommendation"] for record in replayed_records
    )
    evaluation = _evaluate(records, replayed_records)
    gate_blockers = _gate_blockers(
        recommendation_counts=recommendation_counts,
        evaluation=evaluation,
    )
    policy = {
        "policy_name": POLICY_NAME,
        "auto_accept_requirements": [
            "decision_action=ACCEPT_PRIMARY",
            "primary.deterministic_decision=PASS",
            "primary.semantic_decision=PASS",
            "primary.semantic_issue_codes=[]",
        ],
        "global_regeneration_enabled": False,
        "human_labels_used_for_decision": False,
        "manual_confirmation_required_for_internal_execute": True,
        "recommendation_scope": "operational_disposition_only",
        "required_d6_b_runtime_constraints": {
            "render_recovery_max_generation_attempts": 1,
            "render_backup_model_name": "",
            "automatic_user_delivery_enabled": False,
        },
    }
    policy_sha256 = hashlib.sha256(
        json.dumps(
            policy,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return {
        "schema_version": REPLAY_SCHEMA,
        "run_label": audit["run_label"],
        "split": audit["split"],
        "eval_set": audit["eval_set"],
        "policy": policy,
        "policy_sha256": policy_sha256,
        "frozen_inputs": {
            "source_audit_sha256": source_audit_sha256,
            "output_count": len(records),
            "panel_count": sum(len(record["panels"]) for record in records),
            "new_generation_calls": 0,
            "new_quality_vlm_calls": 0,
            "new_human_labels": 0,
        },
        "recommendation_counts": {
            action: recommendation_counts[action]
            for action in (AUTO_ACCEPT_PRIMARY, MANUAL_REVIEW, STABLE_FAILURE)
        },
        "known_error_containment": evaluation,
        "internal_rehearsal_gate": {
            "verdict": "PASS" if not gate_blockers else "BLOCKED",
            "blockers": gate_blockers,
            "scope": "internal_rehearsal_only",
            "stage_c_admission_decision": "EXTEND",
            "ready_for_holdout": False,
        },
        "records": replayed_records,
    }


def _validate_audit(audit: dict[str, Any]) -> list[dict[str, Any]]:
    if audit.get("schema_version") != AUDIT_SCHEMA:
        raise StageCQ3ReplayError("只接受冻结的阶段 C calibration audit v1")
    if audit.get("split") != "calibration":
        raise StageCQ3ReplayError("C9-R1 只允许回放 calibration，禁止读取 holdout")
    for field in ("run_label", "eval_set"):
        if not isinstance(audit.get(field), str) or not audit[field]:
            raise StageCQ3ReplayError(f"audit {field} 无效")

    frozen_inputs = audit.get("frozen_inputs")
    records = audit.get("records")
    root_cause_counts = audit.get("root_cause_counts")
    if (
        not isinstance(frozen_inputs, dict)
        or not isinstance(records, list)
        or not records
        or not isinstance(root_cause_counts, dict)
    ):
        raise StageCQ3ReplayError("audit frozen_inputs/records/root_cause_counts 无效")
    if frozen_inputs.get("output_count") != len(records):
        raise StageCQ3ReplayError("audit output_count 与 records 数量不一致")
    for field in _FROZEN_HASH_FIELDS:
        value = frozen_inputs.get(field)
        if not isinstance(value, str):
            raise StageCQ3ReplayError(f"audit frozen_inputs.{field} 缺失")
        _validate_sha256(value, f"audit frozen_inputs.{field}")

    seen_outputs: set[tuple[str, int]] = set()
    panel_count = 0
    observed_root_causes: Counter[str] = Counter()
    for record in records:
        _validate_record(record)
        output_ref = record["output_ref"]
        output_key = (output_ref["attempt_alias"], output_ref["output_index"])
        if output_key in seen_outputs:
            raise StageCQ3ReplayError(f"audit output_ref 重复: {output_key}")
        seen_outputs.add(output_key)
        panel_count += len(record["panels"])
        observed_root_causes.update(record["root_causes"])
    if frozen_inputs.get("panel_count") != panel_count:
        raise StageCQ3ReplayError("audit panel_count 与 records 面板数量不一致")

    expected_root_causes = {
        cause: observed_root_causes[cause] for cause in sorted(_ROOT_CAUSES)
    }
    if root_cause_counts != expected_root_causes:
        raise StageCQ3ReplayError("audit root_cause_counts 与逐条归因不一致")
    return records


def _validate_record(record: dict[str, Any]) -> None:
    if not isinstance(record, dict):
        raise StageCQ3ReplayError("audit record 必须是对象")
    for field in ("case_id", "target_issue_group", "decision_reason", "scene_status"):
        if not isinstance(record.get(field), str) or not record[field]:
            raise StageCQ3ReplayError(f"audit record {field} 无效")
    if record.get("decision_action") not in _DECISION_ACTIONS:
        raise StageCQ3ReplayError("audit decision_action 无效")
    if record.get("system_selection_action") not in {
        "PRIMARY",
        "LOCAL_BBOX_REPAIR",
        "GLOBAL_REGENERATE",
        "USE_BACKUP_MODEL",
        "none",
    }:
        raise StageCQ3ReplayError("audit system_selection_action 无效")
    if record.get("human_final_selection_action") not in {
        "PRIMARY",
        "LOCAL_BBOX_REPAIR",
        "GLOBAL_REGENERATE",
        "USE_BACKUP_MODEL",
        "none",
    }:
        raise StageCQ3ReplayError("audit human_final_selection_action 无效")

    output_ref = record.get("output_ref")
    if (
        not isinstance(output_ref, dict)
        or not isinstance(output_ref.get("attempt_alias"), str)
        or not output_ref["attempt_alias"]
        or not isinstance(output_ref.get("output_index"), int)
        or output_ref["output_index"] < 0
    ):
        raise StageCQ3ReplayError("audit output_ref 无效")
    root_causes = record.get("root_causes")
    if (
        not isinstance(root_causes, list)
        or len(root_causes) != len(set(root_causes))
        or any(cause not in _ROOT_CAUSES for cause in root_causes)
    ):
        raise StageCQ3ReplayError("audit root_causes 无效")

    panels = record.get("panels")
    if not isinstance(panels, list) or not panels:
        raise StageCQ3ReplayError("audit panels 为空")
    panel_ids: set[str] = set()
    primary_count = 0
    for panel in panels:
        _validate_panel(panel)
        if panel["panel_id"] in panel_ids:
            raise StageCQ3ReplayError(f"audit panel_id 重复: {panel['panel_id']}")
        panel_ids.add(panel["panel_id"])
        primary_count += panel["action"] == "PRIMARY"
    if primary_count != 1:
        raise StageCQ3ReplayError("每条 audit record 必须恰有一个 PRIMARY panel")


def _validate_panel(panel: dict[str, Any]) -> None:
    if not isinstance(panel, dict):
        raise StageCQ3ReplayError("audit panel 必须是对象")
    if not isinstance(panel.get("panel_id"), str) or not panel["panel_id"]:
        raise StageCQ3ReplayError("audit panel_id 无效")
    if panel.get("action") not in {
        "PRIMARY",
        "LOCAL_BBOX_REPAIR",
        "GLOBAL_REGENERATE",
        "USE_BACKUP_MODEL",
    }:
        raise StageCQ3ReplayError("audit panel action 无效")
    if panel.get("system_status") not in _SYSTEM_STATUSES:
        raise StageCQ3ReplayError("audit panel system_status 无效")
    if panel.get("deterministic_decision") not in _DETERMINISTIC_DECISIONS:
        raise StageCQ3ReplayError("audit panel deterministic_decision 无效")
    if panel.get("semantic_decision") not in _SEMANTIC_DECISIONS:
        raise StageCQ3ReplayError("audit panel semantic_decision 无效")
    issue_codes = panel.get("semantic_issue_codes")
    if (
        not isinstance(issue_codes, list)
        or len(issue_codes) != len(set(issue_codes))
        or any(not isinstance(code, str) or not code for code in issue_codes)
    ):
        raise StageCQ3ReplayError("audit panel semantic_issue_codes 无效")
    unknown_reason = panel.get("semantic_unknown_reason")
    if unknown_reason is not None and (
        not isinstance(unknown_reason, str) or not unknown_reason
    ):
        raise StageCQ3ReplayError("audit panel semantic_unknown_reason 无效")
    if panel["semantic_decision"] == "UNKNOWN" and unknown_reason is None:
        raise StageCQ3ReplayError("Q3 UNKNOWN 必须携带 unknown reason")
    human_label = panel.get("human_label")
    if not isinstance(human_label, dict):
        raise StageCQ3ReplayError("audit panel human_label 无效")
    for field in ("deliverable", "protected_region_drift", "target_issue_improved"):
        if human_label.get(field) not in {True, False, None}:
            raise StageCQ3ReplayError(f"audit panel human_label.{field} 无效")


def _replay_record(record: dict[str, Any]) -> dict[str, Any]:
    primary = next(panel for panel in record["panels"] if panel["action"] == "PRIMARY")
    recommendation, reason_code = _recommend(record, primary)
    return {
        "case_id": record["case_id"],
        "output_ref": record["output_ref"],
        "primary_panel_id": primary["panel_id"],
        "recommendation": recommendation,
        "reason_code": reason_code,
        "selected_action": (
            "PRIMARY" if recommendation == AUTO_ACCEPT_PRIMARY else "none"
        ),
        "requires_human_review": recommendation == MANUAL_REVIEW,
        "additional_generation_allowed": False,
    }


def _recommend(
    record: dict[str, Any],
    primary: dict[str, Any],
) -> tuple[str, str]:
    if primary["deterministic_decision"] != "PASS":
        return STABLE_FAILURE, "primary_deterministic_gate_failed"
    if (
        record["decision_action"] == "ACCEPT_PRIMARY"
        and primary["semantic_decision"] == "PASS"
        and not primary["semantic_issue_codes"]
    ):
        return AUTO_ACCEPT_PRIMARY, "clean_primary_pass"
    if primary["semantic_decision"] == "UNKNOWN":
        return MANUAL_REVIEW, "q3_unknown_requires_review"
    if record["decision_action"] == "GLOBAL_REGENERATE":
        return MANUAL_REVIEW, "global_regeneration_suppressed"
    if primary["semantic_decision"] == "FAIL":
        return MANUAL_REVIEW, "q3_failure_requires_review"
    return MANUAL_REVIEW, "non_clean_primary_requires_review"


def _evaluate(
    source_records: list[dict[str, Any]],
    replayed_records: list[dict[str, Any]],
) -> dict[str, int]:
    recommendation_by_output = {
        (
            record["output_ref"]["attempt_alias"],
            record["output_ref"]["output_index"],
        ): record["recommendation"]
        for record in replayed_records
    }
    metrics: Counter[str] = Counter()
    for record in source_records:
        output_ref = record["output_ref"]
        recommendation = recommendation_by_output[
            (output_ref["attempt_alias"], output_ref["output_index"])
        ]
        root_causes = set(record["root_causes"])
        primary = next(
            panel for panel in record["panels"] if panel["action"] == "PRIMARY"
        )
        if (
            "q3_false_positive_selected" in root_causes
            and recommendation == AUTO_ACCEPT_PRIMARY
        ):
            metrics["known_q3_false_positive_auto_selected"] += 1
        if (
            "q3_false_negative_primary" in root_causes
            and recommendation == STABLE_FAILURE
        ):
            metrics["known_q3_false_negative_auto_failed"] += 1
        if (
            primary["human_label"]["deliverable"] is False
            and recommendation == AUTO_ACCEPT_PRIMARY
        ):
            metrics["known_non_deliverable_primary_auto_selected"] += 1
        if (
            primary["human_label"]["deliverable"] is None
            and recommendation == AUTO_ACCEPT_PRIMARY
        ):
            metrics["human_unknown_primary_auto_selected"] += 1
        if recommendation == MANUAL_REVIEW:
            metrics["manual_review_records"] += 1
        if recommendation == STABLE_FAILURE:
            metrics["stable_failure_records"] += 1
    return {
        "baseline_q3_false_positive_selected": sum(
            "q3_false_positive_selected" in record["root_causes"]
            for record in source_records
        ),
        "baseline_q3_false_negative_primary": sum(
            "q3_false_negative_primary" in record["root_causes"]
            for record in source_records
        ),
        "baseline_false_failure_primary_available": sum(
            "false_failure_primary_available" in record["root_causes"]
            for record in source_records
        ),
        "baseline_global_regeneration_no_human_benefit": sum(
            "global_regeneration_no_human_benefit" in record["root_causes"]
            for record in source_records
        ),
        "known_q3_false_positive_auto_selected": metrics[
            "known_q3_false_positive_auto_selected"
        ],
        "known_q3_false_negative_auto_failed": metrics[
            "known_q3_false_negative_auto_failed"
        ],
        "known_non_deliverable_primary_auto_selected": metrics[
            "known_non_deliverable_primary_auto_selected"
        ],
        "human_unknown_primary_auto_selected": metrics[
            "human_unknown_primary_auto_selected"
        ],
        "manual_review_records": metrics["manual_review_records"],
        "stable_failure_records": metrics["stable_failure_records"],
        "global_regeneration_recommendations": 0,
    }


def _gate_blockers(
    *,
    recommendation_counts: Counter[str],
    evaluation: dict[str, int],
) -> list[str]:
    blockers: list[str] = []
    if evaluation["known_q3_false_positive_auto_selected"]:
        blockers.append("known_q3_false_positive_still_auto_selected")
    if evaluation["known_q3_false_negative_auto_failed"]:
        blockers.append("known_q3_false_negative_still_auto_failed")
    if evaluation["known_non_deliverable_primary_auto_selected"]:
        blockers.append("known_non_deliverable_primary_auto_selected")
    if evaluation["global_regeneration_recommendations"]:
        blockers.append("global_regeneration_not_suppressed")
    if not sum(recommendation_counts.values()):
        blockers.append("empty_replay")
    return blockers


def _validate_sha256(value: str, field: str) -> None:
    if len(value) != _HASH_LENGTH or any(
        character not in "0123456789abcdef" for character in value
    ):
        raise StageCQ3ReplayError(f"{field} 必须是 64 位小写 SHA-256")
