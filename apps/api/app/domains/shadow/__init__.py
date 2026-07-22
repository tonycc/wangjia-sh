"""SHADOW-001 新旧链双轨影子评测领域。

本包只承载评测契约、幂等/状态机与可复算指标的纯函数部分。它不改变正式
AI 主链、配额、selected 资产、任务状态和通知。影子臂只观察、只留证据。

关键不变量（见实施计划 §2）：
- 比较的最小单位是同因输入的配对 case，两臂必须追溯到同一不可变
  ``SceneSpecSnapshot`` 的 content hash；
- PBR 影子结果只能是 ``status=candidate, variant=pbr_base`` 的评测证据，
  绝不成为 selected、不向用户展示；
- ``unknown`` 成本/时长不能按 0 计；缺失与排除必须以稳定码进入分母说明。
"""

from app.domains.shadow.metrics import (
    PROPORTION_DIFF_Z_95,
    classify_decision,
    p95_nearest_rank,
    proportion_diff_ci_95,
    success_rate,
)
from app.domains.shadow.schemas import (
    SHADOW_EVAL_CONFIG_VERSION,
    SHADOW_EVAL_SCHEMA_VERSION,
    ArmKind,
    BlindEvalConfigV1,
    EligibilityConfigV1,
    MetricFormulaConfigV1,
    PricingConfigV1,
    ShadowCaseStatus,
    ShadowEvaluationConfigV1,
    ShadowEvaluationDecision,
    ShadowIneligibleReason,
    ShadowRunStatus,
    ShadowTerminalReason,
    StatsConfigV1,
    ThresholdConfigV1,
    can_transition_case,
    can_transition_run,
    case_idempotency_key,
    default_shadow_config,
    frozen_shadow_config,
    shadow_config_hash,
)
from app.domains.shadow.service import (
    ShadowCaseTransitionError,
    ShadowEvaluationService,
    ShadowInputValidationError,
    ShadowRunActiveExistsError,
    ShadowRunNotReadyError,
    ShadowRunSealedError,
    ShadowRunTransitionError,
)

__all__ = [
    "SHADOW_EVAL_CONFIG_VERSION",
    "SHADOW_EVAL_SCHEMA_VERSION",
    "ArmKind",
    "BlindEvalConfigV1",
    "EligibilityConfigV1",
    "MetricFormulaConfigV1",
    "PricingConfigV1",
    "ShadowCaseStatus",
    "ShadowEvaluationConfigV1",
    "ShadowEvaluationDecision",
    "ShadowIneligibleReason",
    "ShadowRunStatus",
    "ShadowTerminalReason",
    "StatsConfigV1",
    "ThresholdConfigV1",
    "can_transition_case",
    "can_transition_run",
    "case_idempotency_key",
    "default_shadow_config",
    "frozen_shadow_config",
    "shadow_config_hash",
    "PROPORTION_DIFF_Z_95",
    "classify_decision",
    "p95_nearest_rank",
    "proportion_diff_ci_95",
    "success_rate",
    "ShadowCaseTransitionError",
    "ShadowEvaluationService",
    "ShadowInputValidationError",
    "ShadowRunActiveExistsError",
    "ShadowRunNotReadyError",
    "ShadowRunSealedError",
    "ShadowRunTransitionError",
]
