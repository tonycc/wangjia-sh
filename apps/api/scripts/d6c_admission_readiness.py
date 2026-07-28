"""D6-C 公开生产质量准入的零付费 readiness 检查。"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.eval_lib import wilson_interval  # noqa: E402
from scripts.stage_c_recovery_scoring import SUMMARY_SCHEMA  # noqa: E402

READINESS_SCHEMA = "d6c-admission-readiness-v1"
READY_CALIBRATION_SUMMARY_SCHEMA = "stage-c-recovery-calibration-summary-v2"
READY_FOR_HOLDOUT = "READY_FOR_HOLDOUT"
CALIBRATION_FREEZE_SCHEMA = "stage-c-recovery-calibration-freeze-v1"
DESIGN_MIN_CASES = 100
DESIGN_MIN_OUTPUTS = 300
RECOMMENDED_SUCCESS_THRESHOLD = 0.98
RECOMMENDED_PROTECTION_THRESHOLD = 0.99

DEFAULT_MANIFEST = Path("eval/manifests/stage-c-recovery-execute-v1.json")


class D6CReadinessError(ValueError):
    """readiness 输入或输出不满足冻结约束。"""


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path, label: str) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise D6CReadinessError(f"{label} 无法读取: {path}") from exc
    if not isinstance(document, dict):
        raise D6CReadinessError(f"{label} 必须是 JSON object: {path}")
    return document


def _verify_hash(path: Path, expected: str, label: str) -> str:
    actual = sha256_file(path)
    if actual != expected:
        raise D6CReadinessError(
            f"{label} hash 漂移: expected={expected} actual={actual}"
        )
    return actual


def _manifest_metrics(manifest: dict[str, Any]) -> dict[str, Any]:
    cases = manifest.get("cases")
    required_groups = manifest.get("required_problem_groups")
    if not isinstance(cases, list) or not cases:
        raise D6CReadinessError("manifest cases 必须是非空数组")
    if not isinstance(required_groups, list) or not all(
        isinstance(group, str) and group for group in required_groups
    ):
        raise D6CReadinessError("manifest required_problem_groups 无效")

    case_ids: set[str] = set()
    case_counts: Counter[str] = Counter()
    output_counts: Counter[str] = Counter()
    for case in cases:
        if not isinstance(case, dict):
            raise D6CReadinessError("manifest case 必须是 object")
        case_id = case.get("case_id")
        split = case.get("split")
        outputs = case.get("outputs_per_case")
        if not isinstance(case_id, str) or not case_id or case_id in case_ids:
            raise D6CReadinessError(f"manifest case_id 无效或重复: {case_id!r}")
        if split not in {"calibration", "holdout"}:
            raise D6CReadinessError(f"manifest split 无效: {case_id}")
        if not isinstance(outputs, int) or isinstance(outputs, bool) or outputs <= 0:
            raise D6CReadinessError(f"manifest outputs_per_case 无效: {case_id}")
        case_ids.add(case_id)
        case_counts[split] += 1
        output_counts[split] += outputs

    total_outputs = sum(output_counts.values())
    return {
        "case_count": len(cases),
        "output_count": total_outputs,
        "split_case_counts": dict(sorted(case_counts.items())),
        "split_output_counts": dict(sorted(output_counts.items())),
        "required_problem_group_count": len(set(required_groups)),
        "design_minimum": {
            "case_count": DESIGN_MIN_CASES,
            "output_count": DESIGN_MIN_OUTPUTS,
        },
        "perfect_pass_one_sided_95pct_wilson_lower_bounds": {
            split: wilson_interval(count, count, side="lower")[0]
            for split, count in sorted(output_counts.items())
        }
        | {
            "fixed_set_total": wilson_interval(
                total_outputs, total_outputs, side="lower"
            )[0],
            "design_minimum_outputs": wilson_interval(
                DESIGN_MIN_OUTPUTS,
                DESIGN_MIN_OUTPUTS,
                side="lower",
            )[0],
        },
    }


def build_readiness_report(
    *,
    manifest: dict[str, Any],
    calibration_summary: dict[str, Any],
    conservative_replay: dict[str, Any],
    input_hashes: dict[str, str],
) -> dict[str, Any]:
    fixed_set = _manifest_metrics(manifest)
    coverage = calibration_summary.get("coverage")
    operations = calibration_summary.get("operations")
    replay_gate = conservative_replay.get("internal_rehearsal_gate")
    replay_policy = conservative_replay.get("policy")
    if not isinstance(coverage, dict):
        raise D6CReadinessError("calibration summary coverage 无效")
    if not isinstance(operations, dict):
        raise D6CReadinessError("calibration summary operations 无效")
    if not isinstance(replay_gate, dict) or not isinstance(replay_policy, dict):
        raise D6CReadinessError("conservative replay gate/policy 无效")

    missing_groups = coverage.get("missing_required_problem_groups")
    local_repair_count = coverage.get("local_repair_candidate_count")
    cost = operations.get("cost")
    if not isinstance(missing_groups, list):
        raise D6CReadinessError("calibration summary missing groups 无效")
    if not isinstance(local_repair_count, int):
        raise D6CReadinessError("calibration summary local repair count 无效")
    if not isinstance(cost, dict):
        raise D6CReadinessError("calibration summary cost 无效")
    unknown_cost_attempts = cost.get("unknown_cost_attempts")
    if not isinstance(unknown_cost_attempts, int):
        raise D6CReadinessError("calibration summary unknown cost count 无效")

    split_outputs = fixed_set["split_output_counts"]
    calibration_bound = fixed_set[
        "perfect_pass_one_sided_95pct_wilson_lower_bounds"
    ].get("calibration", 0.0)
    holdout_bound = fixed_set[
        "perfect_pass_one_sided_95pct_wilson_lower_bounds"
    ].get("holdout", 0.0)
    total_bound = fixed_set[
        "perfect_pass_one_sided_95pct_wilson_lower_bounds"
    ]["fixed_set_total"]

    blockers: list[str] = []
    if (
        fixed_set["case_count"] < DESIGN_MIN_CASES
        or fixed_set["output_count"] < DESIGN_MIN_OUTPUTS
    ):
        blockers.append("fixed_set_below_design_minimum")
    if calibration_bound < RECOMMENDED_SUCCESS_THRESHOLD:
        blockers.append(
            "calibration_sample_cannot_prove_recommended_success_threshold"
        )
    if holdout_bound < RECOMMENDED_SUCCESS_THRESHOLD:
        blockers.append("holdout_sample_cannot_prove_recommended_success_threshold")
    if total_bound < RECOMMENDED_PROTECTION_THRESHOLD:
        blockers.append(
            "fixed_set_cannot_prove_recommended_protection_threshold"
        )
    if SUMMARY_SCHEMA != READY_CALIBRATION_SUMMARY_SCHEMA:
        blockers.append("calibration_summary_v2_scorer_missing")
    if (
        calibration_summary.get("schema_version")
        != READY_CALIBRATION_SUMMARY_SCHEMA
        or calibration_summary.get("calibration_verdict") != READY_FOR_HOLDOUT
    ):
        blockers.append("current_calibration_not_ready_for_holdout")
    if missing_groups:
        blockers.append("required_problem_group_coverage_incomplete")
    if local_repair_count <= 0:
        blockers.append("local_repair_evidence_missing")
    if unknown_cost_attempts:
        blockers.append("cost_evidence_incomplete")
    if (
        replay_gate.get("scope") != "production"
        or replay_policy.get("recommendation_scope")
        != "production_runtime_disposition"
    ):
        blockers.append("production_policy_freeze_missing")
    blockers.extend(
        [
            "production_threshold_profile_missing",
            "holdout_freeze_missing",
            "fresh_external_authorization_required",
            "paid_cost_envelope_unfrozen",
        ]
    )

    return {
        "schema_version": READINESS_SCHEMA,
        "conclusion": "BLOCKED_BEFORE_PAID_RUN",
        "execution_effect": {
            "provider_calls_made": 0,
            "paid_outputs_generated": 0,
            "supplier_cost_cny": 0,
            "images_generated": 0,
        },
        "frozen_inputs": dict(sorted(input_hashes.items())),
        "fixed_set": fixed_set,
        "recommended_production_thresholds": {
            "success_rate": RECOMMENDED_SUCCESS_THRESHOLD,
            "protection_rate": RECOMMENDED_PROTECTION_THRESHOLD,
            "confidence": 0.95,
            "confidence_side": "lower",
        },
        "current_calibration": {
            "summary_schema_version": calibration_summary.get("schema_version"),
            "scorer_schema_version": SUMMARY_SCHEMA,
            "required_summary_schema_version": READY_CALIBRATION_SUMMARY_SCHEMA,
            "verdict": calibration_summary.get("calibration_verdict"),
            "output_count": calibration_summary.get("frozen_inputs", {}).get(
                "output_count"
            ),
            "summary_blockers": calibration_summary.get("blockers"),
            "missing_required_problem_groups": missing_groups,
            "local_repair_candidate_count": local_repair_count,
            "unknown_cost_attempts": unknown_cost_attempts,
        },
        "conservative_replay": {
            "schema_version": conservative_replay.get("schema_version"),
            "scope": replay_gate.get("scope"),
            "verdict": replay_gate.get("verdict"),
            "ready_for_holdout": replay_gate.get("ready_for_holdout"),
            "stage_c_admission_decision": replay_gate.get(
                "stage_c_admission_decision"
            ),
            "recommendation_scope": replay_policy.get("recommendation_scope"),
            "recommendation_counts": conservative_replay.get(
                "recommendation_counts"
            ),
        },
        "holdout_gate_contract": {
            "required_summary_schema_version": READY_CALIBRATION_SUMMARY_SCHEMA,
            "required_summary_verdict": READY_FOR_HOLDOUT,
            "required_freeze_schema_version": CALIBRATION_FREEZE_SCHEMA,
            "distinct_approver_count": 2,
        },
        "authorization": {
            "d6b_authorization_reusable": False,
            "fresh_external_data_authorization_present": False,
            "paid_cost_envelope_frozen": False,
        },
        "sample_observations": {
            "calibration_output_count": split_outputs.get("calibration", 0),
            "holdout_output_count": split_outputs.get("holdout", 0),
            "even_perfect_results_meet_success_threshold": {
                "calibration": calibration_bound
                >= RECOMMENDED_SUCCESS_THRESHOLD,
                "holdout": holdout_bound >= RECOMMENDED_SUCCESS_THRESHOLD,
            },
            "even_perfect_fixed_set_meets_protection_threshold": total_bound
            >= RECOMMENDED_PROTECTION_THRESHOLD,
        },
        "blockers": sorted(set(blockers)),
        "next_decisions": [
            "freeze_release_tier_automatic_or_manual_review",
            "expand_to_design_minimum_or_approve_lower_scope_boundary",
            "freeze_latency_cost_no_result_and_quality_thresholds",
            "implement_versioned_runtime_policy_summary_v2_and_freeze_tooling",
            "obtain_fresh_external_authorization_only_after_all_prepaid_gates_pass",
        ],
    }


def write_readiness_report(
    *,
    manifest_path: Path,
    calibration_summary_path: Path,
    conservative_replay_path: Path,
    expected_manifest_sha256: str,
    expected_calibration_summary_sha256: str,
    expected_conservative_replay_sha256: str,
    output_path: Path,
) -> dict[str, Any]:
    if output_path.exists():
        raise D6CReadinessError(f"拒绝覆盖已有 readiness 报告: {output_path}")

    input_hashes = {
        "manifest_sha256": _verify_hash(
            manifest_path,
            expected_manifest_sha256,
            "manifest",
        ),
        "calibration_summary_sha256": _verify_hash(
            calibration_summary_path,
            expected_calibration_summary_sha256,
            "calibration summary",
        ),
        "conservative_replay_sha256": _verify_hash(
            conservative_replay_path,
            expected_conservative_replay_sha256,
            "conservative replay",
        ),
    }
    report = build_readiness_report(
        manifest=_read_json(manifest_path, "manifest"),
        calibration_summary=_read_json(
            calibration_summary_path,
            "calibration summary",
        ),
        conservative_replay=_read_json(
            conservative_replay_path,
            "conservative replay",
        ),
        input_hashes=input_hashes,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return report


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--calibration-summary", type=Path, required=True)
    parser.add_argument("--conservative-replay", type=Path, required=True)
    parser.add_argument("--expected-manifest-sha256", required=True)
    parser.add_argument("--expected-calibration-summary-sha256", required=True)
    parser.add_argument("--expected-conservative-replay-sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    report = write_readiness_report(
        manifest_path=args.manifest,
        calibration_summary_path=args.calibration_summary,
        conservative_replay_path=args.conservative_replay,
        expected_manifest_sha256=args.expected_manifest_sha256,
        expected_calibration_summary_sha256=(
            args.expected_calibration_summary_sha256
        ),
        expected_conservative_replay_sha256=(
            args.expected_conservative_replay_sha256
        ),
        output_path=args.out,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
