"""Q3 人工标签与语义模型报告的离线校准统计。"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from scripts.eval_lib import proportion_estimate, summarize_attempts

Q3_BOOL_FIELDS = (
    "room_type_match",
    "opening_position_match",
    "furniture_position_match",
    "camera_composition_match",
    "wireframe_or_placeholder_detected",
    "severe_structure_drift",
)
Q3_NUMERIC_POLICY = {
    "visible_opening_recall": ("min", "visible_opening_recall_min"),
    "unexpected_opening_count": ("max", "unexpected_opening_count_max"),
    "core_furniture_recall": ("min", "core_furniture_recall_min"),
    "aesthetic_score": ("min", "aesthetic_score_min"),
}
REQUIRED_FREEZE_FINGERPRINT = (
    "prompt_template_version",
    "model_config_hash",
    "semantic_schema_version",
    "policy_version",
    "threshold_version",
)
Q3_EVALUATION_CONFIG_SCHEMA_VERSION = "q3-evaluation-config-v1"
Q3_SUPPORTED_PROMPT_TEMPLATE_VERSIONS = frozenset(
    {"q3-semantic-prompt-v1", "q3-semantic-prompt-v2"}
)
Q3_EVALUATION_CONFIG_KEYS = frozenset(
    {
        "schema_version",
        "mode",
        "frozen",
        *REQUIRED_FREEZE_FINGERPRINT,
        "thresholds",
        "low_confidence_max",
    }
)
Q3_THRESHOLD_KEYS = frozenset(
    {
        "visible_opening_recall_min",
        "unexpected_opening_count_max",
        "core_furniture_recall_min",
        "aesthetic_score_min",
    }
)
_SHA256_RE = re.compile(r"[0-9a-f]{64}")


class Q3EvaluationError(ValueError):
    """Q3 评测输入或 calibration/holdout 边界不成立。"""


def validate_q3_evaluation_config(config: dict[str, Any], *, split: str) -> None:
    """校验 Q3 评测事实源；避免 holdout 依赖临时、缺项或漂移的手填配置。"""
    if set(config) != Q3_EVALUATION_CONFIG_KEYS:
        missing = sorted(Q3_EVALUATION_CONFIG_KEYS - set(config))
        unexpected = sorted(set(config) - Q3_EVALUATION_CONFIG_KEYS)
        raise Q3EvaluationError(
            f"Q3 evaluation config fingerprint 不完整: missing={missing}, unexpected={unexpected}"
        )
    if config["schema_version"] != Q3_EVALUATION_CONFIG_SCHEMA_VERSION:
        raise Q3EvaluationError("Q3 evaluation config schema_version 不受支持")
    if config["mode"] != split:
        raise Q3EvaluationError(
            f"Q3 evaluation config mode={config['mode']!r} 与 split={split!r} 不一致"
        )
    if not isinstance(config["frozen"], bool):
        raise Q3EvaluationError("Q3 evaluation config frozen 必须是布尔值")
    if config["prompt_template_version"] not in Q3_SUPPORTED_PROMPT_TEMPLATE_VERSIONS:
        raise Q3EvaluationError("Q3 evaluation config prompt_template_version 不受支持")
    if not isinstance(config["model_config_hash"], str) or not _SHA256_RE.fullmatch(
        config["model_config_hash"]
    ):
        raise Q3EvaluationError("Q3 evaluation config model_config_hash 必须是 SHA-256")
    if config["semantic_schema_version"] != "semantic-quality-report-v1":
        raise Q3EvaluationError("Q3 evaluation config semantic_schema_version 不受支持")
    if any(
        not isinstance(config[key], str) or not config[key]
        for key in ("policy_version", "threshold_version")
    ):
        raise Q3EvaluationError("Q3 evaluation config policy/threshold version 不完整")
    thresholds = config["thresholds"]
    if not isinstance(thresholds, dict) or set(thresholds) != Q3_THRESHOLD_KEYS:
        raise Q3EvaluationError("Q3 evaluation config thresholds 不完整")
    for key in ("visible_opening_recall_min", "core_furniture_recall_min", "aesthetic_score_min"):
        if (
            isinstance(thresholds[key], bool)
            or not isinstance(thresholds[key], (int, float))
            or not 0 <= thresholds[key] <= 1
        ):
            raise Q3EvaluationError(f"Q3 evaluation config threshold 无效: {key}")
    if (
        isinstance(thresholds["unexpected_opening_count_max"], bool)
        or not isinstance(thresholds["unexpected_opening_count_max"], int)
        or thresholds["unexpected_opening_count_max"] < 0
    ):
        raise Q3EvaluationError("Q3 evaluation config threshold 无效: unexpected_opening_count_max")
    if (
        isinstance(config["low_confidence_max"], bool)
        or not isinstance(config["low_confidence_max"], (int, float))
        or not 0 <= config["low_confidence_max"] <= 1
    ):
        raise Q3EvaluationError("Q3 evaluation config low_confidence_max 无效")
    if split == "holdout" and not config["frozen"]:
        raise Q3EvaluationError("holdout 评分前必须冻结配置")


def _family(case_id: str) -> str:
    parts = case_id.split("-")
    return "-".join(parts[:2]) if len(parts) >= 2 else case_id


def _output_identity(row: dict[str, Any]) -> tuple[str, str, int]:
    ref = row.get("output_ref")
    if not isinstance(ref, dict):
        raise Q3EvaluationError("Q3 attempt 缺少 output_ref")
    try:
        return str(row["case_id"]), str(ref["attempt_alias"]), int(ref["output_index"])
    except (KeyError, TypeError, ValueError) as exc:
        raise Q3EvaluationError("Q3 attempt output_ref 不完整") from exc


def validate_q3_split_integrity(rows: list[dict[str, Any]]) -> None:
    """验证完整 manifest/标签集的 split；单独评分一个 split 时也必须先调用。"""
    splits = {row.get("split") for row in rows}
    if not splits <= {"calibration", "holdout"}:
        raise Q3EvaluationError("Q3 记录必须标记 calibration 或 holdout")
    family_splits: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        family_splits[_family(str(row.get("case_id", "")))].add(str(row.get("split")))
    leaked = sorted(family for family, value in family_splits.items() if len(value) > 1)
    if leaked:
        raise Q3EvaluationError(f"calibration/holdout 户型族泄漏: {', '.join(leaked)}")


def _validate_rows(rows: list[dict[str, Any]], frozen_config: dict[str, Any]) -> None:
    validate_q3_split_integrity(rows)
    splits = {str(row.get("split")) for row in rows}
    if len(splits) != 1:
        raise Q3EvaluationError("Q3 scorer 一次只能评分一个 split")
    validate_q3_evaluation_config(frozen_config, split=splits.pop())


def _binary_metric(values: list[tuple[bool, bool]], *, min_sample: int) -> dict[str, Any]:
    tp = sum(1 for actual, predicted in values if actual and predicted)
    fp = sum(1 for actual, predicted in values if not actual and predicted)
    fn = sum(1 for actual, predicted in values if actual and not predicted)
    precision = proportion_estimate(tp, tp + fp, side="lower", min_sample=min_sample)
    recall = proportion_estimate(tp, tp + fn, side="lower", min_sample=min_sample)
    f1 = (2 * tp / (2 * tp + fp + fn)) if (2 * tp + fp + fn) else None
    return {
        "sample_count": len(values),
        "precision": precision.to_dict(),
        "recall": recall.to_dict(),
        "f1": f1,
        "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": len(values) - tp - fp - fn},
    }


def _field_pairs(
    row: dict[str, Any], frozen_config: dict[str, Any]
) -> dict[str, tuple[bool, bool]]:
    expected = row["expected"]
    predicted = row["predicted"]
    pairs = {field: (bool(expected[field]), bool(predicted[field])) for field in Q3_BOOL_FIELDS}
    thresholds = frozen_config["thresholds"]
    for field, (direction, key) in Q3_NUMERIC_POLICY.items():
        threshold = thresholds[key]
        if direction == "min":
            pairs[field] = (expected[field] >= threshold, predicted[field] >= threshold)
        else:
            pairs[field] = (expected[field] <= threshold, predicted[field] <= threshold)
    return pairs


def _decision_errors(rows: list[dict[str, Any]], *, min_sample: int) -> dict[str, Any]:
    known = [row for row in rows if row["predicted"]["decision"] != "UNKNOWN"]
    clean = [row for row in known if row["expected"]["decision"] == "PASS"]
    defect = [row for row in known if row["expected"]["decision"] == "FAIL"]
    return {
        "fpr": proportion_estimate(
            sum(row["predicted"]["decision"] == "FAIL" for row in clean),
            len(clean), side="upper", min_sample=min_sample,
        ).to_dict(),
        "fnr": proportion_estimate(
            sum(row["predicted"]["decision"] != "FAIL" for row in defect),
            len(defect), side="upper", min_sample=min_sample,
        ).to_dict(),
        "unknown_share": proportion_estimate(
            sum(row["predicted"]["decision"] == "UNKNOWN" for row in rows),
            len(rows), side="upper", min_sample=min_sample,
        ).to_dict(),
    }


def _confidence_bins(rows: list[dict[str, Any]], *, min_sample: int) -> dict[str, Any]:
    bins = {"0.0-0.5": [], "0.5-0.8": [], "0.8-1.0": []}
    for row in rows:
        confidence = float(row["predicted"]["confidence"])
        key = "0.0-0.5" if confidence < 0.5 else "0.5-0.8" if confidence < 0.8 else "0.8-1.0"
        bins[key].append(row)
    result: dict[str, Any] = {}
    for key, bucket in bins.items():
        correct = sum(
            row["predicted"]["decision"] == row["expected"]["decision"] for row in bucket
        )
        result[key] = {
            "count": len(bucket),
            "decision_agreement": proportion_estimate(
                correct, len(bucket), side="lower", min_sample=min_sample
            ).to_dict(),
        }
    return result


def _low_confidence_share(
    rows: list[dict[str, Any]], *, frozen_config: dict[str, Any], min_sample: int
) -> dict[str, Any]:
    threshold = float(frozen_config["low_confidence_max"])
    return proportion_estimate(
        sum(float(row["predicted"]["confidence"]) < threshold for row in rows),
        len(rows),
        side="upper",
        min_sample=min_sample,
    ).to_dict()


def summarize_q3_attempts(
    attempts: list[dict[str, Any]], *, min_sample: int = 30
) -> dict[str, Any]:
    """汇总 write-ahead quality_vlm attempt 的协议与工程指标。

    ``json_valid`` 是严格 schema parse 是否成功的事实位；不能由成功状态推断，
    因为供应商调用成功仍可能返回无效 JSON。每个评测输出只允许一条 attempt，
    质量任务重投或导出重复必须先在上游幂等收敛，不能抬高统计分母。
    """
    seen: set[tuple[str, str, int]] = set()
    for attempt in attempts:
        key = _output_identity(attempt)
        if key in seen:
            raise Q3EvaluationError(f"重复 Q3 attempt: {key}")
        seen.add(key)
        if attempt.get("attempt_type") != "quality_vlm":
            raise Q3EvaluationError(f"Q3 评测只接受 attempt_type=quality_vlm: {key}")
        if not isinstance(attempt.get("json_valid"), bool):
            raise Q3EvaluationError(f"Q3 attempt 缺少布尔 json_valid: {key}")
        if not isinstance(attempt.get("status"), str):
            raise Q3EvaluationError(f"Q3 attempt 缺少 status: {key}")
    engineering = summarize_attempts(attempts)
    return {
        "attempt_count": len(attempts),
        "json_validity": proportion_estimate(
            sum(attempt["json_valid"] for attempt in attempts),
            len(attempts),
            side="lower",
            min_sample=min_sample,
        ).to_dict(),
        "technical_success_rate": proportion_estimate(
            sum(attempt["status"] == "SUCCEEDED" for attempt in attempts),
            len(attempts),
            side="lower",
            min_sample=min_sample,
        ).to_dict(),
        "p50_duration_ms": engineering["p50_duration_ms"],
        "p95_duration_ms": engineering["p95_duration_ms"],
        "mean_cost": engineering["mean_cost"],
        "total_cost": engineering["total_cost"],
    }


def summarize_q3_evaluation(
    rows: list[dict[str, Any]], *, frozen_config: dict[str, Any], min_sample: int = 30
) -> dict[str, Any]:
    """生成单 split Q3 统计；holdout 只能使用已冻结的完整配置指纹。"""
    _validate_rows(rows, frozen_config)
    pairs: dict[str, list[tuple[bool, bool]]] = defaultdict(list)
    for row in rows:
        if row["expected"]["decision"] == "UNKNOWN":
            continue
        for field, pair in _field_pairs(row, frozen_config).items():
            pairs[field].append(pair)
    strata: dict[str, dict[str, Any]] = {}
    for dimension in ("space_type", "camera", "occlusion", "style", "aspect"):
        buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            value = row.get("strata", {}).get(dimension)
            if value is not None:
                buckets[str(value)].append(row)
        strata[dimension] = {
            key: {"sample_count": len(value)} for key, value in sorted(buckets.items())
        }
    return {
        "sample_count": len(rows),
        "config": {
            key: frozen_config.get(key)
            for key in ("frozen", *REQUIRED_FREEZE_FINGERPRINT)
        },
        "fields": {
            field: _binary_metric(value, min_sample=min_sample)
            for field, value in pairs.items()
        },
        "decision_errors": _decision_errors(rows, min_sample=min_sample),
        "confidence_bins": _confidence_bins(rows, min_sample=min_sample),
        "low_confidence_share": _low_confidence_share(
            rows, frozen_config=frozen_config, min_sample=min_sample
        ),
        "strata": strata,
    }
