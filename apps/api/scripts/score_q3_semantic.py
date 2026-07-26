"""将 Q3 人工终值与 `semantic-quality-report-v1` 预测配对并输出统计 JSON。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.domains.rendering.semantic_quality import (  # noqa: E402
    canonical_semantic_quality_report_document,
    parse_semantic_quality_report,
)
from scripts.q3_eval import (  # noqa: E402
    Q3EvaluationError,
    summarize_q3_attempts,
    summarize_q3_evaluation,
    validate_q3_split_integrity,
)


def _jsonl(path: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        if line.strip():
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise Q3EvaluationError(f"{path}:{index} 不是合法 JSON") from exc
            if not isinstance(row, dict):
                raise Q3EvaluationError(f"{path}:{index} 必须是 JSON object")
            rows.append(row)
    return rows


def _identity(row: dict[str, Any]) -> tuple[str, str, int]:
    ref = row.get("output_ref")
    if not isinstance(ref, dict):
        raise Q3EvaluationError("Q3 记录缺少 output_ref")
    try:
        return str(row["case_id"]), str(ref["attempt_alias"]), int(ref["output_index"])
    except (KeyError, TypeError, ValueError) as exc:
        raise Q3EvaluationError("Q3 记录 output_ref 不完整") from exc


def merge_q3_inputs(
    annotations: list[dict[str, Any]], predictions: list[dict[str, Any]], *, split: str
) -> list[dict[str, Any]]:
    """按 case/alias/output 配对，重复或漏配均硬失败，避免悄悄改变统计分母。"""
    prediction_by_key: dict[tuple[str, str, int], dict[str, Any]] = {}
    for prediction in predictions:
        key = _identity(prediction)
        if key in prediction_by_key:
            raise Q3EvaluationError(f"重复 Q3 预测: {key}")
        report = prediction.get("report")
        if not isinstance(report, dict):
            raise Q3EvaluationError(f"Q3 预测缺少 report: {key}")
        prediction_by_key[key] = canonical_semantic_quality_report_document(
            parse_semantic_quality_report(report)
        )
    merged: list[dict[str, Any]] = []
    for annotation in annotations:
        if annotation.get("split") != split:
            continue
        key = _identity(annotation)
        if key not in prediction_by_key:
            raise Q3EvaluationError(f"人工标签找不到 Q3 预测: {key}")
        final = annotation.get("adjudication", {}).get("final")
        if not isinstance(final, dict):
            raise Q3EvaluationError(f"人工标签缺少仲裁终值: {key}")
        merged.append(
            {
                "case_id": annotation["case_id"],
                "output_ref": annotation["output_ref"],
                "split": split,
                "strata": annotation["strata"],
                "expected": final,
                "predicted": prediction_by_key.pop(key),
            }
        )
    if prediction_by_key:
        extras = ", ".join(str(key) for key in sorted(prediction_by_key))
        raise Q3EvaluationError(f"Q3 预测没有同 split 人工标签: {extras}")
    return merged


def _attempts_for_split(
    attempts: list[dict[str, Any]], *, split: str, expected_keys: set[tuple[str, str, int]]
) -> list[dict[str, Any]]:
    selected = [attempt for attempt in attempts if attempt.get("split") == split]
    keys = {_identity(attempt) for attempt in selected}
    if keys != expected_keys:
        missing = sorted(expected_keys - keys)
        extra = sorted(keys - expected_keys)
        raise Q3EvaluationError(
            f"Q3 attempt 与标注输出不一致: missing={missing}, extra={extra}"
        )
    return selected


def main() -> None:
    parser = argparse.ArgumentParser(description="Q3 语义质量 calibration/holdout 统计")
    parser.add_argument("--annotations", required=True, help="Q3 仲裁 JSONL")
    parser.add_argument("--predictions", required=True, help="Q3 模型报告 JSONL")
    parser.add_argument("--attempts", required=True, help="脱敏 quality_vlm attempt JSONL")
    parser.add_argument("--config", required=True, help="Q3 校准或冻结配置 JSON")
    parser.add_argument("--split", choices=("calibration", "holdout"), required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    annotations = _jsonl(args.annotations)
    validate_q3_split_integrity(annotations)
    rows = merge_q3_inputs(annotations, _jsonl(args.predictions), split=args.split)
    expected_keys = {_identity(row) for row in annotations if row.get("split") == args.split}
    attempts = _attempts_for_split(
        _jsonl(args.attempts), split=args.split, expected_keys=expected_keys
    )
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    summary = summarize_q3_evaluation(rows, frozen_config=config)
    summary["engineering"] = summarize_q3_attempts(attempts)
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"[q3-eval] {args.split} {summary['sample_count']} samples -> {target}")


if __name__ == "__main__":
    main()
