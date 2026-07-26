"""Q3 结构语义质量生产准入评估器（阶段 B2.7 / 上位设计 §17.3）。

把 holdout 统计（``q3_eval.summarize_q3_evaluation`` 的输出）逐项对照 §17.3
生产准入门槛，给出 `GO | EXTEND | NO_GO` 决策与准入记录草稿。这是 B2 正式
人工准入的**可执行判定环**：已有标注表生成/仲裁、离线校准统计、Wilson 区间、
calibration/holdout 边界校验，本脚本把它们收敛为一条准入结论。

判定纪律（与设计/准入记录逐条一致）：
- 逐项报告分子、分母与单侧 95% Wilson 置信区间；区间界（不是点估计）对门槛；
- 样本量不足 → ``INSUFFICIENT_SAMPLE``，绝不把点估计包装为准入结论；
- 人工真值缺失或指标不可计算 → 该项记「不可判定」，不可判定不等于达标；
- 任一结构指标未达标或不可判定 → 结论不得为 ``GO``（EXTEND 或 NO_GO）；
- 不得用美观度均值抵消结构指标；
- P95 时延与单图成本须有运营确认预算才能判定，否则记「不可判定」。

本脚本只读统计 JSON 与门槛配置，不调用供应商、不访问数据库。

用法：
    uv run python scripts/q3_admission.py \
      --holdout-summary runs/q3/holdout-summary.json \
      --gates eval/annotations/q3-admission-gates-v1.json \
      --decision-out runs/q3/admission-decision.json \
      --record-out docs/superpowers/plans/YYYY-MM-DD-ai-render-400-q3-admission-record.md
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.eval_lib import INSUFFICIENT_SAMPLE  # noqa: E402

#: §17.3 结构指标键 → holdout 统计中的字段路径。each 是 (统计字段, 门槛键)。
#: 「≥ 门槛」类指标取 Wilson lower 界比较；「< 上限」类取 upper 界。
_STRUCT_GATE_MAP = {
    "room_type_accuracy_min": ("room_type_match", "recall"),
    "visible_opening_pass_min": ("opening_position_match", "recall"),
    "core_furniture_pass_min": ("furniture_position_match", "recall"),
    "severe_structure_error_max": ("severe_structure_drift", "precision"),
}

#: 决策纪律：任一结构指标 fail/indeterminate → 整体不得 GO。
_DECISION_GO = "GO"
_DECISION_EXTEND = "EXTEND"
_DECISION_NO_GO = "NO_GO"


class Q3AdmissionError(ValueError):
    """准入输入（统计/门槛配置）不合法。"""


@dataclass(frozen=True)
class GateVerdict:
    """单项门槛判定。"""

    gate: str
    metric: str
    status: str  # pass | fail | indeterminate
    numerator: int | None
    denominator: int | None
    estimate: float | None
    ci_bound: float | None
    threshold: float | None
    note: str


def _metric_ci(field_stat: dict[str, Any], side: str) -> dict[str, Any]:
    """从字段统计的 precision/recall 提取计数与区间界。"""
    metric = field_stat.get(side)
    if not isinstance(metric, dict):
        return {"status": "indeterminate", "note": f"缺少 {side} 统计"}
    estimate = metric.get("estimate")
    ci_bound = metric.get("ci_bound")
    if estimate == INSUFFICIENT_SAMPLE or ci_bound == INSUFFICIENT_SAMPLE:
        return {
            "status": "indeterminate",
            "numerator": metric.get("numerator"),
            "denominator": metric.get("denominator"),
            "note": INSUFFICIENT_SAMPLE,
        }
    return {
        "status": "ok",
        "numerator": metric.get("numerator"),
        "denominator": metric.get("denominator"),
        "estimate": metric.get("estimate"),
        "ci_bound": ci_bound,
    }


def evaluate_q3_admission(
    holdout_summary: dict[str, Any], gates: dict[str, Any]
) -> dict[str, Any]:
    """逐项对照 §17.3 门槛，返回准入决策文档。"""
    if not isinstance(holdout_summary.get("fields"), dict):
        raise Q3AdmissionError("holdout 统计缺少 fields")
    thresholds = gates.get("thresholds")
    if not isinstance(thresholds, dict):
        raise Q3AdmissionError("门槛配置缺少 thresholds")

    fields = holdout_summary["fields"]
    verdicts: list[GateVerdict] = []

    # 结构指标：「≥ 门槛」取 recall.lower 界；「错误率 < 上限」取 precision.upper 界。
    for gate_key, (field, side) in _STRUCT_GATE_MAP.items():
        threshold = thresholds.get(gate_key)
        field_stat = fields.get(field)
        if field_stat is None:
            verdicts.append(
                GateVerdict(gate_key, field, "indeterminate", None, None, None, None,
                            threshold, f"holdout 未报告字段 {field}")
            )
            continue
        ci = _metric_ci(field_stat, side)
        if ci["status"] != "ok":
            verdicts.append(
                GateVerdict(gate_key, field, "indeterminate", ci.get("numerator"),
                            ci.get("denominator"), None, None, threshold, ci["note"])
            )
            continue
        bound = ci["ci_bound"]
        if gate_key.endswith("_max"):
            passed = bound is not None and bound < threshold
        else:
            passed = bound is not None and bound >= threshold
        verdicts.append(
            GateVerdict(gate_key, field, "pass" if passed else "fail",
                        ci["numerator"], ci["denominator"], ci["estimate"], bound,
                        threshold, "")
        )

    # P95 时延与成本：须有运营确认预算才能判定。
    budget = gates.get("operational_budget")
    if isinstance(budget, dict) and budget.get("confirmed"):
        latency = holdout_summary.get("latency_ms", {})
        cost = holdout_summary.get("unit_cost", {})
        p95 = latency.get("p95")
        unit = cost.get("mean")
        latency_ok = p95 is not None and p95 <= budget.get("p95_latency_ms", float("inf"))
        cost_ok = unit is not None and unit <= budget.get("max_unit_cost", float("inf"))
        verdicts.append(
            GateVerdict("operational_budget", "p95_latency_and_unit_cost",
                        "pass" if (latency_ok and cost_ok) else "fail",
                        None, None, None, p95, budget.get("p95_latency_ms"), "")
        )
    else:
        verdicts.append(
            GateVerdict("operational_budget", "p95_latency_and_unit_cost",
                        "indeterminate", None, None, None, None, None,
                        "P95 时延与成本预算未经运营确认")
        )

    structural = [v for v in verdicts if v.gate != "operational_budget"]
    any_fail = any(v.status == "fail" for v in verdicts)
    any_indeterminate = any(v.status == "indeterminate" for v in verdicts)
    structural_indeterminate = any(v.status == "indeterminate" for v in structural)

    if any_fail:
        decision = _DECISION_NO_GO
    elif any_indeterminate:
        # 结构指标不可判定 → EXTEND（继续补样/校准）；仅运营预算未确认 → EXTEND。
        decision = _DECISION_EXTEND
    else:
        decision = _DECISION_GO

    return {
        "decision": decision,
        "holdout_eval_set": holdout_summary.get("eval_set"),
        "sample_count": holdout_summary.get("sample_count"),
        "config_fingerprint": holdout_summary.get("config"),
        "gates": [
            {
                "gate": v.gate, "metric": v.metric, "status": v.status,
                "numerator": v.numerator, "denominator": v.denominator,
                "estimate": v.estimate, "ci_bound": v.ci_bound,
                "threshold": v.threshold, "note": v.note,
            }
            for v in verdicts
        ],
        "structural_indeterminate": structural_indeterminate,
        "hard_gate": "closed",
        "note": (
            "结构指标不可用美观度抵消；任一未达标或不可判定即不得 GO。"
        ),
    }


def render_admission_record(decision_doc: dict[str, Any], gates: dict[str, Any]) -> str:
    """生成准入记录 Markdown 草稿。"""
    lines = [
        "# AI-RENDER-400：Q3 结构语义质量生产准入记录",
        "",
        f"> 决策：`{decision_doc['decision']}`",
        (
            f"> holdout 评测集：{decision_doc.get('holdout_eval_set')}"
            f"（样本 {decision_doc.get('sample_count')}）"
        ),
        "> hard gate：保持关闭（决策为 GO 且经双人复核后方可单独评审开启）",
        "",
        "## 逐项门槛（§17.3）",
        "",
        "| 门槛 | 指标 | 分子/分母 | 区间界 | 阈值 | 判定 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for gate in decision_doc["gates"]:
        nd = (
            f"{gate['numerator']}/{gate['denominator']}"
            if gate["numerator"] is not None
            else "—"
        )
        bound = gate["ci_bound"] if gate["ci_bound"] is not None else "—"
        threshold = gate["threshold"] if gate["threshold"] is not None else "—"
        note = f"（{gate['note']}）" if gate["note"] else ""
        lines.append(
            f"| {gate['gate']} | {gate['metric']} | {nd} | {bound} | {threshold} "
            f"| {gate['status']}{note} |"
        )
    lines += [
        "",
        "## 决策说明",
        "",
        (
            f"- 结论：`{decision_doc['decision']}`。结构指标不可用美观度抵消；"
            "任一未达标或不可判定即不得 GO。"
        ),
        (
            "- 本记录由 `scripts/q3_admission.py` 生成草稿，正式准入需人工评审、"
            "双人复核并补全样本量与置信区间核对。"
        ),
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Q3 生产准入评估器")
    parser.add_argument("--holdout-summary", required=True)
    parser.add_argument("--gates", required=True)
    parser.add_argument("--decision-out")
    parser.add_argument("--record-out")
    args = parser.parse_args()

    holdout = json.loads(Path(args.holdout_summary).read_text(encoding="utf-8"))
    gates = json.loads(Path(args.gates).read_text(encoding="utf-8"))
    decision_doc = evaluate_q3_admission(holdout, gates)

    if args.decision_out:
        target = Path(args.decision_out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(decision_doc, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.record_out:
        record = Path(args.record_out)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(render_admission_record(decision_doc, gates), encoding="utf-8")

    print(f"decision: {decision_doc['decision']}")
    for gate in decision_doc["gates"]:
        print(f"  [{gate['status']}] {gate['gate']} ({gate['metric']}) {gate['note']}")
    return 0 if decision_doc["decision"] == _DECISION_GO else 1


if __name__ == "__main__":
    sys.exit(main())
