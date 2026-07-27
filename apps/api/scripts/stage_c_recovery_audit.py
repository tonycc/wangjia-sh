"""阶段 C calibration 负样本逐例归因的纯逻辑。"""

from __future__ import annotations

from collections import Counter
from typing import Any

from scripts import stage_c_recovery_scoring

AUDIT_SCHEMA = "stage-c-recovery-calibration-audit-v1"
DECISION_ACTIONS = {
    "ACCEPT_PRIMARY",
    "LOCAL_BBOX_REPAIR",
    "GLOBAL_REGENERATE",
    "USE_BACKUP_MODEL",
    "DEFER",
    "FAIL",
}


class StageCRecoveryAuditError(ValueError):
    """逐例归因输入不满足冻结契约。"""


def audit_calibration(
    *,
    annotations: dict[str, Any],
    reveal_map: dict[str, Any],
    bindings: dict[str, Any],
    quality_evidence: dict[
        stage_c_recovery_scoring.OutputKey,
        dict[str, Any],
    ],
    frozen_hashes: dict[str, str],
) -> dict[str, Any]:
    outputs = stage_c_recovery_scoring.join_calibration_outputs(
        annotations,
        reveal_map,
        bindings,
    )
    expected_keys = {output["key"] for output in outputs}
    if set(quality_evidence) != expected_keys:
        raise StageCRecoveryAuditError("quality evidence 与 calibration 输出身份集合不一致")
    _validate_hashes(frozen_hashes)

    root_counts: Counter[str] = Counter()
    records: list[dict[str, Any]] = []
    for output in outputs:
        key = output["key"]
        evidence = quality_evidence[key]
        evidence_panels = evidence.get("panels")
        if not isinstance(evidence_panels, dict):
            raise StageCRecoveryAuditError(f"quality evidence panels 无效: {key}")
        expected_panel_ids = [panel["panel_id"] for panel in output["panels"]]
        if set(evidence_panels) != set(expected_panel_ids):
            raise StageCRecoveryAuditError(f"quality evidence panel 集合不一致: {key}")
        decision_action = evidence.get("decision_action")
        decision_reason = evidence.get("decision_reason")
        scene_status = evidence.get("scene_status")
        if (
            decision_action not in DECISION_ACTIONS
            or not isinstance(decision_reason, str)
            or not decision_reason
            or any(
                character not in "abcdefghijklmnopqrstuvwxyz0123456789_"
                for character in decision_reason
            )
            or scene_status not in {"SUCCEEDED", "FAILED"}
        ):
            raise StageCRecoveryAuditError(f"quality evidence 决策或 scene 状态无效: {key}")

        panels: list[dict[str, Any]] = []
        for panel in output["panels"]:
            panel_evidence = evidence_panels[panel["panel_id"]]
            panels.append(_audit_panel(panel, panel_evidence, key))
        root_causes = _root_causes(output, panels, scene_status)
        root_counts.update(root_causes)
        human_selection_action = _selection_action(
            output["human_final_selection"],
            panels,
        )
        system_selection_action = _selection_action(
            output["system_selected_panel"],
            panels,
        )
        records.append(
            {
                "case_id": key[0],
                "output_ref": {
                    "attempt_alias": key[1],
                    "output_index": key[2],
                },
                "target_issue_group": output["target_issue_group"],
                "scene_status": scene_status,
                "decision_action": decision_action,
                "decision_reason": decision_reason,
                "human_final_selection_action": human_selection_action,
                "system_selection_action": system_selection_action,
                "root_causes": root_causes,
                "panels": panels,
            }
        )

    return {
        "schema_version": AUDIT_SCHEMA,
        "eval_set": annotations["eval_set"],
        "run_label": reveal_map.get("run_label"),
        "split": "calibration",
        "frozen_inputs": {
            **frozen_hashes,
            "output_count": len(outputs),
            "panel_count": sum(len(output["panels"]) for output in outputs),
        },
        "root_cause_counts": dict(sorted(root_counts.items())),
        "records": records,
    }


def _audit_panel(
    panel: dict[str, Any],
    evidence: Any,
    key: stage_c_recovery_scoring.OutputKey,
) -> dict[str, Any]:
    if not isinstance(evidence, dict):
        raise StageCRecoveryAuditError(f"quality panel evidence 无效: {key}")
    deterministic = evidence.get("deterministic_decision")
    semantic = evidence.get("semantic_decision")
    issue_codes = evidence.get("semantic_issue_codes")
    unknown_reason = evidence.get("semantic_unknown_reason")
    if deterministic not in {"PASS", "FAIL", "UNKNOWN"}:
        raise StageCRecoveryAuditError(f"deterministic decision 无效: {key}")
    if semantic not in {"PASS", "FAIL", "UNKNOWN"}:
        raise StageCRecoveryAuditError(f"semantic decision 无效: {key}")
    if not isinstance(issue_codes, list) or not all(
        isinstance(code, str) and code for code in issue_codes
    ):
        raise StageCRecoveryAuditError(f"semantic issue codes 无效: {key}")
    if unknown_reason is not None and not isinstance(unknown_reason, str):
        raise StageCRecoveryAuditError(f"semantic unknown reason 无效: {key}")
    return {
        "panel_id": panel["panel_id"],
        "action": panel["action"],
        "system_status": panel["status"],
        "human_label": panel["label"],
        "deterministic_decision": deterministic,
        "semantic_decision": semantic,
        "semantic_issue_codes": sorted(set(issue_codes)),
        "semantic_unknown_reason": unknown_reason,
    }


def _root_causes(
    output: dict[str, Any],
    panels: list[dict[str, Any]],
    scene_status: str,
) -> list[str]:
    causes: set[str] = set()
    primary = next(panel for panel in panels if panel["action"] == "PRIMARY")
    selected = next(
        (panel for panel in panels if panel["system_status"] == "selected"),
        None,
    )
    global_candidate = next(
        (panel for panel in panels if panel["action"] == "GLOBAL_REGENERATE"),
        None,
    )

    if (
        selected is not None
        and selected["human_label"]["deliverable"] is False
        and selected["semantic_decision"] == "PASS"
    ):
        causes.add("q3_false_positive_selected")
    if (
        primary["human_label"]["deliverable"] is True
        and primary["semantic_decision"] in {"FAIL", "UNKNOWN"}
    ):
        causes.add("q3_false_negative_primary")
    if (
        scene_status == "FAILED"
        and output["human_final_selection"] == primary["panel_id"]
    ):
        causes.add("false_failure_primary_available")
    if (
        global_candidate is not None
        and global_candidate["human_label"]["deliverable"] is False
    ):
        causes.add("global_regeneration_no_human_benefit")
    if any(
        panel["deterministic_decision"] == "FAIL"
        and panel["human_label"]["deliverable"] is True
        for panel in panels
    ):
        causes.add("deterministic_human_disagreement")
    if (
        output["human_final_selection"] == "unknown"
        or any(
            value is None
            for panel in panels
            for value in panel["human_label"].values()
        )
    ):
        causes.add("human_unknown")
    if output["human_final_selection"] != output["system_selected_panel"]:
        causes.add("system_selection_mismatch")
    return sorted(causes)


def _selection_action(selection: str, panels: list[dict[str, Any]]) -> str:
    if selection in {"none", "unknown"}:
        return selection
    for panel in panels:
        if panel["panel_id"] == selection:
            return panel["action"]
    raise StageCRecoveryAuditError(f"selection 未对应当前 panel: {selection}")


def _validate_hashes(hashes: dict[str, str]) -> None:
    required = {
        "summary_sha256",
        "annotations_sha256",
        "reveal_map_sha256",
        "bindings_sha256",
        "manifest_sha256",
    }
    if set(hashes) != required:
        raise StageCRecoveryAuditError("audit 冻结输入 hash 字段集合不一致")
    if not all(
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
        for value in hashes.values()
    ):
        raise StageCRecoveryAuditError("audit 冻结输入 SHA-256 无效")
