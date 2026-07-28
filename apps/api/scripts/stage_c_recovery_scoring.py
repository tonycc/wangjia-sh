"""阶段 C calibration 揭盲评分的纯数据逻辑。"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any

from scripts.eval_lib import proportion_estimate

ANNOTATION_SCHEMA = "stage-c-recovery-human-annotation-v1"
REVEAL_SCHEMA = "stage-c-recovery-reveal-map-v1"
BINDINGS_SCHEMA = "stage-c-recovery-run-bindings-v1"
SUMMARY_SCHEMA = "stage-c-recovery-calibration-summary-v1"
SUMMARY_SCHEMA_V2 = "stage-c-recovery-calibration-summary-v2"
ADMISSION_PROFILE_SCHEMA = "d6c-controlled-admission-profile-v1"
READY_FOR_HOLDOUT = "READY_FOR_HOLDOUT"
ALLOWED_ACTIONS = {
    "PRIMARY",
    "LOCAL_BBOX_REPAIR",
    "GLOBAL_REGENERATE",
    "USE_BACKUP_MODEL",
}
TERMINAL_ATTEMPT_STATUSES = {"SUCCEEDED", "FAILED", "INTERRUPTED"}

OutputKey = tuple[str, str, int]


class StageCRecoveryScoringError(ValueError):
    """揭盲评分输入不满足冻结契约。"""


def output_key(record: dict[str, Any]) -> OutputKey:
    output_ref = record.get("output_ref")
    if not isinstance(output_ref, dict):
        raise StageCRecoveryScoringError("记录缺少 output_ref")
    case_id = record.get("case_id")
    attempt_alias = output_ref.get("attempt_alias")
    output_index = output_ref.get("output_index")
    if not isinstance(case_id, str) or not case_id:
        raise StageCRecoveryScoringError("case_id 无效")
    if not isinstance(attempt_alias, str) or not attempt_alias:
        raise StageCRecoveryScoringError("attempt_alias 无效")
    if not isinstance(output_index, int) or output_index < 0:
        raise StageCRecoveryScoringError("output_index 无效")
    return case_id, attempt_alias, output_index


def score_calibration(
    *,
    annotations: dict[str, Any],
    reveal_map: dict[str, Any],
    bindings: dict[str, Any],
    required_problem_groups: list[str],
    attempts: list[dict[str, Any]],
    provenance: dict[OutputKey, dict[str, Any]],
    frozen_hashes: dict[str, str],
) -> dict[str, Any]:
    outputs = join_calibration_outputs(annotations, reveal_map, bindings)
    output_keys = [output["key"] for output in outputs]
    if set(provenance) != set(output_keys):
        raise StageCRecoveryScoringError("provenance 与 calibration 输出身份集合不一致")
    _validate_frozen_hashes(frozen_hashes)

    action_labels: dict[str, list[dict[str, Any]]] = defaultdict(list)
    group_outputs: dict[str, list[dict[str, Any]]] = defaultdict(list)
    adjudicated_count = 0
    for output in outputs:
        group_outputs[output["target_issue_group"]].append(output)
        adjudicated_count += output["adjudication_status"] == "adjudicated"
        for panel in output["panels"]:
            action_labels[panel["action"]].append(panel)

    by_action = {
        action: _action_metrics(labels)
        for action, labels in sorted(action_labels.items())
    }
    paired_actions = _paired_action_metrics(outputs)
    selection = _selection_metrics(outputs)
    by_group = {
        group: _group_metrics(rows)
        for group, rows in sorted(group_outputs.items())
    }
    operations = _operational_metrics(
        attempts=attempts,
        expected_keys=set(output_keys),
        provenance=provenance,
    )
    observed_groups = sorted(group_outputs)
    required = _required_groups(required_problem_groups)
    covered = sorted(set(required) & set(observed_groups))
    missing = sorted(set(required) - set(covered))
    local_repair_count = len(action_labels.get("LOCAL_BBOX_REPAIR", []))
    unknown_label_count = sum(
        value is None
        for output in outputs
        for panel in output["panels"]
        for value in (
            panel["label"]["deliverable"],
            panel["label"]["target_issue_improved"],
            panel["label"]["protected_region_drift"],
        )
    )
    unknown_selection_count = sum(
        output["human_final_selection"] == "unknown" for output in outputs
    )

    blockers = ["holdout_not_run"]
    if missing:
        blockers.append("required_problem_groups_missing")
    if local_repair_count == 0:
        blockers.append("local_repair_candidates_missing")
    global_metrics = by_action.get("GLOBAL_REGENERATE")
    if (
        global_metrics
        and global_metrics["deliverable_rate"]["denominator"] > 0
        and global_metrics["deliverable_rate"]["numerator"] == 0
    ):
        blockers.append("global_regeneration_positive_benefit_not_observed")
    if unknown_label_count or unknown_selection_count:
        blockers.append("human_unknown_labels_present")
    if operations["cost"]["unknown_cost_attempts"]:
        blockers.append("cost_evidence_incomplete")
    if operations["duplicate_paid_calls"]["unexpected_count"]:
        blockers.append("duplicate_paid_calls_detected")
    if operations["selected_provenance"]["complete"]["numerator"] != operations[
        "selected_provenance"
    ]["complete"]["denominator"]:
        blockers.append("selected_provenance_incomplete")
    if any(
        metric["insufficient"]
        for pair in paired_actions.values()
        for metric in pair.values()
        if isinstance(metric, dict) and "insufficient" in metric
    ):
        blockers.append("paired_sample_insufficient")

    return {
        "schema_version": SUMMARY_SCHEMA,
        "eval_set": annotations["eval_set"],
        "run_label": reveal_map.get("run_label"),
        "split": "calibration",
        "calibration_verdict": "EXTEND",
        "frozen_inputs": {
            **frozen_hashes,
            "output_count": len(outputs),
            "panel_count": sum(len(output["panels"]) for output in outputs),
        },
        "human_evaluation": {
            "rater_count": 2,
            "adjudicated_output_count": adjudicated_count,
            "agreement_output_count": len(outputs) - adjudicated_count,
            "unknown_label_count": unknown_label_count,
            "unknown_selection_count": unknown_selection_count,
            "by_action": by_action,
            "paired_actions": paired_actions,
            "by_target_issue_group": by_group,
        },
        "selection": selection,
        "operations": operations,
        "coverage": {
            "required_problem_groups": required,
            "observed_target_issue_groups": observed_groups,
            "directly_covered_required_groups": covered,
            "missing_required_problem_groups": missing,
            "local_repair_candidate_count": local_repair_count,
            "holdout_run": False,
        },
        "blockers": sorted(set(blockers)),
    }


def apply_controlled_admission_profile(
    summary: dict[str, Any],
    *,
    admission_profile: dict[str, Any],
    admission_profile_sha256: str,
) -> dict[str, Any]:
    """将 v1 评分证据按冻结的受控人工复核 profile 裁决为 summary-v2。"""

    _validate_admission_profile(admission_profile)
    _validate_sha256(admission_profile_sha256, "admission_profile_sha256")
    if summary.get("schema_version") != SUMMARY_SCHEMA:
        raise StageCRecoveryScoringError("受控准入只接受 calibration summary-v1")
    if summary.get("split") != "calibration":
        raise StageCRecoveryScoringError("受控准入只接受 calibration split")
    if summary.get("eval_set") != admission_profile["sample_boundary"]["eval_set"]:
        raise StageCRecoveryScoringError("summary 与 admission profile eval_set 不一致")

    frozen_inputs = summary.get("frozen_inputs")
    human = summary.get("human_evaluation")
    selection = summary.get("selection")
    operations = summary.get("operations")
    coverage = summary.get("coverage")
    if not all(
        isinstance(value, dict)
        for value in (frozen_inputs, human, selection, operations, coverage)
    ):
        raise StageCRecoveryScoringError("summary-v1 评分区块不完整")

    thresholds = admission_profile["thresholds"]
    output_count = _required_non_negative_int(
        frozen_inputs.get("output_count"),
        "frozen_inputs.output_count",
        positive=True,
    )
    if (
        output_count
        != admission_profile["sample_boundary"]["calibration_output_count"]
    ):
        raise StageCRecoveryScoringError("summary 输出数与 admission profile 不一致")

    threshold_evaluation: dict[str, dict[str, Any]] = {}

    def evaluate(
        name: str,
        *,
        observed: int | float | None,
        operator: str,
        threshold: int | float,
    ) -> bool:
        passed = (
            observed is not None
            and (
                observed >= threshold
                if operator == ">="
                else observed <= threshold
            )
        )
        threshold_evaluation[name] = {
            "observed": observed,
            "operator": operator,
            "threshold": threshold,
            "passed": passed,
        }
        return passed

    blockers: list[str] = []
    safety_blockers: list[str] = []

    unknown_labels = _required_non_negative_int(
        human.get("unknown_label_count"),
        "human_evaluation.unknown_label_count",
    )
    if not evaluate(
        "unknown_human_label_count",
        observed=unknown_labels,
        operator="<=",
        threshold=thresholds["unknown_human_label_count_max"],
    ):
        blockers.append("human_unknown_labels_present")
    unknown_selections = _required_non_negative_int(
        human.get("unknown_selection_count"),
        "human_evaluation.unknown_selection_count",
    )
    if not evaluate(
        "unknown_human_selection_count",
        observed=unknown_selections,
        operator="<=",
        threshold=thresholds["unknown_human_selection_count_max"],
    ):
        blockers.append("human_unknown_selections_present")

    human_no_result_rate = _required_rate_point_estimate(
        selection.get("human_no_result_rate"),
        "selection.human_no_result_rate",
    )
    if not evaluate(
        "human_no_result_rate",
        observed=human_no_result_rate,
        operator="<=",
        threshold=thresholds["human_no_result_rate_max"],
    ):
        blockers.append("human_no_result_rate_exceeded")
    if not evaluate(
        "human_deliverable_rate",
        observed=1.0 - human_no_result_rate,
        operator=">=",
        threshold=thresholds["human_deliverable_rate_min"],
    ):
        blockers.append("human_deliverable_rate_below_threshold")

    required_groups = coverage.get("required_problem_groups")
    covered_groups = coverage.get("directly_covered_required_groups")
    missing_groups = coverage.get("missing_required_problem_groups")
    if not all(
        isinstance(value, list)
        for value in (required_groups, covered_groups, missing_groups)
    ):
        raise StageCRecoveryScoringError("coverage problem groups 无效")
    if not required_groups:
        raise StageCRecoveryScoringError("coverage.required_problem_groups 不能为空")
    coverage_rate = len(set(covered_groups)) / len(set(required_groups))
    if missing_groups or not evaluate(
        "required_problem_group_coverage_rate",
        observed=coverage_rate,
        operator=">=",
        threshold=thresholds["required_problem_group_coverage_rate_min"],
    ):
        blockers.append("required_problem_group_coverage_incomplete")

    local_count = _required_non_negative_int(
        coverage.get("local_repair_candidate_count"),
        "coverage.local_repair_candidate_count",
    )
    if not evaluate(
        "local_repair_candidate_count",
        observed=local_count,
        operator=">=",
        threshold=thresholds["local_repair_candidate_count_min"],
    ):
        blockers.append("local_repair_evidence_missing")
    action_metrics = human.get("by_action")
    if not isinstance(action_metrics, dict):
        raise StageCRecoveryScoringError("human_evaluation.by_action 无效")
    local_metrics = action_metrics.get("LOCAL_BBOX_REPAIR")
    local_deliverable_rate = None
    local_target_rate = None
    local_drift_rate = None
    if isinstance(local_metrics, dict):
        local_deliverable_rate = _rate_point_estimate(
            local_metrics.get("deliverable_rate"),
            "LOCAL_BBOX_REPAIR.deliverable_rate",
        )
        local_target_rate = _rate_point_estimate(
            local_metrics.get("target_issue_improved_rate"),
            "LOCAL_BBOX_REPAIR.target_issue_improved_rate",
        )
        local_drift_rate = _rate_point_estimate(
            local_metrics.get("protected_region_drift_rate"),
            "LOCAL_BBOX_REPAIR.protected_region_drift_rate",
        )
    if not evaluate(
        "local_repair_deliverable_rate",
        observed=local_deliverable_rate,
        operator=">=",
        threshold=thresholds["local_repair_deliverable_rate_min"],
    ):
        blockers.append("local_repair_deliverable_rate_below_threshold")
    target_improvement_passed = evaluate(
        "local_repair_target_improvement_rate",
        observed=local_target_rate,
        operator=">=",
        threshold=thresholds["local_repair_target_improvement_rate_min"],
    )
    if not target_improvement_passed:
        blockers.append("local_repair_target_improvement_below_threshold")
    protected_drift_passed = evaluate(
        "local_repair_protected_region_drift_rate",
        observed=local_drift_rate,
        operator="<=",
        threshold=thresholds["local_repair_protected_region_drift_rate_max"],
    )
    if local_drift_rate is None:
        blockers.append("local_repair_protection_evidence_missing")
    elif not protected_drift_passed:
        safety_blockers.append("local_repair_protected_region_drift_exceeded")

    global_metrics = action_metrics.get("GLOBAL_REGENERATE")
    global_count = (
        _required_non_negative_int(
            global_metrics.get("candidate_count"),
            "GLOBAL_REGENERATE.candidate_count",
        )
        if isinstance(global_metrics, dict)
        else 0
    )
    if (
        not admission_profile["recovery_actions"]["global_regeneration_enabled"]
        and global_count
    ):
        blockers.append("disabled_global_regeneration_observed")

    latency = operations.get("output_latency_ms")
    cost = operations.get("cost")
    duplicates = operations.get("duplicate_paid_calls")
    provenance = operations.get("selected_provenance")
    if not all(
        isinstance(value, dict)
        for value in (latency, cost, duplicates, provenance)
    ):
        raise StageCRecoveryScoringError("operations 评分区块不完整")
    if not evaluate(
        "output_latency_p95_ms",
        observed=_required_number(latency.get("p95"), "output_latency_ms.p95"),
        operator="<=",
        threshold=thresholds["output_latency_p95_ms_max"],
    ):
        blockers.append("output_latency_p95_exceeded")
    mean_cost = cost.get("mean_per_fully_costed_output")
    if mean_cost is not None:
        mean_cost = _required_number(
            mean_cost,
            "cost.mean_per_fully_costed_output",
        )
    if cost.get("currency") != admission_profile["cost_envelope"]["currency"]:
        blockers.append("cost_currency_mismatch")
    if not evaluate(
        "mean_cost_per_fully_costed_output_cny",
        observed=mean_cost,
        operator="<=",
        threshold=thresholds["mean_cost_per_fully_costed_output_cny_max"],
    ):
        blockers.append("mean_cost_per_output_exceeded_or_missing")
    known_total = _required_number(cost.get("known_total"), "cost.known_total")
    if not evaluate(
        "calibration_supplier_cost_cny",
        observed=known_total,
        operator="<=",
        threshold=admission_profile["cost_envelope"][
            "calibration_supplier_cost_cny_max"
        ],
    ):
        blockers.append("calibration_cost_envelope_exceeded")
    unknown_costs = _required_non_negative_int(
        cost.get("unknown_cost_attempts"),
        "cost.unknown_cost_attempts",
    )
    if not evaluate(
        "unknown_cost_attempt_count",
        observed=unknown_costs,
        operator="<=",
        threshold=thresholds["unknown_cost_attempt_count_max"],
    ):
        blockers.append("cost_evidence_incomplete")
    fully_costed = _required_non_negative_int(
        cost.get("fully_costed_outputs"),
        "cost.fully_costed_outputs",
    )
    if not evaluate(
        "fully_costed_output_count",
        observed=fully_costed,
        operator=">=",
        threshold=output_count,
    ):
        blockers.append("fully_costed_output_coverage_incomplete")

    unexpected_duplicates = _required_non_negative_int(
        duplicates.get("unexpected_count"),
        "duplicate_paid_calls.unexpected_count",
    )
    if not evaluate(
        "unexpected_duplicate_paid_call_count",
        observed=unexpected_duplicates,
        operator="<=",
        threshold=thresholds["unexpected_duplicate_paid_call_count_max"],
    ):
        safety_blockers.append("duplicate_paid_calls_detected")
    paid_after_success = _required_non_negative_int(
        duplicates.get("paid_after_success_count"),
        "duplicate_paid_calls.paid_after_success_count",
    )
    if not evaluate(
        "paid_after_success_count",
        observed=paid_after_success,
        operator="<=",
        threshold=thresholds["paid_after_success_count_max"],
    ):
        safety_blockers.append("paid_after_success_detected")

    provenance_rate = _rate_point_estimate(
        provenance.get("complete"),
        "selected_provenance.complete",
    )
    if not evaluate(
        "selected_provenance_complete_rate",
        observed=provenance_rate,
        operator=">=",
        threshold=thresholds["selected_provenance_complete_rate_min"],
    ):
        safety_blockers.append("selected_provenance_incomplete")

    all_blockers = sorted(set([*blockers, *safety_blockers]))
    verdict = (
        "NO_GO"
        if safety_blockers
        else ("EXTEND" if blockers else READY_FOR_HOLDOUT)
    )
    return {
        **summary,
        "schema_version": SUMMARY_SCHEMA_V2,
        "calibration_verdict": verdict,
        "frozen_inputs": {
            **frozen_inputs,
            "admission_profile_sha256": admission_profile_sha256,
        },
        "admission_profile": {
            "profile_name": admission_profile["profile_name"],
            "release_tier": admission_profile["release"]["tier"],
            "automatic_user_delivery_enabled": admission_profile["release"][
                "automatic_user_delivery_enabled"
            ],
            "manual_review_rate": admission_profile["release"]["manual_review_rate"],
            "statistical_claim_scope": admission_profile["release"][
                "statistical_claim_scope"
            ],
            "public_production_thresholds_status": admission_profile[
                "public_production_thresholds"
            ]["status"],
        },
        "threshold_evaluation": dict(sorted(threshold_evaluation.items())),
        "blockers": all_blockers,
    }


def join_calibration_outputs(
    annotations: dict[str, Any],
    reveal_map: dict[str, Any],
    bindings: dict[str, Any],
) -> list[dict[str, Any]]:
    _validate_document_header(annotations, ANNOTATION_SCHEMA, "records")
    _validate_document_header(reveal_map, REVEAL_SCHEMA, "records")
    _validate_document_header(bindings, BINDINGS_SCHEMA, "bindings")
    for document in (annotations, reveal_map, bindings):
        if document.get("split", "calibration") != "calibration":
            raise StageCRecoveryScoringError("评分只接受 calibration split")
    eval_sets = {document.get("eval_set") for document in (annotations, reveal_map, bindings)}
    if len(eval_sets) != 1 or not all(isinstance(value, str) and value for value in eval_sets):
        raise StageCRecoveryScoringError("annotation/reveal/bindings eval_set 不一致")

    annotation_records = annotations["records"]
    reveal_records = reveal_map["records"]
    binding_records = bindings["bindings"]
    annotation_keys = [output_key(record) for record in annotation_records]
    reveal_keys = [output_key(record) for record in reveal_records]
    binding_keys = [output_key(record) for record in binding_records]
    if len(set(annotation_keys)) != len(annotation_keys):
        raise StageCRecoveryScoringError("annotation 输出身份重复")
    if annotation_keys != reveal_keys or annotation_keys != binding_keys:
        raise StageCRecoveryScoringError("annotation/reveal/bindings 输出身份或顺序不一致")

    outputs: list[dict[str, Any]] = []
    seen_scene_ids: set[str] = set()
    for annotation, reveal, binding in zip(
        annotation_records,
        reveal_records,
        binding_records,
        strict=True,
    ):
        key = output_key(annotation)
        if annotation.get("split") != "calibration":
            raise StageCRecoveryScoringError(f"annotation split 漂移: {key}")
        scene_id = binding.get("render_scene_id")
        if not isinstance(scene_id, str) or not scene_id or scene_id in seen_scene_ids:
            raise StageCRecoveryScoringError(f"binding scene 身份无效或重复: {key}")
        seen_scene_ids.add(scene_id)
        panels = _joined_panels(annotation, reveal, binding, key)
        _validate_adjudication(annotation, key)
        final = _final_label(annotation, panels, key)
        system_selected = [panel for panel in panels if panel["status"] == "selected"]
        scene_status = binding.get("scene_status")
        if scene_status == "SUCCEEDED" and len(system_selected) != 1:
            raise StageCRecoveryScoringError(f"成功 scene 必须恰有一个 selected: {key}")
        if scene_status == "FAILED" and system_selected:
            raise StageCRecoveryScoringError(f"失败 scene 不得有 selected: {key}")
        if scene_status not in {"SUCCEEDED", "FAILED"}:
            raise StageCRecoveryScoringError(f"scene 非终态: {key}")
        outputs.append(
            {
                "key": key,
                "strata": annotation.get("strata"),
                "target_issue_group": _required_text(
                    annotation,
                    "target_issue_group",
                    key,
                ),
                "panels": panels,
                "human_final_selection": final["final_selection"],
                "system_selected_panel": (
                    system_selected[0]["panel_id"] if system_selected else "none"
                ),
                "adjudication_status": annotation["adjudication"].get("status"),
            }
        )
    return outputs


def _validate_adjudication(annotation: dict[str, Any], key: OutputKey) -> None:
    raters = annotation.get("raters")
    adjudication = annotation.get("adjudication")
    if not isinstance(raters, list) or len(raters) != 2:
        raise StageCRecoveryScoringError(f"annotation 必须包含两名评分员: {key}")
    aliases = [rater.get("rater_alias") for rater in raters if isinstance(rater, dict)]
    labels = [rater.get("label") for rater in raters if isinstance(rater, dict)]
    if (
        len(aliases) != 2
        or not all(isinstance(alias, str) and alias for alias in aliases)
        or len(set(aliases)) != 2
        or len(labels) != 2
        or not all(isinstance(label, dict) for label in labels)
        or not isinstance(adjudication, dict)
        or not isinstance(adjudication.get("final"), dict)
    ):
        raise StageCRecoveryScoringError(f"annotation 评分员或仲裁结构无效: {key}")
    status = adjudication.get("status")
    if status == "agree":
        if labels[0] != labels[1] or labels[0] != adjudication["final"]:
            raise StageCRecoveryScoringError(f"agree 标签与 final 不一致: {key}")
    elif status == "adjudicated":
        adjudicator = adjudication.get("adjudicator_alias")
        if not isinstance(adjudicator, str) or not adjudicator or adjudicator in aliases:
            raise StageCRecoveryScoringError(f"仲裁员 alias 无效: {key}")
    else:
        raise StageCRecoveryScoringError(f"annotation 未完成仲裁: {key}")


def _joined_panels(
    annotation: dict[str, Any],
    reveal: dict[str, Any],
    binding: dict[str, Any],
    key: OutputKey,
) -> list[dict[str, Any]]:
    annotation_panels = annotation.get("panels")
    reveal_panels = reveal.get("panels")
    binding_candidates = binding.get("candidates")
    if not all(
        isinstance(value, list) and 1 <= len(value) <= 3
        for value in (annotation_panels, reveal_panels, binding_candidates)
    ):
        raise StageCRecoveryScoringError(f"候选列表无效: {key}")
    annotation_ids = [panel.get("panel_id") for panel in annotation_panels]
    reveal_ids = [panel.get("panel_id") for panel in reveal_panels]
    if annotation_ids != reveal_ids or len(set(reveal_ids)) != len(reveal_ids):
        raise StageCRecoveryScoringError(f"annotation/reveal panel 集合或顺序不一致: {key}")

    binding_by_asset = {}
    for candidate in binding_candidates:
        asset_id = candidate.get("render_asset_id")
        if not isinstance(asset_id, str) or not asset_id or asset_id in binding_by_asset:
            raise StageCRecoveryScoringError(f"binding candidate 身份无效或重复: {key}")
        binding_by_asset[asset_id] = candidate
    reveal_assets = {panel.get("render_asset_id") for panel in reveal_panels}
    if set(binding_by_asset) != reveal_assets:
        raise StageCRecoveryScoringError(f"binding/reveal candidate 集合不一致: {key}")

    final = annotation.get("adjudication")
    if not isinstance(final, dict) or final.get("status") not in {"agree", "adjudicated"}:
        raise StageCRecoveryScoringError(f"annotation 未完成仲裁: {key}")
    label = final.get("final")
    if not isinstance(label, dict):
        raise StageCRecoveryScoringError(f"annotation 缺少 final label: {key}")
    label_panels = label.get("panels")
    if not isinstance(label_panels, list):
        raise StageCRecoveryScoringError(f"annotation final panels 无效: {key}")
    labels_by_id = {panel.get("panel_id"): panel for panel in label_panels}
    if list(labels_by_id) != annotation_ids:
        raise StageCRecoveryScoringError(f"annotation final panel 身份或顺序漂移: {key}")

    joined: list[dict[str, Any]] = []
    for panel in reveal_panels:
        panel_id = panel.get("panel_id")
        asset_id = panel.get("render_asset_id")
        action = panel.get("action")
        status = panel.get("status")
        variant = panel.get("variant")
        if action not in ALLOWED_ACTIONS or status not in {"candidate", "selected", "rejected"}:
            raise StageCRecoveryScoringError(f"reveal action/status 无效: {key}")
        candidate = binding_by_asset[asset_id]
        if candidate.get("status") != status or candidate.get("variant") != variant:
            raise StageCRecoveryScoringError(f"binding/reveal candidate 身份漂移: {key}")
        panel_label = labels_by_id[panel_id]
        for field in (
            "deliverable",
            "target_issue_improved",
            "protected_region_drift",
        ):
            if panel_label.get(field) not in {True, False, None}:
                raise StageCRecoveryScoringError(f"annotation final {field} 无效: {key}")
        joined.append(
            {
                "panel_id": panel_id,
                "action": action,
                "status": status,
                "variant": variant,
                "label": {
                    "deliverable": panel_label.get("deliverable"),
                    "target_issue_improved": panel_label.get("target_issue_improved"),
                    "protected_region_drift": panel_label.get("protected_region_drift"),
                },
            }
        )
    return joined


def _final_label(
    annotation: dict[str, Any],
    panels: list[dict[str, Any]],
    key: OutputKey,
) -> dict[str, Any]:
    final = annotation["adjudication"]["final"]
    selection = final.get("final_selection")
    allowed = {panel["panel_id"] for panel in panels} | {"none", "unknown"}
    if selection not in allowed:
        raise StageCRecoveryScoringError(f"annotation final_selection 无效: {key}")
    return final


def _action_metrics(panels: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "candidate_count": len(panels),
        "system_selected_count": sum(panel["status"] == "selected" for panel in panels),
        "deliverable_rate": _binary_rate(
            [panel["label"]["deliverable"] for panel in panels],
            side="lower",
        ),
        "target_issue_improved_rate": _binary_rate(
            [panel["label"]["target_issue_improved"] for panel in panels],
            side="lower",
        ),
        "protected_region_drift_rate": _binary_rate(
            [panel["label"]["protected_region_drift"] for panel in panels],
            side="upper",
        ),
    }


def _paired_action_metrics(outputs: list[dict[str, Any]]) -> dict[str, Any]:
    by_alternative: dict[str, list[tuple[dict[str, Any], dict[str, Any], str]]] = defaultdict(
        list
    )
    for output in outputs:
        primary = next(
            (panel for panel in output["panels"] if panel["action"] == "PRIMARY"),
            None,
        )
        if primary is None:
            raise StageCRecoveryScoringError(f"输出缺少 PRIMARY: {output['key']}")
        alternatives = [panel for panel in output["panels"] if panel["action"] != "PRIMARY"]
        if len(alternatives) > 1:
            raise StageCRecoveryScoringError(f"v1 输出包含多个恢复候选: {output['key']}")
        if alternatives:
            alternative = alternatives[0]
            by_alternative[alternative["action"]].append(
                (primary, alternative, output["human_final_selection"])
            )

    result: dict[str, Any] = {}
    for action, pairs in sorted(by_alternative.items()):
        deliverable_known = [
            (primary["label"]["deliverable"], alternative["label"]["deliverable"])
            for primary, alternative, _ in pairs
            if primary["label"]["deliverable"] is not None
            and alternative["label"]["deliverable"] is not None
        ]
        improvement_known = [
            (
                primary["label"]["target_issue_improved"],
                alternative["label"]["target_issue_improved"],
            )
            for primary, alternative, _ in pairs
            if primary["label"]["target_issue_improved"] is not None
            and alternative["label"]["target_issue_improved"] is not None
        ]
        known_selections = [
            (primary, alternative, selection)
            for primary, alternative, selection in pairs
            if selection not in {"none", "unknown"}
        ]
        result[action] = {
            "pair_count": len(pairs),
            "deliverability_gain_rate": _count_rate(
                sum(not primary and alternative for primary, alternative in deliverable_known),
                len(deliverable_known),
                unknown=len(pairs) - len(deliverable_known),
                side="lower",
            ),
            "deliverability_regression_rate": _count_rate(
                sum(primary and not alternative for primary, alternative in deliverable_known),
                len(deliverable_known),
                unknown=len(pairs) - len(deliverable_known),
                side="upper",
            ),
            "target_improvement_gain_rate": _count_rate(
                sum(not primary and alternative for primary, alternative in improvement_known),
                len(improvement_known),
                unknown=len(pairs) - len(improvement_known),
                side="lower",
            ),
            "protected_region_drift_rate": _binary_rate(
                [alternative["label"]["protected_region_drift"] for _, alternative, _ in pairs],
                side="upper",
            ),
            "human_preference_rate": _count_rate(
                sum(
                    selection == alternative["panel_id"]
                    for _, alternative, selection in known_selections
                ),
                len(known_selections),
                unknown=len(pairs) - len(known_selections),
                side="lower",
            ),
        }
    return result


def _selection_metrics(outputs: list[dict[str, Any]]) -> dict[str, Any]:
    known = [
        output for output in outputs if output["human_final_selection"] != "unknown"
    ]
    false_accept_known = []
    false_fail_known = []
    human_action_counts: Counter[str] = Counter()
    for output in outputs:
        selection = output["human_final_selection"]
        if selection in {"none", "unknown"}:
            human_action_counts[selection] += 1
        else:
            selected_panel = next(
                panel for panel in output["panels"] if panel["panel_id"] == selection
            )
            human_action_counts[selected_panel["action"]] += 1
        system_selection = output["system_selected_panel"]
        if system_selection != "none":
            panel = next(
                panel for panel in output["panels"] if panel["panel_id"] == system_selection
            )
            if panel["label"]["deliverable"] is not None:
                false_accept_known.append(panel["label"]["deliverable"] is False)
        elif selection != "unknown":
            false_fail_known.append(selection != "none")

    return {
        "system_selection_match_rate": _count_rate(
            sum(
                output["system_selected_panel"] == output["human_final_selection"]
                for output in known
            ),
            len(known),
            unknown=len(outputs) - len(known),
            side="lower",
        ),
        "false_accept_rate": _count_rate(
            sum(false_accept_known),
            len(false_accept_known),
            unknown=sum(output["system_selected_panel"] != "none" for output in outputs)
            - len(false_accept_known),
            side="upper",
        ),
        "false_failure_rate": _count_rate(
            sum(false_fail_known),
            len(false_fail_known),
            unknown=sum(output["system_selected_panel"] == "none" for output in outputs)
            - len(false_fail_known),
            side="upper",
        ),
        "system_no_result_rate": _count_rate(
            sum(output["system_selected_panel"] == "none" for output in outputs),
            len(outputs),
            unknown=0,
            side="upper",
        ),
        "human_no_result_rate": _count_rate(
            sum(output["human_final_selection"] == "none" for output in known),
            len(known),
            unknown=len(outputs) - len(known),
            side="upper",
        ),
        "human_final_selection_by_action": dict(sorted(human_action_counts.items())),
    }


def _group_metrics(outputs: list[dict[str, Any]]) -> dict[str, Any]:
    known = [
        output for output in outputs if output["human_final_selection"] != "unknown"
    ]
    return {
        "output_count": len(outputs),
        "panel_count": sum(len(output["panels"]) for output in outputs),
        "system_selection_match_rate": _count_rate(
            sum(
                output["system_selected_panel"] == output["human_final_selection"]
                for output in known
            ),
            len(known),
            unknown=len(outputs) - len(known),
            side="lower",
        ),
        "human_no_result_count": sum(
            output["human_final_selection"] == "none" for output in outputs
        ),
    }


def _operational_metrics(
    *,
    attempts: list[dict[str, Any]],
    expected_keys: set[OutputKey],
    provenance: dict[OutputKey, dict[str, Any]],
) -> dict[str, Any]:
    if not attempts:
        raise StageCRecoveryScoringError("attempt 证据为空")
    by_key: dict[OutputKey, list[dict[str, Any]]] = defaultdict(list)
    by_bucket: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for attempt in attempts:
        key = attempt.get("key")
        if not isinstance(key, tuple) or len(key) != 3 or key not in expected_keys:
            raise StageCRecoveryScoringError("attempt 输出身份无效或越界")
        attempt_type = attempt.get("attempt_type")
        action = attempt.get("action")
        status = attempt.get("status")
        duration_ms = attempt.get("duration_ms")
        if attempt_type not in {"generation", "quality_vlm"}:
            raise StageCRecoveryScoringError(f"attempt_type 无效: {key}")
        if action not in ALLOWED_ACTIONS:
            raise StageCRecoveryScoringError(f"attempt action 无效: {key}")
        if status not in TERMINAL_ATTEMPT_STATUSES:
            raise StageCRecoveryScoringError(f"attempt 非终态: {key}")
        if not isinstance(duration_ms, int) or duration_ms < 0:
            raise StageCRecoveryScoringError(f"attempt duration 无效: {key}")
        by_key[key].append(attempt)
        by_bucket[f"{attempt_type}:{action}"].append(attempt)
    if set(by_key) != expected_keys:
        raise StageCRecoveryScoringError("attempt 与 calibration 输出身份集合不一致")

    bucket_summary = {
        name: _attempt_bucket(rows) for name, rows in sorted(by_bucket.items())
    }
    scene_durations = sorted(
        float(sum(attempt["duration_ms"] for attempt in rows))
        for rows in by_key.values()
    )
    known_costs = [
        cost for attempt in attempts if (cost := _attempt_cost(attempt)) is not None
    ]
    output_known_costs = []
    for rows in by_key.values():
        costs = [_attempt_cost(attempt) for attempt in rows]
        if all(cost is not None for cost in costs):
            output_known_costs.append(sum(cost for cost in costs if cost is not None))
    currencies = {
        price.get("currency")
        for attempt in attempts
        if isinstance((price := attempt.get("unit_price_snapshot_json")), dict)
        and price.get("currency")
    }
    if len(currencies) > 1:
        raise StageCRecoveryScoringError(f"attempt 价格币种不一致: {sorted(currencies)}")

    duplicate_metrics = _duplicate_paid_calls(attempts)
    selected_rows = [value for value in provenance.values() if value.get("selected")]
    complete_selected = sum(value.get("complete") is True for value in selected_rows)
    missing_categories: Counter[str] = Counter()
    for value in selected_rows:
        for category in value.get("missing_categories") or []:
            missing_categories[str(category)] += 1

    return {
        "attempt_count": len(attempts),
        "by_type_and_action": bucket_summary,
        "output_latency_ms": {
            "p50": round(_percentile(scene_durations, 50), 3),
            "p95": round(_percentile(scene_durations, 95), 3),
            "max": round(max(scene_durations), 3),
        },
        "cost": {
            "currency": next(iter(currencies), None),
            "known_total": round(sum(known_costs), 8),
            "known_attempts": len(known_costs),
            "unknown_cost_attempts": len(attempts) - len(known_costs),
            "fully_costed_outputs": len(output_known_costs),
            "mean_per_fully_costed_output": (
                round(sum(output_known_costs) / len(output_known_costs), 8)
                if output_known_costs
                else None
            ),
        },
        "duplicate_paid_calls": duplicate_metrics,
        "selected_provenance": {
            "selected_output_count": len(selected_rows),
            "complete": _count_rate(
                complete_selected,
                len(selected_rows),
                unknown=0,
                side="lower",
            ),
            "missing_category_counts": dict(sorted(missing_categories.items())),
        },
    }


def _attempt_bucket(attempts: list[dict[str, Any]]) -> dict[str, Any]:
    durations = sorted(float(attempt["duration_ms"]) for attempt in attempts)
    costs = [cost for attempt in attempts if (cost := _attempt_cost(attempt)) is not None]
    return {
        "attempt_count": len(attempts),
        "status_counts": dict(sorted(Counter(attempt["status"] for attempt in attempts).items())),
        "p50_duration_ms": round(_percentile(durations, 50), 3),
        "p95_duration_ms": round(_percentile(durations, 95), 3),
        "known_total_cost": round(sum(costs), 8),
        "known_cost_attempts": len(costs),
        "unknown_cost_attempts": len(attempts) - len(costs),
    }


def _duplicate_paid_calls(attempts: list[dict[str, Any]]) -> dict[str, Any]:
    groups: dict[tuple[OutputKey, str, str], list[dict[str, Any]]] = defaultdict(list)
    for attempt in attempts:
        groups[(attempt["key"], attempt["action"], attempt["input_hash"])].append(attempt)
    unexpected = 0
    allowed_invalid_retries = 0
    paid_after_success = 0
    for rows in groups.values():
        ordered = sorted(rows, key=lambda row: row["attempt_no"])
        if ordered[0]["attempt_type"] == "quality_vlm":
            allowed = 1
            if (
                ordered[0]["status"] == "FAILED"
                and ordered[0].get("error_code") == "quality_vlm_response_invalid"
            ):
                allowed = 2
                if len(ordered) >= 2:
                    allowed_invalid_retries += 1
        else:
            allowed = 1
        unexpected += sum(
            bool(row.get("provider_receipt")) for row in ordered[allowed:]
        )
        succeeded = False
        for row in ordered:
            if succeeded and row.get("provider_receipt"):
                paid_after_success += 1
            succeeded = succeeded or row["status"] == "SUCCEEDED"
    return {
        "unexpected_count": unexpected,
        "allowed_quality_invalid_retry_count": allowed_invalid_retries,
        "paid_after_success_count": paid_after_success,
    }


def _attempt_cost(attempt: dict[str, Any]) -> float | None:
    usage = attempt.get("usage_json")
    price = attempt.get("unit_price_snapshot_json")
    if not isinstance(usage, dict) or not isinstance(price, dict):
        return None
    if "per_image" in price:
        count = usage.get("image_count", 1)
        try:
            return float(price["per_image"]) * float(count)
        except (TypeError, ValueError):
            return None
    if "per_input_token" in price or "per_output_token" in price:
        input_tokens = usage.get("input_tokens", usage.get("prompt_tokens"))
        output_tokens = usage.get("output_tokens", usage.get("completion_tokens"))
        if input_tokens is None or output_tokens is None:
            return None
        try:
            return float(price.get("per_input_token", 0)) * float(input_tokens) + float(
                price.get("per_output_token", 0)
            ) * float(output_tokens)
        except (TypeError, ValueError):
            return None
    return None


def _binary_rate(values: list[bool | None], *, side: str) -> dict[str, Any]:
    known = [value for value in values if value is not None]
    return _count_rate(
        sum(value is True for value in known),
        len(known),
        unknown=len(values) - len(known),
        side=side,
    )


def _count_rate(
    numerator: int,
    denominator: int,
    *,
    unknown: int,
    side: str,
) -> dict[str, Any]:
    result = proportion_estimate(numerator, denominator, side=side).to_dict()
    result["unknown_count"] = unknown
    return result


def _rate_point_estimate(value: object, label: str) -> float | None:
    if not isinstance(value, dict):
        raise StageCRecoveryScoringError(f"{label} 无效")
    numerator = _required_non_negative_int(value.get("numerator"), f"{label}.numerator")
    denominator = _required_non_negative_int(value.get("denominator"), f"{label}.denominator")
    if numerator > denominator:
        raise StageCRecoveryScoringError(f"{label} numerator 超过 denominator")
    if denominator == 0:
        return None
    return numerator / denominator


def _required_rate_point_estimate(value: object, label: str) -> float:
    estimate = _rate_point_estimate(value, label)
    if estimate is None:
        raise StageCRecoveryScoringError(f"{label} denominator 不能为空")
    return estimate


def _required_non_negative_int(
    value: object,
    label: str,
    *,
    positive: bool = False,
) -> int:
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or value < (1 if positive else 0)
    ):
        raise StageCRecoveryScoringError(f"{label} 必须是有效整数")
    return value


def _required_number(value: object, label: str) -> float:
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(value)
        or value < 0
    ):
        raise StageCRecoveryScoringError(f"{label} 必须是非负有限数")
    return float(value)


def _validate_sha256(value: object, label: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise StageCRecoveryScoringError(f"{label} SHA-256 无效")
    return value


def _validate_admission_profile(profile: dict[str, Any]) -> None:
    required_top_level = {
        "schema_version",
        "profile_name",
        "release",
        "sample_boundary",
        "thresholds",
        "cost_envelope",
        "recovery_actions",
        "public_production_thresholds",
        "holdout_freeze",
    }
    if (
        not isinstance(profile, dict)
        or profile.get("schema_version") != ADMISSION_PROFILE_SCHEMA
        or profile.get("profile_name") != "d6c-controlled-manual-review-v1"
        or set(profile) != required_top_level
    ):
        raise StageCRecoveryScoringError("admission profile 顶层身份无效")
    release = profile.get("release")
    sample = profile.get("sample_boundary")
    thresholds = profile.get("thresholds")
    envelope = profile.get("cost_envelope")
    recovery = profile.get("recovery_actions")
    public = profile.get("public_production_thresholds")
    holdout = profile.get("holdout_freeze")
    if not all(
        isinstance(value, dict)
        for value in (
            release,
            sample,
            thresholds,
            envelope,
            recovery,
            public,
            holdout,
        )
    ):
        raise StageCRecoveryScoringError("admission profile 区块不完整")
    if (
        release.get("tier") != "controlled_manual_review"
        or release.get("tenant_scope") != "dedicated_internal_only"
        or release.get("automatic_user_delivery_enabled") is not False
        or release.get("manual_review_required") is not True
        or release.get("manual_review_rate") != 1.0
        or release.get("statistical_claim_scope")
        != "controlled_operational_evidence_only"
    ):
        raise StageCRecoveryScoringError("admission profile release 边界无效")
    if (
        sample.get("eval_set") != "stage-c-recovery-execute-v1"
        or sample.get("case_count") != 18
        or sample.get("output_count") != 54
        or sample.get("calibration_output_count") != 39
        or sample.get("holdout_output_count") != 15
        or sample.get("public_production_minimum_case_count") != 100
        or sample.get("public_production_minimum_output_count") != 300
        or sample.get("proves_public_98_99_thresholds") is not False
    ):
        raise StageCRecoveryScoringError("admission profile sample boundary 无效")
    required_thresholds = {
        "human_deliverable_rate_min",
        "human_no_result_rate_max",
        "output_latency_p95_ms_max",
        "mean_cost_per_fully_costed_output_cny_max",
        "unknown_human_label_count_max",
        "unknown_human_selection_count_max",
        "unknown_cost_attempt_count_max",
        "unexpected_duplicate_paid_call_count_max",
        "paid_after_success_count_max",
        "selected_provenance_complete_rate_min",
        "required_problem_group_coverage_rate_min",
        "local_repair_candidate_count_min",
        "local_repair_deliverable_rate_min",
        "local_repair_target_improvement_rate_min",
        "local_repair_protected_region_drift_rate_max",
    }
    if set(thresholds) != required_thresholds:
        raise StageCRecoveryScoringError("admission profile thresholds 字段无效")
    for name, value in thresholds.items():
        _required_number(value, f"admission profile thresholds.{name}")
    if (
        envelope.get("currency") != "CNY"
        or envelope.get("constitutes_external_call_authorization") is not False
    ):
        raise StageCRecoveryScoringError("admission profile cost envelope 无效")
    _required_number(
        envelope.get("calibration_supplier_cost_cny_max"),
        "calibration_supplier_cost_cny_max",
    )
    _required_number(
        envelope.get("holdout_supplier_cost_cny_max"),
        "holdout_supplier_cost_cny_max",
    )
    if (
        recovery.get("local_bbox_repair_enabled") is not True
        or recovery.get("global_regeneration_enabled") is not False
        or recovery.get("backup_model_enabled") is not False
        or recovery.get("max_total_generation_calls_per_output") != 2
    ):
        raise StageCRecoveryScoringError("admission profile recovery actions 无效")
    expected_public_thresholds = {
        "status": "UNPROVEN_NOT_WAIVED",
        "final_technical_success_rate_min": 0.98,
        "severe_structure_error_rate_max": 0.01,
        "space_type_accuracy_rate_min": 0.98,
        "visible_opening_pass_rate_min": 0.95,
        "core_furniture_pass_rate_min": 0.95,
        "local_repair_protection_rate_min": 0.99,
        "quality_false_negative_rate_max": 0.02,
        "quality_false_positive_rate_max": 0.05,
        "confidence": 0.95,
        "confidence_side": "one_sided",
    }
    if public != expected_public_thresholds:
        raise StageCRecoveryScoringError("公开生产门槛不得被受控 profile 降级")
    if (
        holdout.get("required_summary_schema_version") != SUMMARY_SCHEMA_V2
        or holdout.get("required_calibration_verdict") != READY_FOR_HOLDOUT
        or holdout.get("distinct_approver_count") != 2
    ):
        raise StageCRecoveryScoringError("admission profile holdout freeze 无效")


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        raise StageCRecoveryScoringError("percentile 输入不能为空")
    rank = percentile / 100 * (len(values) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return values[low]
    return values[low] + (values[high] - values[low]) * (rank - low)


def _validate_document_header(
    document: dict[str, Any],
    schema_version: str,
    collection: str,
) -> None:
    if not isinstance(document, dict) or document.get("schema_version") != schema_version:
        raise StageCRecoveryScoringError(f"{schema_version} 文档版本无效")
    if not isinstance(document.get(collection), list) or not document[collection]:
        raise StageCRecoveryScoringError(f"{schema_version} 的 {collection} 不能为空")


def _validate_frozen_hashes(hashes: dict[str, str]) -> None:
    required = {
        "annotations_sha256",
        "reveal_map_sha256",
        "bindings_sha256",
        "manifest_sha256",
    }
    if set(hashes) != required:
        raise StageCRecoveryScoringError("冻结输入 hash 字段集合不一致")
    if not all(
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
        for value in hashes.values()
    ):
        raise StageCRecoveryScoringError("冻结输入 SHA-256 无效")


def _required_groups(groups: list[str]) -> list[str]:
    if not groups or not all(isinstance(group, str) and group for group in groups):
        raise StageCRecoveryScoringError("required_problem_groups 无效")
    if len(set(groups)) != len(groups):
        raise StageCRecoveryScoringError("required_problem_groups 重复")
    return list(groups)


def _required_text(document: dict[str, Any], field: str, key: OutputKey) -> str:
    value = document.get(field)
    if not isinstance(value, str) or not value:
        raise StageCRecoveryScoringError(f"{field} 无效: {key}")
    return value
