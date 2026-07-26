"""阶段 C C9：决策层恢复评测脚本测试（设计 §16.2、§16.3）。

钉住工程门槛：decision hash 稳定、禁止动作误执行为 0、超预算付费决策为 0、
决策矩阵对 manifest 标注的问题组全部命中合法 action。
"""

from __future__ import annotations

from pathlib import Path

from app.domains.rendering.recovery_planner import plan_recovery
from scripts.run_stage_c_recovery_eval import (
    _execute_policy,
    _planning_for,
    evaluate_decision_matrix,
)

MANIFEST = (
    Path(__file__).resolve().parent.parent.parent
    / "eval" / "manifests" / "stage-c-recovery-v1.json"
)


def test_decision_matrix_meets_engineering_gates() -> None:
    results = evaluate_decision_matrix(MANIFEST)
    assert results["decision_hash_stable"] is True
    assert results["forbidden_action_executions"] == 0
    assert results["over_budget_paid_decisions"] == 0
    accuracy = results["action_accuracy"]
    assert accuracy["correct"] == accuracy["total"]
    assert accuracy["mismatches"] == []


def test_manifest_covers_all_issue_groups() -> None:
    import json

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    groups = {case["recovery_labels"]["issue_group"] for case in manifest["cases"]}
    # 设计 §16.1 要求的问题组（决策层可表达子集）。
    assert "quality_structure_furniture_missing" in groups
    assert "quality_structure_furniture_position_drift" in groups
    assert "quality_wireframe_leak_local" in groups
    assert "quality_structure_room_type_mismatch" in groups
    assert "quality_structure_camera_composition_drift" in groups
    assert "quality_structure_opening_missing" in groups
    assert "quality_technical_blank" in groups
    assert "quality_vlm_timeout" in groups


def test_q3_unknown_never_repairs_across_manifest() -> None:
    import json

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    policy = _execute_policy()
    for case in manifest["cases"]:
        planning = _planning_for(case)
        if planning.q3_state == "UNKNOWN":
            decision = plan_recovery(policy, planning)
            assert decision.action != "LOCAL_BBOX_REPAIR"
