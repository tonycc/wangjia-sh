"""视觉质量观察的离线样例覆盖和人工校准汇总。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from app.domains.rendering.visual_quality import (
    VISUAL_QUALITY_DIMENSIONS,
    canonical_visual_quality_observation,
    compute_visual_quality_observation_hash,
    parse_visual_quality_observation,
)

VISUAL_QUALITY_CALIBRATION_MANIFEST_VERSION = (
    "visual-quality-calibration-manifest-v1"
)
VISUAL_QUALITY_CALIBRATION_SUMMARY_VERSION = "visual-quality-calibration-summary-v1"
REQUIRED_VISUAL_QUALITY_SCENARIOS = (
    "cyan_window_defect",
    "natural_blue_sky_guard",
    "frosted_window_guard",
    "microcement_surface",
    "dark_style_guard",
    "intentional_crop_guard",
    "secondary_zone_crop",
    "low_confidence_evidence",
)


class VisualQualityCalibrationError(ValueError):
    pass


def _repo_file(repository_root: Path, relative_path: str) -> Path:
    root = repository_root.resolve()
    candidate = (root / relative_path).resolve()
    if not candidate.is_relative_to(root):
        raise VisualQualityCalibrationError(f"评测路径越出仓库: {relative_path}")
    if not candidate.is_file():
        raise VisualQualityCalibrationError(f"评测文件不存在: {relative_path}")
    return candidate


def _empty_metrics() -> dict[str, int]:
    return {
        "labeled_count": 0,
        "prediction_count": 0,
        "unknown_prediction_count": 0,
        "true_fail": 0,
        "false_fail": 0,
        "missed_fail": 0,
        "true_pass": 0,
    }


def build_visual_quality_calibration_summary(
    manifest: dict[str, Any],
    *,
    repository_root: Path,
) -> dict[str, Any]:
    """校验样例引用并汇总覆盖、误报与漏检；不触发模型或在线质量流程。"""

    if manifest.get("schema_version") != VISUAL_QUALITY_CALIBRATION_MANIFEST_VERSION:
        raise VisualQualityCalibrationError("视觉质量校准清单版本不受支持")
    cases = manifest.get("cases")
    required = manifest.get("required_scenarios")
    if not isinstance(cases, list) or not isinstance(required, list):
        raise VisualQualityCalibrationError("校准清单 cases/required_scenarios 必须是数组")
    if tuple(required) != REQUIRED_VISUAL_QUALITY_SCENARIOS:
        raise VisualQualityCalibrationError("校准清单 required_scenarios 与当前版本不一致")

    case_ids: set[str] = set()
    covered: set[str] = set()
    metrics = {dimension: _empty_metrics() for dimension in VISUAL_QUALITY_DIMENSIONS}
    case_results: list[dict[str, Any]] = []
    for raw_case in cases:
        if not isinstance(raw_case, dict):
            raise VisualQualityCalibrationError("校准 case 必须是对象")
        case_id = raw_case.get("case_id")
        scenarios = raw_case.get("scenarios")
        if not isinstance(case_id, str) or not case_id.strip() or case_id in case_ids:
            raise VisualQualityCalibrationError("校准 case_id 为空或重复")
        if not isinstance(scenarios, list) or not scenarios:
            raise VisualQualityCalibrationError(f"{case_id} 缺少 scenarios")
        unknown_scenarios = set(scenarios) - set(REQUIRED_VISUAL_QUALITY_SCENARIOS)
        if unknown_scenarios:
            raise VisualQualityCalibrationError(
                f"{case_id} 包含未知场景: {sorted(unknown_scenarios)}"
            )
        case_ids.add(case_id)
        covered.update(scenarios)

        image_path = _repo_file(repository_root, str(raw_case.get("image_path", "")))
        annotation_path = _repo_file(
            repository_root, str(raw_case.get("annotation_path", ""))
        )
        payload = json.loads(annotation_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise VisualQualityCalibrationError(f"{case_id} 标注必须是 JSON 对象")
        observation = parse_visual_quality_observation(payload)
        actual_image_hash = hashlib.sha256(image_path.read_bytes()).hexdigest()
        if actual_image_hash != observation.image_content_hash:
            raise VisualQualityCalibrationError(f"{case_id} 图片 hash 与标注不一致")

        canonical = canonical_visual_quality_observation(observation)
        for dimension in canonical["dimensions"]:
            current = metrics[dimension["name"]]
            human = dimension["human_review"]
            predicted = dimension["decision"]
            if human in ("PASS", "FAIL"):
                current["labeled_count"] += 1
            if observation.source == "human":
                continue
            if predicted == "UNKNOWN":
                current["unknown_prediction_count"] += 1
                continue
            if human not in ("PASS", "FAIL"):
                continue
            current["prediction_count"] += 1
            if predicted == "FAIL" and human == "FAIL":
                current["true_fail"] += 1
            elif predicted == "FAIL" and human == "PASS":
                current["false_fail"] += 1
            elif predicted == "PASS" and human == "FAIL":
                current["missed_fail"] += 1
            else:
                current["true_pass"] += 1

        case_results.append(
            {
                "case_id": case_id,
                "source": observation.source,
                "image_content_hash": observation.image_content_hash,
                "observation_hash": compute_visual_quality_observation_hash(observation),
                "scenarios": sorted(scenarios),
            }
        )

    missing = sorted(set(REQUIRED_VISUAL_QUALITY_SCENARIOS) - covered)
    threshold_ready = not missing and all(
        item["prediction_count"] > 0 for item in metrics.values()
    )
    return {
        "schema_version": VISUAL_QUALITY_CALIBRATION_SUMMARY_VERSION,
        "manifest_version": VISUAL_QUALITY_CALIBRATION_MANIFEST_VERSION,
        "case_count": len(case_results),
        "covered_scenarios": sorted(covered),
        "missing_scenarios": missing,
        "threshold_calibration_ready": threshold_ready,
        "dimension_metrics": metrics,
        "cases": sorted(case_results, key=lambda item: item["case_id"]),
    }


__all__ = [
    "REQUIRED_VISUAL_QUALITY_SCENARIOS",
    "VISUAL_QUALITY_CALIBRATION_MANIFEST_VERSION",
    "VISUAL_QUALITY_CALIBRATION_SUMMARY_VERSION",
    "VisualQualityCalibrationError",
    "build_visual_quality_calibration_summary",
]
