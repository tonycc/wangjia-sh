"""SHADOW-001 评测聚合与内容寻址 canonical report（步骤 2 封存绑定部分）。

从 run 的 case 原始证据复算 ``ShadowDecisionInput``，调用 ``classify_decision``
得到 GO/EXTEND/NO_GO 与稳定 reason 码，并生成内容寻址的 canonical report。封存
时决策与报告 hash 均由此推导，调用方不得另行传入（#3）。

全部为确定性计算：case 按 id 排序、reason 排序、canonical JSON + SHA-256；时间
戳、签名 URL、对象绝对路径不进入报告 hash（§2.3）。
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import models as db_models
from app.domains.shadow.metrics import (
    ShadowDecisionInput,
    classify_decision,
    p95_nearest_rank,
)
from app.domains.shadow.schemas import (
    ShadowCaseStatus,
    ShadowEvaluationConfigV1,
    ShadowEvaluationDecision,
)
from app.integrations.scene_renderer.canonical import canonical_json_bytes, sha256_hex

REPORT_SCHEMA_VERSION = 1

# eligible 终态：通过 eligibility 且跑出结果的 case（INELIGIBLE/CANCELLED 不入分母）。
_ELIGIBLE_STATUSES: tuple[str, ...] = (
    ShadowCaseStatus.COMPLETE.value,
    ShadowCaseStatus.FAILED_SHADOW.value,
)


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 1:
        return float(ordered[mid])
    return float((ordered[mid - 1] + ordered[mid]) / 2.0)


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    return float(sum(values) / len(values))


def _blind_eval_scorers(be: Any) -> list[dict] | None:
    """提取结构化盲评评分人列表；结构不合法返回 None。"""
    if not isinstance(be, dict):
        return None
    scorers = be.get("scorers")
    if not isinstance(scorers, list) or not scorers:
        return None
    return scorers


def _case_blind_eval_disadvantage(case: db_models.ShadowEvaluationCase) -> float | None:
    """单 case 美观劣势 = mean(ai_score) - mean(pbr_score)（按评分人配对）；正值=新链更差。"""
    scorers = _blind_eval_scorers(case.blind_eval_score_json)
    if not scorers:
        return None
    ai_scores: list[float] = []
    pbr_scores: list[float] = []
    for scorer in scorers:
        if not isinstance(scorer, dict):
            return None
        ai = scorer.get("ai_score")
        pbr = scorer.get("pbr_score")
        if isinstance(ai, bool) or not isinstance(ai, (int, float)):
            return None
        if isinstance(pbr, bool) or not isinstance(pbr, (int, float)):
            return None
        ai_scores.append(float(ai))
        pbr_scores.append(float(pbr))
    ai_mean = _mean(ai_scores)
    pbr_mean = _mean(pbr_scores)
    if ai_mean is None or pbr_mean is None:
        return None
    return ai_mean - pbr_mean


def load_run_cases(
    db: Session, run: db_models.ShadowEvaluationRun
) -> list[db_models.ShadowEvaluationCase]:
    return list(
        db.scalars(
            select(db_models.ShadowEvaluationCase).where(
                db_models.ShadowEvaluationCase.run_id == run.id
            )
        )
    )


def aggregate_run_metrics(
    db: Session, run: db_models.ShadowEvaluationRun, config: ShadowEvaluationConfigV1
) -> ShadowDecisionInput:
    """从 run 的 eligible case 原始证据复算聚合指标（§4.3）。"""
    cases = load_run_cases(db, run)
    eligible = [c for c in cases if c.status in _ELIGIBLE_STATUSES]
    total = len(eligible)
    per_room = Counter(c.room_type for c in eligible)

    success_pbr = sum(1 for c in eligible if c.pbr_success)
    success_ai = sum(1 for c in eligible if c.ai_success)

    pbr_durations = [
        c.pbr_duration_ms / 1000.0
        for c in eligible
        if c.pbr_duration_ms is not None
    ]
    ai_durations = [
        c.ai_duration_ms / 1000.0 for c in eligible if c.ai_duration_ms is not None
    ]

    ai_costs = [
        float(c.ai_cost)
        for c in eligible
        if c.ai_cost is not None and not c.ai_cost_unknown
    ]
    pbr_costs = [
        float(c.pbr_cost)
        for c in eligible
        if c.pbr_cost is not None and not c.pbr_cost_unknown
    ]
    unknown_cost_count = sum(
        1 for c in eligible if c.ai_cost_unknown or c.pbr_cost_unknown
    )

    # 结构硬门槛（#3）：区分明确 FAIL 与 unknown（基础设施失败）。
    # - 有明确 False → 通过率 <1.0（判 NO_GO）；
    # - 无 False 但有 None（unknown）→ None（missing evidence，判 EXTEND）；
    # - 全部 True → 1.0。
    known_structure = [c for c in eligible if c.pbr_structure_passed is not None]
    structure_true = sum(1 for c in known_structure if c.pbr_structure_passed)
    structure_explicit_fail = len(known_structure) - structure_true > 0
    structure_has_unknown = len(known_structure) < len(eligible)
    if not eligible:
        structure_hard_pass_rate = None
    elif structure_explicit_fail:
        structure_hard_pass_rate = structure_true / len(known_structure)
    elif structure_has_unknown:
        structure_hard_pass_rate = None
    else:
        structure_hard_pass_rate = 1.0

    # 时延缺失计数（#4）：任一臂缺时长的 eligible case 都使 P95 不完整。
    latency_unknown_count = sum(
        1
        for c in eligible
        if c.pbr_duration_ms is None or c.ai_duration_ms is None
    )

    # 美观盲评劣势（仅 COMPLETE case 有盲评证据）。
    overall_disadvantages: list[float] = []
    per_room_disadvantages: dict[str, list[float]] = defaultdict(list)
    for c in eligible:
        if c.status != ShadowCaseStatus.COMPLETE.value:
            continue
        disadvantage = _case_blind_eval_disadvantage(c)
        if disadvantage is None:
            continue
        overall_disadvantages.append(disadvantage)
        if c.room_type is not None:
            per_room_disadvantages[c.room_type].append(disadvantage)

    return ShadowDecisionInput(
        total_eligible=total,
        per_room_eligible=dict(per_room),
        isolation_violated=bool(run.isolation_violated),
        structure_hard_pass_rate=structure_hard_pass_rate,
        fixture_regression_pass_rate=(
            float(run.fixture_regression_pass_rate)
            if run.fixture_regression_pass_rate is not None
            else None
        ),
        success_pbr=success_pbr,
        success_ai=success_ai,
        success_total=total,
        latency_p95_pbr=p95_nearest_rank(pbr_durations),
        latency_p95_ai=p95_nearest_rank(ai_durations),
        latency_unknown_count=latency_unknown_count,
        cost_median_pbr=_median(pbr_costs),
        cost_median_ai=_median(ai_costs),
        cost_p95_pbr=p95_nearest_rank(pbr_costs),
        cost_p95_ai=p95_nearest_rank(ai_costs),
        unknown_cost_ratio=(unknown_cost_count / total) if total else 0.0,
        aesthetic_overall_disadvantage=_mean(overall_disadvantages),
        aesthetic_per_room_disadvantage={
            room_type: _mean(values)  # type: ignore[misc]
            for room_type, values in per_room_disadvantages.items()
        },
    )


def compute_run_decision(
    db: Session, run: db_models.ShadowEvaluationRun, config: ShadowEvaluationConfigV1
) -> tuple[ShadowDecisionInput, ShadowEvaluationDecision, list[str]]:
    metrics = aggregate_run_metrics(db, run, config)
    decision, reasons = classify_decision(metrics, config)
    return metrics, decision, reasons


def _case_summary(case: db_models.ShadowEvaluationCase) -> dict[str, Any]:
    return {
        "case_id": case.id,
        "snapshot_hash": case.snapshot_hash,
        "room_type": case.room_type,
        "status": case.status,
        "ineligible_reason": case.ineligible_reason,
        "terminal_reason": case.terminal_reason,
        "ai_attempt_id": case.ai_attempt_id,
        "ai_asset_id": case.ai_asset_id,
        "ai_success": case.ai_success,
        "ai_duration_ms": case.ai_duration_ms,
        "ai_cost": str(case.ai_cost) if case.ai_cost is not None else None,
        "ai_cost_unknown": case.ai_cost_unknown,
        "pbr_render_attempt_id": case.pbr_render_attempt_id,
        "pbr_quality_attempt_id": case.pbr_quality_attempt_id,
        "pbr_asset_id": case.pbr_asset_id,
        "pbr_quality_report_hash": case.pbr_quality_report_hash,
        "pbr_structure_passed": case.pbr_structure_passed,
        "pbr_success": case.pbr_success,
        "pbr_duration_ms": case.pbr_duration_ms,
        "pbr_gpu_seconds": (
            str(case.pbr_gpu_seconds) if case.pbr_gpu_seconds is not None else None
        ),
        "pbr_cost": str(case.pbr_cost) if case.pbr_cost is not None else None,
        "pbr_cost_unknown": case.pbr_cost_unknown,
        # 封存前已校验结构；这里仍白名单投影，防止直接 DB 写入的额外字段进入报告。
        "blind_eval": _blind_eval_summary(case.blind_eval_score_json),
    }


def _blind_eval_summary(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    scorers = value.get("scorers")
    if not isinstance(scorers, list):
        return None
    normalized_scorers = []
    for scorer in scorers:
        if not isinstance(scorer, dict):
            return None
        normalized_scorers.append(
            {
                "scorer_id": scorer.get("scorer_id"),
                "ai_score": scorer.get("ai_score"),
                "pbr_score": scorer.get("pbr_score"),
            }
        )
    return {
        "rubric_version": value.get("rubric_version"),
        "randomization_seed": value.get("randomization_seed"),
        "sealed": value.get("sealed"),
        "scorers": normalized_scorers,
    }


def build_canonical_report(
    *,
    run: db_models.ShadowEvaluationRun,
    config: ShadowEvaluationConfigV1,
    metrics: ShadowDecisionInput,
    decision: ShadowEvaluationDecision,
    reasons: list[str],
    cases: list[db_models.ShadowEvaluationCase],
) -> tuple[dict[str, Any], bytes, str]:
    """生成内容寻址的 canonical report 及其 SHA-256 hash。

    不含时间戳、签名 URL、对象绝对路径；case 按 id 排序、reason 排序，保证同一
    证据复算得到相同 bytes/hash（§2.3）。
    """
    status_counts = Counter(c.status for c in cases)
    ordered_cases = sorted(cases, key=lambda c: c.id)
    report: dict[str, Any] = {
        "report_schema_version": REPORT_SCHEMA_VERSION,
        "run_id": run.id,
        "tenant_id": run.tenant_id,
        "config_hash": run.config_hash,
        "config": config.model_dump(mode="json"),
        "metrics": metrics.model_dump(mode="json"),
        "decision": decision.value,
        "reason_codes": sorted(reasons),
        "evidence": {
            "isolation": {
                "verified": run.isolation_verified,
                "violated": run.isolation_violated,
                "evidence_hash": run.isolation_evidence_hash,
            },
            "fixture_regression": {
                "pass_rate": (
                    str(run.fixture_regression_pass_rate)
                    if run.fixture_regression_pass_rate is not None
                    else None
                ),
                "report_hash": run.fixture_regression_report_hash,
            },
        },
        "counts": {
            "total_candidates": len(cases),
            "eligible": sum(c.status in _ELIGIBLE_STATUSES for c in cases),
            "excluded": sum(
                c.status == ShadowCaseStatus.INELIGIBLE.value for c in cases
            ),
            "by_status": dict(status_counts),
        },
        "cases": [_case_summary(c) for c in ordered_cases],
    }
    canonical = canonical_json_bytes(report)
    return report, canonical, sha256_hex(canonical)


def report_object_path_for(config_hash: str, report_hash: str) -> str:
    """内容寻址对象路径（由 hash 推导，非调用方任意指定）。"""
    return f"eval/results/{config_hash}/{report_hash}.json"
