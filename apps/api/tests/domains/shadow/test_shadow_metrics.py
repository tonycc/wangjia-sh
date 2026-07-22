"""SHADOW-001 可复算指标纯函数与 GO/EXTEND/NO_GO 决策分类测试。"""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from app.domains.shadow.metrics import (
    REASON_AESTHETIC_OVERALL_DISADVANTAGE,
    REASON_AESTHETIC_PER_ROOM_DISADVANTAGE,
    REASON_COST_MEDIAN_HIGHER,
    REASON_COST_P95_HIGHER,
    REASON_FIXTURE_REGRESSION_BELOW_MIN,
    REASON_INSUFFICIENT_PER_ROOM_SAMPLE,
    REASON_INSUFFICIENT_TOTAL_SAMPLE,
    REASON_ISOLATION_VIOLATED,
    REASON_LATENCY_ABOVE_ABSOLUTE_SLA,
    REASON_LATENCY_RATIO_TOO_HIGH,
    REASON_MISSING_EVIDENCE,
    REASON_STRUCTURE_HARD_PASS_BELOW_MIN,
    REASON_SUCCESS_RATE_DIFF_BELOW_MIN,
    REASON_UNKNOWN_COST_RATIO_TOO_HIGH,
    ShadowDecisionInput,
    classify_decision,
    p95_nearest_rank,
    proportion_diff_ci_95,
    success_rate,
)
from app.domains.shadow.schemas import ShadowEvaluationDecision, default_shadow_config

CONFIG = default_shadow_config()


# ---------------------------------------------------------------------------
# P95 nearest-rank
# ---------------------------------------------------------------------------


def test_p95_nearest_rank_100_values():
    # rank = ceil(0.95 * 100) = 95 → 第 95 个（升序）= 95
    assert p95_nearest_rank([float(i) for i in range(1, 101)]) == 95.0


def test_p95_nearest_rank_20_values():
    # rank = ceil(0.95 * 20) = 19 → 第 19 个 = 19
    assert p95_nearest_rank([float(i) for i in range(1, 21)]) == 19.0


def test_p95_single_value():
    assert p95_nearest_rank([42.0]) == 42.0


def test_p95_empty_is_none_not_zero():
    assert p95_nearest_rank([]) is None


def test_p95_filters_non_finite():
    assert p95_nearest_rank([1.0, float("nan"), float("inf"), 2.0]) == 2.0
    assert p95_nearest_rank([float("nan")]) is None


# ---------------------------------------------------------------------------
# success rate & proportion diff CI
# ---------------------------------------------------------------------------


def test_success_rate_zero_total_is_none():
    assert success_rate(0, 0) is None


def test_success_rate_basic():
    assert success_rate(5, 10) == 0.5


def test_proportion_diff_ci_insufficient_is_none():
    assert proportion_diff_ci_95(0, 0, 5, 10) is None


def test_proportion_diff_ci_equal_proportions_zero_diff():
    diff, lower, upper = proportion_diff_ci_95(50, 100, 50, 100)
    assert diff == 0.0
    assert lower < 0 < upper


def test_proportion_diff_ci_negative_diff():
    diff, lower, upper = proportion_diff_ci_95(40, 100, 60, 100)
    assert diff == pytest.approx(-0.2)
    assert lower < diff < upper


# ---------------------------------------------------------------------------
# Decision classifier
# ---------------------------------------------------------------------------


def passing_metrics() -> ShadowDecisionInput:
    """构造一个满足全部门槛、应判 GO 的聚合指标快照。"""
    return ShadowDecisionInput(
        total_eligible=60,
        per_room_eligible={"living_room": 30, "bedroom": 30},
        isolation_violated=False,
        structure_hard_pass_rate=1.0,
        fixture_regression_pass_rate=1.0,
        success_pbr=60,
        success_ai=60,
        success_total=60,
        latency_p95_pbr=50.0,
        latency_p95_ai=50.0,
        cost_median_pbr=1.0,
        cost_median_ai=1.5,
        cost_p95_pbr=1.2,
        cost_p95_ai=1.8,
        unknown_cost_ratio=0.0,
        aesthetic_overall_disadvantage=0.0,
        aesthetic_per_room_disadvantage={"living_room": 0.0, "bedroom": 0.0},
    )


def test_go_when_all_thresholds_met():
    decision, reasons = classify_decision(passing_metrics(), CONFIG)
    assert decision is ShadowEvaluationDecision.GO
    assert reasons == []


def test_no_go_when_isolation_violated():
    m = passing_metrics()
    m.isolation_violated = True
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.NO_GO
    assert REASON_ISOLATION_VIOLATED in reasons


def test_no_go_when_structure_hard_pass_below_min():
    m = passing_metrics()
    m.structure_hard_pass_rate = 0.98
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.NO_GO
    assert REASON_STRUCTURE_HARD_PASS_BELOW_MIN in reasons


def test_no_go_when_fixture_regression_below_min():
    m = passing_metrics()
    m.fixture_regression_pass_rate = 0.99
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.NO_GO
    assert REASON_FIXTURE_REGRESSION_BELOW_MIN in reasons


def test_hard_gate_takes_precedence_over_insufficient_sample():
    # 隔离失败 + 样本不足 → 仍为 NO_GO（硬门槛优先）。
    m = passing_metrics()
    m.isolation_violated = True
    m.total_eligible = 10
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.NO_GO
    assert REASON_ISOLATION_VIOLATED in reasons


def test_extend_when_total_sample_insufficient():
    m = passing_metrics()
    # total=59（<60），分母与每空间之和同步收敛到 59。
    m.total_eligible = 59
    m.success_total = 59
    m.success_pbr = 59
    m.success_ai = 59
    m.per_room_eligible = {"living_room": 30, "bedroom": 29}
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.EXTEND
    assert REASON_INSUFFICIENT_TOTAL_SAMPLE in reasons


def test_extend_when_per_room_sample_insufficient():
    m = passing_metrics()
    # total=60 达标，但 bedroom=29（<30）→ 仅每空间不足。
    m.per_room_eligible = {"living_room": 31, "bedroom": 29}
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.EXTEND
    assert REASON_INSUFFICIENT_PER_ROOM_SAMPLE in reasons
    assert REASON_INSUFFICIENT_TOTAL_SAMPLE not in reasons


def test_extend_when_unknown_cost_ratio_too_high():
    m = passing_metrics()
    m.unknown_cost_ratio = 0.06
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.EXTEND
    assert REASON_UNKNOWN_COST_RATIO_TOO_HIGH in reasons


def test_extend_when_evidence_missing():
    m = passing_metrics()
    m.latency_p95_pbr = None
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.EXTEND
    assert REASON_MISSING_EVIDENCE in reasons


def test_missing_structure_evidence_is_extend_not_go():
    # 结构证据缺失不能 GO（即便其它门槛都满足）。
    m = passing_metrics()
    m.structure_hard_pass_rate = None
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.EXTEND
    assert REASON_MISSING_EVIDENCE in reasons


def test_extend_when_success_rate_diff_below_min():
    m = passing_metrics()
    # 新链 54/60=0.90，旧链 60/60=1.0，diff=-0.10 < -0.05
    m.success_pbr = 54
    m.success_ai = 60
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.EXTEND
    assert REASON_SUCCESS_RATE_DIFF_BELOW_MIN in reasons


def test_success_rate_diff_within_tolerance_is_go():
    m = passing_metrics()
    # diff = 58/60 - 1.0 ≈ -0.0333，在 >= -0.05 容差内 → 不触发。
    # （不用 57/60：其浮点值略小于 -0.05，无法精确表达边界。）
    m.success_pbr = 58
    m.success_ai = 60
    decision, _ = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.GO


def test_extend_when_latency_ratio_too_high():
    m = passing_metrics()
    m.latency_p95_pbr = 66.0  # 66/50 = 1.32 > 1.20
    m.latency_p95_ai = 50.0
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.EXTEND
    assert REASON_LATENCY_RATIO_TOO_HIGH in reasons


def test_extend_when_latency_above_absolute_sla():
    m = passing_metrics()
    m.latency_p95_pbr = 95.0  # > 90s SLA
    m.latency_p95_ai = 95.0  # ratio 1.0 ok, but abs fails
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.EXTEND
    assert REASON_LATENCY_ABOVE_ABSOLUTE_SLA in reasons


def test_extend_when_cost_median_higher():
    m = passing_metrics()
    m.cost_median_pbr = 2.0
    m.cost_median_ai = 1.5
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.EXTEND
    assert REASON_COST_MEDIAN_HIGHER in reasons


def test_extend_when_cost_p95_higher():
    m = passing_metrics()
    m.cost_p95_pbr = 2.5
    m.cost_p95_ai = 1.8
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.EXTEND
    assert REASON_COST_P95_HIGHER in reasons


def test_extend_when_aesthetic_overall_disadvantage():
    m = passing_metrics()
    m.aesthetic_overall_disadvantage = 0.35  # > 0.30
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.EXTEND
    assert REASON_AESTHETIC_OVERALL_DISADVANTAGE in reasons


def test_extend_when_aesthetic_per_room_disadvantage():
    m = passing_metrics()
    m.aesthetic_per_room_disadvantage = {"living_room": 0.55, "bedroom": 0.0}
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.EXTEND
    assert REASON_AESTHETIC_PER_ROOM_DISADVANTAGE in reasons


def test_aesthetic_advantage_is_not_disadvantage():
    # 新链更好（劣势为负）不应触发。
    m = passing_metrics()
    m.aesthetic_overall_disadvantage = -0.5
    decision, _ = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.GO


def test_classifier_is_deterministic():
    m = passing_metrics()
    assert classify_decision(m, CONFIG) == classify_decision(m, CONFIG)


def test_decision_input_forbids_extra_fields():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ShadowDecisionInput(total_eligible=1, bogus="x")  # type: ignore[call-arg]


def test_z_constant_is_95_percent():
    from app.domains.shadow.metrics import PROPORTION_DIFF_Z_95

    assert PROPORTION_DIFF_Z_95 == pytest.approx(1.959963984540054)
    assert math.isfinite(PROPORTION_DIFF_Z_95)


# ---------------------------------------------------------------------------
# 非法输入在模型层即被拒绝（#2：NaN/Inf、越界、成功数>总数）
# ---------------------------------------------------------------------------


def test_rejects_nan_structure_rate():
    with pytest.raises(ValidationError):
        ShadowDecisionInput(total_eligible=60, structure_hard_pass_rate=float("nan"))


def test_rejects_inf_latency():
    with pytest.raises(ValidationError):
        ShadowDecisionInput(total_eligible=60, latency_p95_pbr=float("inf"))


def test_rejects_negative_cost():
    with pytest.raises(ValidationError):
        ShadowDecisionInput(total_eligible=60, cost_median_pbr=-1.0)


def test_rejects_rate_above_one():
    with pytest.raises(ValidationError):
        ShadowDecisionInput(total_eligible=60, structure_hard_pass_rate=1.5)


def test_rejects_non_finite_per_room_aesthetic():
    with pytest.raises(ValidationError):
        ShadowDecisionInput(
            total_eligible=60,
            aesthetic_per_room_disadvantage={"living_room": float("nan")},
        )


def test_rejects_success_exceeding_total():
    with pytest.raises(ValidationError):
        ShadowDecisionInput(
            total_eligible=60, success_pbr=61, success_ai=60, success_total=60
        )


def test_rejects_per_room_exceeding_total():
    with pytest.raises(ValidationError):
        ShadowDecisionInput(
            total_eligible=60, per_room_eligible={"living_room": 61}
        )


def test_rejects_success_total_smaller_than_eligible():
    # 审核复现：60 eligible 但成功率分母仅 1，不得构造（更不得 GO）。
    with pytest.raises(ValidationError):
        ShadowDecisionInput(
            total_eligible=60,
            per_room_eligible={"living_room": 30, "bedroom": 30},
            success_pbr=1,
            success_ai=1,
            success_total=1,
        )


def test_rejects_success_total_larger_than_eligible():
    with pytest.raises(ValidationError):
        ShadowDecisionInput(
            total_eligible=60,
            per_room_eligible={"living_room": 30, "bedroom": 30},
            success_pbr=60,
            success_ai=60,
            success_total=61,
        )


def test_rejects_per_room_sum_not_equal_eligible():
    # 每空间之和（20）≠ eligible 总数（60）。
    with pytest.raises(ValidationError):
        ShadowDecisionInput(
            total_eligible=60,
            per_room_eligible={"living_room": 10, "bedroom": 10},
            success_pbr=60,
            success_ai=60,
            success_total=60,
        )


def test_all_nan_metrics_cannot_be_constructed():
    # 审核复现：关键指标全 NaN 时不得返回 GO——现在根本无法构造该输入。
    nan = float("nan")
    with pytest.raises(ValidationError):
        ShadowDecisionInput(
            total_eligible=60,
            structure_hard_pass_rate=nan,
            fixture_regression_pass_rate=nan,
            latency_p95_pbr=nan,
            latency_p95_ai=nan,
            cost_median_pbr=nan,
            cost_p95_ai=nan,
            aesthetic_overall_disadvantage=nan,
        )


# ---------------------------------------------------------------------------
# 每空间盲评缺失 → EXTEND（#2）
# ---------------------------------------------------------------------------


def test_extend_when_per_room_aesthetic_missing():
    m = passing_metrics()
    m.aesthetic_per_room_disadvantage = {}  # 整体有、每空间缺失
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.EXTEND
    assert REASON_MISSING_EVIDENCE in reasons


def test_extend_when_one_room_aesthetic_missing():
    m = passing_metrics()
    m.aesthetic_per_room_disadvantage = {"living_room": 0.0}  # 缺 bedroom
    decision, reasons = classify_decision(m, CONFIG)
    assert decision is ShadowEvaluationDecision.EXTEND
    assert REASON_MISSING_EVIDENCE in reasons
