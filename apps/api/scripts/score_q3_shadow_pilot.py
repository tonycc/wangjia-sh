"""无人工 Q3 shadow pilot 的协议与运行指标汇总。

本脚本不读取人工标签，也不输出 P/R/F1、误杀或漏检。它只确认固定 manifest 的
每个输出都具备一个严格 Q3 报告和一个 quality_vlm attempt，并生成 EXTEND 证据。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.domains.rendering.semantic_quality import (  # noqa: E402
    canonical_semantic_quality_report_document,
    parse_semantic_quality_report,
)
from scripts.q3_eval import Q3EvaluationError, summarize_q3_attempts  # noqa: E402


def _jsonl(path: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise Q3EvaluationError(f"{path}:{line_number} 不是合法 JSON") from error
        if not isinstance(row, dict):
            raise Q3EvaluationError(f"{path}:{line_number} 必须是 JSON object")
        rows.append(row)
    return rows


def _output_key(row: dict[str, Any]) -> tuple[str, int]:
    ref = row.get("output_ref")
    if not isinstance(ref, dict):
        raise Q3EvaluationError("Q3 shadow pilot 记录缺少 output_ref")
    try:
        return str(row["case_id"]), int(ref["output_index"])
    except (KeyError, TypeError, ValueError) as error:
        raise Q3EvaluationError("Q3 shadow pilot output_ref 不完整") from error


def _manifest_output_keys(manifest: dict[str, Any]) -> set[tuple[str, int]]:
    if manifest.get("schema_version") != "eval-manifest-v1":
        raise Q3EvaluationError("Q3 shadow pilot manifest schema_version 不受支持")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or not cases:
        raise Q3EvaluationError("Q3 shadow pilot manifest 缺少 cases")
    keys: set[tuple[str, int]] = set()
    for case in cases:
        if not isinstance(case, dict):
            raise Q3EvaluationError("Q3 shadow pilot manifest case 必须是 object")
        case_id = case.get("case_id")
        count = case.get("outputs_per_case")
        if not isinstance(case_id, str) or not case_id or not isinstance(count, int) or count < 1:
            raise Q3EvaluationError("Q3 shadow pilot manifest case 身份或输出数无效")
        for output_index in range(count):
            key = (case_id, output_index)
            if key in keys:
                raise Q3EvaluationError(f"Q3 shadow pilot manifest 输出重复: {key}")
            keys.add(key)
    return keys


def _index_reports(predictions: list[dict[str, Any]]) -> dict[tuple[str, int], dict[str, Any]]:
    reports: dict[tuple[str, int], dict[str, Any]] = {}
    for prediction in predictions:
        key = _output_key(prediction)
        if key in reports:
            raise Q3EvaluationError(f"重复 Q3 shadow report: {key}")
        report = prediction.get("report")
        if not isinstance(report, dict):
            raise Q3EvaluationError(f"Q3 shadow report 缺少 report: {key}")
        reports[key] = canonical_semantic_quality_report_document(
            parse_semantic_quality_report(report)
        )
    return reports


def _index_attempts(attempts: list[dict[str, Any]]) -> set[tuple[str, int]]:
    keys: set[tuple[str, int]] = set()
    for attempt in attempts:
        key = _output_key(attempt)
        if key in keys:
            raise Q3EvaluationError(f"重复 Q3 shadow attempt: {key}")
        keys.add(key)
    return keys


def _require_exact_keys(
    *, label: str, expected: set[tuple[str, int]], actual: set[tuple[str, int]]
) -> None:
    if expected != actual:
        raise Q3EvaluationError(
            f"Q3 shadow {label} 与 manifest 输出不一致: "
            f"missing={sorted(expected - actual)}, extra={sorted(actual - expected)}"
        )


def summarize_shadow_pilot(
    manifest: dict[str, Any], predictions: list[dict[str, Any]], attempts: list[dict[str, Any]]
) -> dict[str, Any]:
    """统计无人工 shadow pilot；结论固定为 EXTEND，绝不形成生产准入。"""
    expected = _manifest_output_keys(manifest)
    reports = _index_reports(predictions)
    attempt_keys = _index_attempts(attempts)
    _require_exact_keys(label="report", expected=expected, actual=set(reports))
    _require_exact_keys(label="attempt", expected=expected, actual=attempt_keys)
    engineering = summarize_q3_attempts(attempts, min_sample=30)
    decisions = Counter(report["decision"] for report in reports.values())
    unknown_reasons = Counter(
        report["unknown_reason"]
        for report in reports.values()
        if report["unknown_reason"] is not None
    )
    issue_codes = Counter(
        issue["code"] for report in reports.values() for issue in report["issues"]
    )
    confidences = [float(report["confidence"]) for report in reports.values()]
    return {
        "eval_set": manifest.get("eval_set"),
        "output_count": len(expected),
        "decision_counts": {key: decisions[key] for key in ("PASS", "FAIL", "UNKNOWN")},
        "unknown_reason_counts": dict(sorted(unknown_reasons.items())),
        "mean_confidence": sum(confidences) / len(confidences) if confidences else None,
        "issue_code_counts": dict(sorted(issue_codes.items())),
        "engineering": engineering,
        "conclusion": "EXTEND",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Q3 无人工 shadow pilot 汇总")
    parser.add_argument(
        "--manifest",
        default="eval/manifests/q3-pilot-30-v1.json",
        help="固定 Q3 pilot manifest",
    )
    parser.add_argument("--predictions", required=True, help="严格 Q3 报告 JSONL")
    parser.add_argument("--attempts", required=True, help="脱敏 quality_vlm attempt JSONL")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    summary = summarize_shadow_pilot(manifest, _jsonl(args.predictions), _jsonl(args.attempts))
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"[q3-shadow-pilot] {summary['output_count']} outputs -> {target}")


if __name__ == "__main__":
    main()
