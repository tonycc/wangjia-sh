"""SHADOW-001 可复算指标的纯函数实现。

这些函数承载 ``MetricFormulaConfigV1`` / ``StatsConfigV1`` 冻结标识符对应的
确定性算法。全部为纯函数：不读数据库、当前时间、随机数或外部服务。同一
config hash 下，从纳入报告的 case 原始证据复算必须得到相同结果（§2.3）。

缺失值策略：``unknown`` 独立统计，绝不按 0 计（§2.3, §4.3）。
"""

from __future__ import annotations

import math

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.shadow.schemas import (
    ShadowEvaluationConfigV1,
    ShadowEvaluationDecision,
)

# 95% 置信水平的标准正态临界值（冻结，避免运行时查表引入平台差异）。
PROPORTION_DIFF_Z_95 = 1.959963984540054


# ---------------------------------------------------------------------------
# Decision reason codes (stable, report-bound)
# ---------------------------------------------------------------------------

# 硬门槛 → NO_GO
REASON_ISOLATION_VIOLATED = "isolation_violated"
REASON_STRUCTURE_HARD_PASS_BELOW_MIN = "structure_hard_pass_below_min"
REASON_FIXTURE_REGRESSION_BELOW_MIN = "fixture_regression_below_min"

# 样本 / 证据 → EXTEND
REASON_INSUFFICIENT_TOTAL_SAMPLE = "insufficient_total_sample"
REASON_INSUFFICIENT_PER_ROOM_SAMPLE = "insufficient_per_room_sample"
REASON_UNKNOWN_COST_RATIO_TOO_HIGH = "unknown_cost_ratio_too_high"
REASON_MISSING_EVIDENCE = "missing_evidence"

# 非硬门槛未达标 → EXTEND
REASON_SUCCESS_RATE_DIFF_BELOW_MIN = "success_rate_diff_below_min"
REASON_LATENCY_RATIO_TOO_HIGH = "latency_ratio_too_high"
REASON_LATENCY_ABOVE_ABSOLUTE_SLA = "latency_above_absolute_sla"
REASON_COST_MEDIAN_HIGHER = "cost_median_higher"
REASON_COST_P95_HIGHER = "cost_p95_higher"
REASON_AESTHETIC_OVERALL_DISADVANTAGE = "aesthetic_overall_disadvantage"
REASON_AESTHETIC_PER_ROOM_DISADVANTAGE = "aesthetic_per_room_disadvantage"


# ---------------------------------------------------------------------------
# P95 nearest-rank (§4.3)
# ---------------------------------------------------------------------------


def p95_nearest_rank(values: list[float]) -> float | None:
    """固定 nearest-rank P95：升序排序后取 rank=ceil(0.95*N) 的值（1-based）。

    空列表返回 None（不可判定，不得返回 0）。含非有限值视为证据缺失，调用方
    应提前过滤并在分母说明。
    """
    finite = [v for v in values if math.isfinite(v)]
    if not finite:
        return None
    ordered = sorted(finite)
    n = len(ordered)
    rank = math.ceil(0.95 * n)
    rank = max(1, min(rank, n))
    return float(ordered[rank - 1])


def success_rate(successes: int, total: int) -> float | None:
    """臂成功率。total=0 返回 None（不可判定），不按 0 计。"""
    if total <= 0:
        return None
    return successes / total


def proportion_diff_ci_95(
    successes_new: int,
    total_new: int,
    successes_old: int,
    total_old: int,
) -> tuple[float, float, float] | None:
    """两比例差值 (new - old) 的正态近似 95% 置信区间（冻结方法）。

    返回 (diff, lower, upper)。任一分母不足返回 None（不可判定）。
    """
    p_new = success_rate(successes_new, total_new)
    p_old = success_rate(successes_old, total_old)
    if p_new is None or p_old is None:
        return None
    diff = p_new - p_old
    se = math.sqrt(
        p_new * (1 - p_new) / total_new + p_old * (1 - p_old) / total_old
    )
    return (diff, diff - PROPORTION_DIFF_Z_95 * se, diff + PROPORTION_DIFF_Z_95 * se)


# ---------------------------------------------------------------------------
# Decision input & classifier (§4.4)
# ---------------------------------------------------------------------------


class ShadowDecisionInput(BaseModel):
    """从 eligible case 原始证据复算得到的聚合指标快照。

    ``None`` 表示该指标缺失/不可判定（unknown），分类器据此判 EXTEND，绝不
    当作 0 或达标。所有数值字段拒绝 ``NaN/Inf``（Pydantic ``allow_inf_nan=
    False``），比例约束在 [0,1]，非负量约束 >= 0；非法输入在构造时即报错，
    不会进入分类器（§2.3）。aesthetic_* 为「旧 - 新」劣势值，正值表示新链更差，
    可为负（新链更好），但必须有限。
    """

    model_config = ConfigDict(extra="forbid")

    # 样本量
    total_eligible: int = Field(ge=0)
    per_room_eligible: dict[str, int] = Field(default_factory=dict)

    # 隔离硬门槛
    isolation_violated: bool = False

    # 结构硬门槛（PBR 臂）
    structure_hard_pass_rate: float | None = Field(
        default=None, ge=0, le=1, allow_inf_nan=False
    )
    fixture_regression_pass_rate: float | None = Field(
        default=None, ge=0, le=1, allow_inf_nan=False
    )

    # 成功率（两臂配对）
    success_pbr: int = Field(ge=0)
    success_ai: int = Field(ge=0)
    success_total: int = Field(ge=0)

    # 时延 P95（秒）
    latency_p95_pbr: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    latency_p95_ai: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    # 时延缺失的 eligible case 数（#4）：>0 表示 P95 由不完整子集得出，判 EXTEND。
    latency_unknown_count: int = Field(default=0, ge=0)

    # 成本
    cost_median_pbr: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    cost_median_ai: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    cost_p95_pbr: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    cost_p95_ai: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    unknown_cost_ratio: float = Field(default=0.0, ge=0, le=1, allow_inf_nan=False)

    # 美观盲评劣势（旧 - 新），正值=新链更差；必须有限，可为负。
    aesthetic_overall_disadvantage: float | None = Field(
        default=None, allow_inf_nan=False
    )
    aesthetic_per_room_disadvantage: dict[str, float] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_consistency(self) -> ShadowDecisionInput:
        # 成功数不得超过配对总数，否则比例与置信区间无意义。
        if self.success_pbr > self.success_total:
            raise ValueError("success_pbr exceeds success_total")
        if self.success_ai > self.success_total:
            raise ValueError("success_ai exceeds success_total")
        # 成功率分母必须覆盖全部 eligible 样本（#4）：决策时所有 eligible case
        # 均应两臂终态，分母小于 eligible 即证据不完整，不得据此判 GO。
        if self.success_total != self.total_eligible:
            raise ValueError(
                f"success_total ({self.success_total}) must equal "
                f"total_eligible ({self.total_eligible})"
            )
        # 每空间样本数不得超过总 eligible。
        for room_type, count in self.per_room_eligible.items():
            if count < 0:
                raise ValueError(f"per_room_eligible[{room_type}] is negative")
            if count > self.total_eligible:
                raise ValueError(
                    f"per_room_eligible[{room_type}] exceeds total_eligible"
                )
        # 每空间样本之和必须等于 eligible 总数（#4）：防止以不完整分层冒充全样本。
        per_room_sum = sum(self.per_room_eligible.values())
        if per_room_sum != self.total_eligible:
            raise ValueError(
                f"sum(per_room_eligible) ({per_room_sum}) must equal "
                f"total_eligible ({self.total_eligible})"
            )
        # 每空间盲评劣势必须有限（dict 值无法用 Field 约束，显式校验）。
        for room_type, value in self.aesthetic_per_room_disadvantage.items():
            if not math.isfinite(value):
                raise ValueError(
                    f"aesthetic_per_room_disadvantage[{room_type}] is non-finite"
                )
        return self


def classify_decision(
    metrics: ShadowDecisionInput, config: ShadowEvaluationConfigV1
) -> tuple[ShadowEvaluationDecision, list[str]]:
    """按冻结门槛分类 GO/EXTEND/NO_GO，并返回稳定 reason 码。

    规则（§4.4）：
    - 隔离或结构硬门槛失败 → NO_GO；
    - 样本不足、证据缺失或非硬门槛未达标 → EXTEND；
    - 全部满足 → GO。

    reason 码按硬门槛、样本/证据、非硬门槛顺序收集；只要有硬门槛 reason 即
    NO_GO，否则只要有任意 reason 即 EXTEND，否则 GO。
    """
    th = config.thresholds
    st = config.stats
    reasons: list[str] = []
    hard_failed = False

    # --- 硬门槛（NO_GO） ---
    if metrics.isolation_violated:
        reasons.append(REASON_ISOLATION_VIOLATED)
        hard_failed = True

    if metrics.structure_hard_pass_rate is None:
        reasons.append(REASON_MISSING_EVIDENCE)
    elif metrics.structure_hard_pass_rate < th.structure_hard_pass_rate_min:
        reasons.append(REASON_STRUCTURE_HARD_PASS_BELOW_MIN)
        hard_failed = True

    if metrics.fixture_regression_pass_rate is None:
        if REASON_MISSING_EVIDENCE not in reasons:
            reasons.append(REASON_MISSING_EVIDENCE)
    elif metrics.fixture_regression_pass_rate < th.fixture_regression_pass_rate_min:
        reasons.append(REASON_FIXTURE_REGRESSION_BELOW_MIN)
        hard_failed = True

    if hard_failed:
        return ShadowEvaluationDecision.NO_GO, reasons

    # --- 样本量（EXTEND） ---
    if metrics.total_eligible < th.min_sample_total:
        reasons.append(REASON_INSUFFICIENT_TOTAL_SAMPLE)

    for room_type in config.eligibility.eligible_room_types:
        count = metrics.per_room_eligible.get(room_type, 0)
        if count < th.min_sample_per_room_type:
            reasons.append(REASON_INSUFFICIENT_PER_ROOM_SAMPLE)
            break

    # --- 证据缺失 / unknown 成本（EXTEND） ---
    if metrics.unknown_cost_ratio > st.unknown_cost_ratio_max:
        reasons.append(REASON_UNKNOWN_COST_RATIO_TOO_HIGH)

    missing_evidence = (
        metrics.latency_p95_pbr is None
        or metrics.latency_p95_ai is None
        or metrics.cost_median_pbr is None
        or metrics.cost_median_ai is None
        or metrics.cost_p95_pbr is None
        or metrics.cost_p95_ai is None
        or metrics.aesthetic_overall_disadvantage is None
        # 部分时延缺失也视为证据不完整（#4）：P95 不得由不完整子集静默得出。
        or metrics.latency_unknown_count > 0
    )
    if missing_evidence and REASON_MISSING_EVIDENCE not in reasons:
        reasons.append(REASON_MISSING_EVIDENCE)

    # --- 非硬门槛（EXTEND） ---
    ci = proportion_diff_ci_95(
        metrics.success_pbr,
        metrics.success_total,
        metrics.success_ai,
        metrics.success_total,
    )
    if ci is None:
        if REASON_MISSING_EVIDENCE not in reasons:
            reasons.append(REASON_MISSING_EVIDENCE)
    elif ci[0] < th.success_rate_diff_min:
        reasons.append(REASON_SUCCESS_RATE_DIFF_BELOW_MIN)

    if (
        metrics.latency_p95_pbr is not None
        and metrics.latency_p95_ai is not None
    ):
        if metrics.latency_p95_pbr > th.latency_p95_absolute_max_seconds:
            reasons.append(REASON_LATENCY_ABOVE_ABSOLUTE_SLA)
        if metrics.latency_p95_ai > 0 and (
            metrics.latency_p95_pbr / metrics.latency_p95_ai
            > th.latency_p95_ratio_max
        ):
            reasons.append(REASON_LATENCY_RATIO_TOO_HIGH)

    if (
        metrics.cost_median_pbr is not None
        and metrics.cost_median_ai is not None
        and th.cost_median_new_le_old
        and metrics.cost_median_pbr > metrics.cost_median_ai
    ):
        reasons.append(REASON_COST_MEDIAN_HIGHER)

    if (
        metrics.cost_p95_pbr is not None
        and metrics.cost_p95_ai is not None
        and th.cost_p95_new_le_old
        and metrics.cost_p95_pbr > metrics.cost_p95_ai
    ):
        reasons.append(REASON_COST_P95_HIGHER)

    if metrics.aesthetic_overall_disadvantage is not None and (
        metrics.aesthetic_overall_disadvantage
        > th.aesthetic_overall_disadvantage_max
    ):
        reasons.append(REASON_AESTHETIC_OVERALL_DISADVANTAGE)

    # 每个 eligible 空间类型都必须有盲评劣势证据；任一缺失即证据不全（EXTEND），
    # 不允许以整体平均掩盖单空间缺失（§4.3）。
    for room_type in config.eligibility.eligible_room_types:
        if room_type not in metrics.aesthetic_per_room_disadvantage:
            if REASON_MISSING_EVIDENCE not in reasons:
                reasons.append(REASON_MISSING_EVIDENCE)
            continue
        disadvantage = metrics.aesthetic_per_room_disadvantage[room_type]
        if disadvantage > th.aesthetic_per_room_disadvantage_max:
            reasons.append(REASON_AESTHETIC_PER_ROOM_DISADVANTAGE)

    if reasons:
        return ShadowEvaluationDecision.EXTEND, reasons
    return ShadowEvaluationDecision.GO, reasons
