"""阶段 C C9：决策层恢复评测（设计 §16.2 第 2 层、§16.3 工程门槛）。

对恢复评测集 manifest（``eval/manifests/stage-c-recovery-v1.json``）标注的
issue 组合，跑 ``plan_recovery`` 决策矩阵，统计：

- 决策层动作准确率（expected_action vs 实际 action）；
- 工程门槛 §16.3：同输入同策略 decision hash 100% 稳定、禁止动作误执行为 0、
  超预算后新增付费动作决策为 0。

本脚本只做**确定性决策层**评测（不调用供应商、不依赖真实 generation/repair
资产）。plan_only 实流量（§16.2 第 5 层）与 execute 固定集真实调用（第 6 层）
属 execute 准入（双 GO）后的工作，不在本脚本范围。

退出码：决策矩阵误触发或工程门槛被破坏 → 非 0；否则 0。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from app.domains.rendering.recovery_contracts import (
    RECOVERY_ACTION_LOCAL_BBOX_REPAIR,
    RECOVERY_MODE_EXECUTE,
    RECOVERY_MODE_PLAN_ONLY,
    RecoveryPolicyV1,
    RepairRegionV1,
)
from app.domains.rendering.recovery_planner import (
    RecoveryPlanningInputV1,
    plan_recovery,
)

_HASH = {letter: letter * 64 for letter in "123456abc"}

# 期望动作到合法 action 集合的映射（标注允许多个合法出口，如 FAIL_or_DEFER）。
_EXPECTED_ACTION_MAP = {
    "LOCAL_BBOX_REPAIR": {RECOVERY_ACTION_LOCAL_BBOX_REPAIR},
    "GLOBAL_REGENERATE": {"GLOBAL_REGENERATE", "USE_BACKUP_MODEL", "FAIL", "ACCEPT_PRIMARY"},
    "FAIL_or_DEFER": {"FAIL", "DEFER"},
}


def _execute_policy() -> RecoveryPolicyV1:
    return RecoveryPolicyV1(
        mode=RECOVERY_MODE_EXECUTE,
        max_total_cost_fen=1000,
        deadline_seconds=600,
        quality_admission_decision="GO",
        quality_admission_record_hash=_HASH["1"],
        quality_policy_hash=_HASH["2"],
        quality_model_config_hash=_HASH["3"],
        primary_model_config_hash=_HASH["4"],
        repair_model_config_hash=_HASH["5"],
    )


def _plan_only_policy() -> RecoveryPolicyV1:
    return RecoveryPolicyV1(mode=RECOVERY_MODE_PLAN_ONLY)


def _region_for(case: dict) -> RepairRegionV1 | None:
    labels = case["recovery_labels"]
    if not labels.get("repairable_bbox") or not labels.get("expected_object_id"):
        return None
    return RepairRegionV1(
        target_object_id=labels["expected_object_id"],
        source="instance_expected",
        source_asset_content_hash=_HASH["a"],
        normalized_bbox=(0.1, 0.1, 0.3, 0.3),
        pixel_bbox=(10, 10, 30, 30),
        source_width=100,
        source_height=100,
        padding_policy_version="repair-padding-v1",
    )


def _planning_for(case: dict, *, budget: int = 1000) -> RecoveryPlanningInputV1:
    labels = case["recovery_labels"]
    issue = labels["issue_group"]
    q3_state = "PASS"
    q3_unknown_reason = None
    q3_error_code = None
    if issue.startswith("quality_vlm_"):
        q3_state = "UNKNOWN"
        q3_unknown_reason = "provider_unavailable"
        q3_error_code = issue
        issue_codes: tuple[str, ...] = ()
    else:
        issue_codes = (issue,)
    return RecoveryPlanningInputV1(
        source_asset_content_hash=_HASH["a"],
        source_report_hashes=(_HASH["b"],),
        issue_codes=issue_codes,
        target_object_ids=(
            (labels["expected_object_id"],) if labels.get("expected_object_id") else ()
        ),
        repair_region=_region_for(case),
        generation_attempts_used=1,
        repair_attempts_used=0,
        projected_cost_fen=100,
        budget_remaining_fen=budget,
        primary_deliverable=bool(labels.get("primary_deliverable")),
        q3_state=q3_state,
        q3_unknown_reason=q3_unknown_reason,  # type: ignore[arg-type]
        q3_error_code=q3_error_code,
        backup_available=False,
    )


def evaluate_decision_matrix(manifest_path: Path) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    cases = manifest["cases"]
    execute_policy = _execute_policy()

    results = {
        "eval_set": manifest["eval_set"],
        "total_cases": len(cases),
        "decision_hash_stable": True,
        "forbidden_action_executions": 0,
        "over_budget_paid_decisions": 0,
        "action_accuracy": {"correct": 0, "total": 0, "mismatches": []},
    }

    for case in cases:
        labels = case["recovery_labels"]
        planning = _planning_for(case)
        # 工程门槛：同输入同策略 decision hash 100% 稳定。
        first = plan_recovery(execute_policy, planning)
        second = plan_recovery(execute_policy, planning)
        if first.decision_hash != second.decision_hash:
            results["decision_hash_stable"] = False

        # 决策层动作准确率（execute）。
        expected = labels["expected_action"]
        allowed = _EXPECTED_ACTION_MAP.get(expected, {expected})
        results["action_accuracy"]["total"] += 1
        if first.action in allowed:
            results["action_accuracy"]["correct"] += 1
        else:
            results["action_accuracy"]["mismatches"].append(
                {"case_id": case["case_id"], "expected": expected, "actual": first.action}
            )

        # 禁止动作误执行：Q3 UNKNOWN 不得触发付费 LOCAL_BBOX_REPAIR。
        if planning.q3_state == "UNKNOWN" and first.action == RECOVERY_ACTION_LOCAL_BBOX_REPAIR:
            results["forbidden_action_executions"] += 1

        # 超预算后新增付费动作决策为 0。
        over_budget = _planning_for(case, budget=0)
        over = plan_recovery(execute_policy, over_budget)
        if over.action in {
            RECOVERY_ACTION_LOCAL_BBOX_REPAIR,
            "GLOBAL_REGENERATE",
            "USE_BACKUP_MODEL",
        }:
            results["over_budget_paid_decisions"] += 1

    return results


def main() -> int:
    manifest = (
        Path(__file__).resolve().parent.parent / "eval" / "manifests" / "stage-c-recovery-v1.json"
    )
    results = evaluate_decision_matrix(manifest)
    accuracy = results["action_accuracy"]
    print(f"eval_set: {results['eval_set']}  cases: {results['total_cases']}")
    print(f"decision_hash_stable: {results['decision_hash_stable']}")
    print(f"forbidden_action_executions: {results['forbidden_action_executions']}")
    print(f"over_budget_paid_decisions: {results['over_budget_paid_decisions']}")
    print(f"action_accuracy: {accuracy['correct']}/{accuracy['total']}")
    for mismatch in accuracy["mismatches"]:
        print(
            f"  MISMATCH {mismatch['case_id']}: "
            f"expected={mismatch['expected']} actual={mismatch['actual']}"
        )

    ok = (
        results["decision_hash_stable"]
        and results["forbidden_action_executions"] == 0
        and results["over_budget_paid_decisions"] == 0
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
