"""SHADOW-001 冻结评测契约：ShadowEvaluationConfigV1 及状态机。

本模块定义双轨影子评测的版本化配置、稳定排除/终态码、配对 case 与 run 的
状态机，以及 canonical hash 规则。所有阈值、公式标识、价格快照和盲评规则在
计划确认时冻结；同一 config hash 下禁止静默改变分母、公式或阈值（§2.5）。

本模块是纯契约，不读写数据库、当前时间、随机数或外部服务。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.integrations.scene_renderer.canonical import canonical_json_bytes, sha256_hex


def _parse_window_endpoint(value: str, field: str) -> datetime:
    """解析样本窗端点（ISO 8601，须带时区），非法即抛 ValueError（#5）。"""
    try:
        parsed = datetime.fromisoformat(value)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"eligibility.{field} is not a valid ISO 8601 datetime") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"eligibility.{field} must be timezone-aware ISO 8601")
    return parsed

# ---------------------------------------------------------------------------
# Versions (frozen at plan confirmation)
# ---------------------------------------------------------------------------

SHADOW_EVAL_CONFIG_VERSION = "shadow-eval-config-v1"
SHADOW_EVAL_SCHEMA_VERSION: Literal[1] = 1

# 空间类型冻结集合：首版仅纳入客厅/卧室（§4.1）。
ELIGIBLE_ROOM_TYPES: tuple[str, ...] = ("living_room", "bedroom")


# ---------------------------------------------------------------------------
# Arm identity
# ---------------------------------------------------------------------------


class ArmKind(StrEnum):
    """配对 case 的两条臂：旧正式 AI 主链与新 PBR 基础图链。"""

    AI_LEGACY = "ai_legacy"
    PBR_BASE = "pbr_base"


# 两臂在正式链中的 attempt/asset 身份（冻结，作为同源证据校验依据）。
# 权威来源：app.domains.rendering.pipeline（AI generation/refine）与
# app.domains.rendering.pbr_pipeline（PBR_ATTEMPT_TYPE / QUALITY_CHECK_ATTEMPT_TYPE）。
AI_LEGACY_ATTEMPT_TYPES: frozenset[str] = frozenset({"generation", "refine"})
PBR_RENDER_ATTEMPT_TYPE = "pbr_render"
PBR_QUALITY_ATTEMPT_TYPE = "quality_check"
PBR_BASE_VARIANT = "pbr_base"
# 正式 AI 侧资产变体（影子 PBR 资产必须是 pbr_base，二者互斥）。
AI_LEGACY_ASSET_VARIANTS: frozenset[str] = frozenset({"ai_enhanced", "preview"})


# ---------------------------------------------------------------------------
# Case / run state machines (§3.4)
# ---------------------------------------------------------------------------


class ShadowCaseStatus(StrEnum):
    """配对 case 状态机。

    ``FAILED_SHADOW`` 是评测结果，绝不映射为正式 ``RenderScene`` 失败。
    """

    DISCOVERED = "DISCOVERED"
    INELIGIBLE = "INELIGIBLE"
    READY = "READY"
    PBR_QUEUED = "PBR_QUEUED"
    PBR_RUNNING = "PBR_RUNNING"
    COMPLETE = "COMPLETE"
    FAILED_SHADOW = "FAILED_SHADOW"
    CANCELLED = "CANCELLED"


# 合法 case 状态迁移（幂等自环允许，用于重复/乱序消息收敛）。
_CASE_TRANSITIONS: dict[ShadowCaseStatus, frozenset[ShadowCaseStatus]] = {
    ShadowCaseStatus.DISCOVERED: frozenset(
        {
            ShadowCaseStatus.INELIGIBLE,
            ShadowCaseStatus.READY,
            ShadowCaseStatus.CANCELLED,
        }
    ),
    ShadowCaseStatus.INELIGIBLE: frozenset(),  # 终态
    ShadowCaseStatus.READY: frozenset(
        {
            ShadowCaseStatus.PBR_QUEUED,
            ShadowCaseStatus.CANCELLED,
        }
    ),
    ShadowCaseStatus.PBR_QUEUED: frozenset(
        {
            ShadowCaseStatus.PBR_RUNNING,
            ShadowCaseStatus.FAILED_SHADOW,
            ShadowCaseStatus.CANCELLED,
        }
    ),
    ShadowCaseStatus.PBR_RUNNING: frozenset(
        {
            ShadowCaseStatus.COMPLETE,
            ShadowCaseStatus.FAILED_SHADOW,
            ShadowCaseStatus.CANCELLED,
        }
    ),
    ShadowCaseStatus.COMPLETE: frozenset(),  # 终态
    ShadowCaseStatus.FAILED_SHADOW: frozenset(),  # 终态
    ShadowCaseStatus.CANCELLED: frozenset(),  # 终态
}

# 终态集合：两臂均终态且证据齐备后 case 才能进入 COMPLETE；终态不可再改。
CASE_TERMINAL_STATUSES: frozenset[ShadowCaseStatus] = frozenset(
    {
        ShadowCaseStatus.INELIGIBLE,
        ShadowCaseStatus.COMPLETE,
        ShadowCaseStatus.FAILED_SHADOW,
        ShadowCaseStatus.CANCELLED,
    }
)


def can_transition_case(
    from_status: ShadowCaseStatus, to_status: ShadowCaseStatus
) -> bool:
    """判断 case 状态迁移是否合法。幂等自环（重复消息收敛）视为合法。"""
    if from_status == to_status:
        return True
    return to_status in _CASE_TRANSITIONS[from_status]


class ShadowRunStatus(StrEnum):
    """评测批次 run 状态机。封存后不得新增/修改 case 或重导入评分。"""

    DRAFT = "DRAFT"
    SAMPLE_FROZEN = "SAMPLE_FROZEN"
    EVALUATING = "EVALUATING"
    SEALED = "SEALED"
    CANCELLED = "CANCELLED"


_RUN_TRANSITIONS: dict[ShadowRunStatus, frozenset[ShadowRunStatus]] = {
    ShadowRunStatus.DRAFT: frozenset(
        {ShadowRunStatus.SAMPLE_FROZEN, ShadowRunStatus.CANCELLED}
    ),
    ShadowRunStatus.SAMPLE_FROZEN: frozenset(
        {ShadowRunStatus.EVALUATING, ShadowRunStatus.CANCELLED}
    ),
    ShadowRunStatus.EVALUATING: frozenset(
        {ShadowRunStatus.SEALED, ShadowRunStatus.CANCELLED}
    ),
    ShadowRunStatus.SEALED: frozenset(),  # 终态：insert-only 封存
    ShadowRunStatus.CANCELLED: frozenset(),
}


def can_transition_run(
    from_status: ShadowRunStatus, to_status: ShadowRunStatus
) -> bool:
    if from_status == to_status:
        return True
    return to_status in _RUN_TRANSITIONS[from_status]


# ---------------------------------------------------------------------------
# Stable exclusion / terminal reason codes (§2.1, §4.1)
# ---------------------------------------------------------------------------


class ShadowIneligibleReason(StrEnum):
    """eligibility 稳定排除码。被排除 case 进入报告分母说明，不得静默丢弃。"""

    FLAG_DISABLED = "flag_disabled"
    PBR_PIPELINE_DISABLED = "pbr_pipeline_disabled"
    UNSUPPORTED_ROOM_TYPE = "unsupported_room_type"
    SNAPSHOT_MISSING = "snapshot_missing"
    SNAPSHOT_VERSION_MISMATCH = "snapshot_version_mismatch"
    COMPILER_VERSION_MISMATCH = "compiler_version_mismatch"
    PACKAGE_VERSION_MISMATCH = "package_version_mismatch"
    QUALITY_VERSION_MISMATCH = "quality_version_mismatch"
    RENDERER_VERSION_MISMATCH = "renderer_version_mismatch"
    ASSET_MISSING = "asset_missing"
    INPUT_NOT_SHARED = "input_not_shared"
    AI_ATTEMPT_MISSING = "ai_attempt_missing"
    HUMAN_INPUT_REPLACED = "human_input_replaced"
    SAMPLE_WINDOW_OUT = "sample_window_out"


class ShadowTerminalReason(StrEnum):
    """``FAILED_SHADOW`` / ``CANCELLED`` 的稳定终态码。仅影响影子 case。"""

    PBR_RENDER_FAILED = "pbr_render_failed"
    QUALITY_GATE_FAILED = "quality_gate_failed"
    TIMEOUT = "timeout"
    ENQUEUE_FAILED = "enqueue_failed"
    WORKER_LOST = "worker_lost"
    STORAGE_FAILED = "storage_failed"
    DB_FAILED = "db_failed"
    AI_LEGACY_FAILED = "ai_legacy_failed"
    CANCELLED_BY_FLAG_OFF = "cancelled_by_flag_off"
    CANCELLED_BY_RUN = "cancelled_by_run"


# ---------------------------------------------------------------------------
# Decision (§4.4)
# ---------------------------------------------------------------------------


class ShadowEvaluationDecision(StrEnum):
    GO = "GO"
    EXTEND = "EXTEND"
    NO_GO = "NO_GO"


# ---------------------------------------------------------------------------
# Config sub-models
# ---------------------------------------------------------------------------


class EligibilityConfigV1(BaseModel):
    """样本纳入规则冻结。排除须以稳定码计数，禁止按出图好坏临时排除。"""

    model_config = ConfigDict(extra="forbid")

    eligible_room_types: tuple[str, ...] = ELIGIBLE_ROOM_TYPES
    tenant_ids: tuple[str, ...] = Field(default_factory=tuple)
    # 样本时间窗（计划确认后冻结；None 表示窗口端点未冻结，不得开始选样）。
    sample_window_start: str | None = None
    sample_window_end: str | None = None

    # 允许版本集合（空集合表示该维度不参与过滤，但必须在报告留痕）。
    allowed_snapshot_schema_versions: tuple[int, ...] = (1,)
    allowed_canonical_rules_versions: tuple[str, ...] = Field(default_factory=tuple)
    allowed_compiler_versions: tuple[str, ...] = Field(default_factory=tuple)
    allowed_package_versions: tuple[str, ...] = Field(default_factory=tuple)
    allowed_renderer_versions: tuple[str, ...] = Field(default_factory=tuple)
    allowed_quality_config_versions: tuple[str, ...] = ("quality-gate-config-v1",)


class MetricFormulaConfigV1(BaseModel):
    """指标公式标识冻结。口径见实施计划 §4.3。

    公式只存稳定标识符，具体实现由 ``metrics.py`` 的纯函数承载；同一 config
    hash 下标识符与实现一一对应，禁止静默替换。
    """

    model_config = ConfigDict(extra="forbid")

    success_formula: str = "arm_terminal_success_v1"
    duration_formula: str = "attempt_started_to_finished_v1"
    case_duration_formula: str = "case_queued_to_terminal_v1"
    cost_formula_ai: str = "usage_times_unit_price_snapshot_v1"
    cost_formula_pbr: str = "gpu_seconds_times_unit_price_v1"
    structure_formula: str = "quality_hard_pass_distribution_v1"
    aesthetic_formula: str = "blind_eval_mean_by_room_type_v1"


class PricingConfigV1(BaseModel):
    """币种与价格快照冻结。缺失价格按 ``unknown`` 计，不能按 0 计（§2.3）。"""

    model_config = ConfigDict(extra="forbid")

    currency: str = "CNY"
    # AI 臂价格来源：复用正式 attempt 的 unit_price_snapshot_json，不新造价格。
    ai_price_source: str = "render_attempt_unit_price_snapshot"
    # PBR 臂按 GPU-秒计费（计划确认冻结：0.02 CNY / GPU-秒）。
    pbr_price_source: str = "gpu_seconds_times_unit_price"
    pbr_unit_price_per_gpu_second: float = Field(default=0.02, ge=0)
    pbr_price_version: str = "pbr-price-v1"


class StatsConfigV1(BaseModel):
    """统计方法冻结：P95 用固定 nearest-rank，缺失值按 unknown 独立统计。"""

    model_config = ConfigDict(extra="forbid")

    p95_method: str = "nearest_rank"
    confidence_level: float = Field(default=0.95, gt=0, lt=1)
    confidence_method: str = "normal_approx_two_proportions"
    missing_value_strategy: str = "unknown_not_zero"
    # unknown 成本占比硬上限：超过即不能 GO（§4.4）。
    unknown_cost_ratio_max: float = Field(default=0.05, ge=0, le=1)


class ThresholdConfigV1(BaseModel):
    """GO/EXTEND/NO_GO 门槛冻结（计划 §4.4 + 计划确认值）。

    硬门槛（隔离、结构）失败 → NO_GO；样本不足/证据缺失/非硬门槛未达标 →
    EXTEND；全部满足 → GO。绝对 SLA 与 PBR 单价在计划确认时冻结。
    """

    model_config = ConfigDict(extra="forbid")

    # 样本量
    min_sample_total: int = Field(default=60, ge=1)
    min_sample_per_room_type: int = Field(default=30, ge=1)

    # 结构硬门槛（失败直接 NO_GO）
    structure_hard_pass_rate_min: float = Field(default=1.0, ge=0, le=1)
    fixture_regression_pass_rate_min: float = Field(default=1.0, ge=0, le=1)

    # 成功率：新链相对旧链差值下限（-0.05 = 允许低 5 个百分点）
    success_rate_diff_min: float = Field(default=-0.05, ge=-1, le=1)

    # 时延：新链 P95 不高于旧链 1.20 倍，且不超过绝对 SLA（计划确认：90s）
    latency_p95_ratio_max: float = Field(default=1.20, gt=0)
    latency_p95_absolute_max_seconds: float = Field(default=90.0, gt=0)

    # 成本：新链单图中位数与 P95 均不高于旧链
    cost_median_new_le_old: bool = True
    cost_p95_new_le_old: bool = True

    # 美观：5 分制盲评，整体劣势边界 0.30，单空间类型劣势边界 0.50
    aesthetic_overall_disadvantage_max: float = Field(default=0.30, ge=0)
    aesthetic_per_room_disadvantage_max: float = Field(default=0.50, ge=0)


class BlindEvalConfigV1(BaseModel):
    """人工盲评冻结：去身份化、固定 seed、最少双评分人、封存后揭盲。"""

    model_config = ConfigDict(extra="forbid")

    rubric_version: str = "blind-eval-rubric-v1"
    randomization_seed: int = 20260722
    min_scorers: int = Field(default=2, ge=2)
    scale_min: int = 1
    scale_max: int = 5
    # VLM 若使用只能作为补充字段，不得单独决定 GO（§2.4）。
    vlm_allowed_as_supplement_only: bool = True
    unblind_rule: str = "unblind_after_scores_sealed"


# ---------------------------------------------------------------------------
# Top-level frozen config
# ---------------------------------------------------------------------------


class ShadowEvaluationConfigV1(BaseModel):
    """版本化、内容寻址的影子评测配置。canonical hash 不含时间戳/路径。"""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = SHADOW_EVAL_SCHEMA_VERSION
    config_version: str = SHADOW_EVAL_CONFIG_VERSION

    eligibility: EligibilityConfigV1 = Field(default_factory=EligibilityConfigV1)
    metric_formulas: MetricFormulaConfigV1 = Field(default_factory=MetricFormulaConfigV1)
    pricing: PricingConfigV1 = Field(default_factory=PricingConfigV1)
    stats: StatsConfigV1 = Field(default_factory=StatsConfigV1)
    thresholds: ThresholdConfigV1 = Field(default_factory=ThresholdConfigV1)
    blind_eval: BlindEvalConfigV1 = Field(default_factory=BlindEvalConfigV1)

    def canonical_json(self) -> str:
        return canonical_json_bytes(self.model_dump(mode="python")).decode("utf-8")

    def content_hash(self) -> str:
        return sha256_hex(self.canonical_json().encode("utf-8"))

    def assert_frozen(self) -> None:
        """校验 eligibility 已完全冻结，否则抛 ValueError（#7）。

        缺租户、缺样本时间窗或任一允许版本集合为空，都意味着实际样本范围未被
        config hash 覆盖，禁止用于创建 run/选样。
        """
        e = self.eligibility
        if not e.tenant_ids:
            raise ValueError("eligibility.tenant_ids not frozen (empty)")
        if e.sample_window_start is None or e.sample_window_end is None:
            raise ValueError("eligibility sample window not frozen (None endpoint)")
        # 时间窗必须是合法 ISO 8601 且 start < end（#5）。
        start = _parse_window_endpoint(e.sample_window_start, "sample_window_start")
        end = _parse_window_endpoint(e.sample_window_end, "sample_window_end")
        if start >= end:
            raise ValueError(
                "eligibility sample_window_start must be before sample_window_end"
            )
        required_version_sets = {
            "allowed_canonical_rules_versions": e.allowed_canonical_rules_versions,
            "allowed_compiler_versions": e.allowed_compiler_versions,
            "allowed_package_versions": e.allowed_package_versions,
            "allowed_renderer_versions": e.allowed_renderer_versions,
            "allowed_quality_config_versions": e.allowed_quality_config_versions,
            "allowed_snapshot_schema_versions": e.allowed_snapshot_schema_versions,
        }
        for name, values in required_version_sets.items():
            if not values:
                raise ValueError(f"eligibility.{name} not frozen (empty)")


def default_shadow_config() -> ShadowEvaluationConfigV1:
    """返回默认配置模板（含计划确认的 SLA=90s、PBR 单价=0.02 元/GPU-秒）。

    注意：模板的 eligibility（租户/样本窗/版本集合）默认为空，未通过
    ``assert_frozen``，不能直接用于 ``create_run``；需用 ``frozen_shadow_config``
    或显式补全 eligibility 后使用。
    """
    return ShadowEvaluationConfigV1()


def frozen_shadow_config(
    *,
    tenant_ids: tuple[str, ...] = ("tenant-default",),
    sample_window_start: str = "2026-07-22T00:00:00+00:00",
    sample_window_end: str = "2026-08-22T00:00:00+00:00",
    canonical_rules_versions: tuple[str, ...] = ("scene-defaults-v1",),
    compiler_versions: tuple[str, ...] = ("scene-compiler-v1",),
    package_versions: tuple[str, ...] = ("render-package-v2",),
    renderer_versions: tuple[str, ...] = ("blender-pbr-v1",),
) -> ShadowEvaluationConfigV1:
    """返回 eligibility 已完全冻结、可直接创建 run 的配置（#7）。"""
    cfg = ShadowEvaluationConfigV1()
    cfg.eligibility.tenant_ids = tenant_ids
    cfg.eligibility.sample_window_start = sample_window_start
    cfg.eligibility.sample_window_end = sample_window_end
    cfg.eligibility.allowed_canonical_rules_versions = canonical_rules_versions
    cfg.eligibility.allowed_compiler_versions = compiler_versions
    cfg.eligibility.allowed_package_versions = package_versions
    cfg.eligibility.allowed_renderer_versions = renderer_versions
    cfg.assert_frozen()
    return cfg


def shadow_config_hash(config: ShadowEvaluationConfigV1) -> str:
    return config.content_hash()


# ---------------------------------------------------------------------------
# Idempotency (§2.2, §3.3)
# ---------------------------------------------------------------------------


def case_idempotency_key(
    run_id: str, render_scene_id: str, snapshot_hash: str
) -> str:
    """case 幂等键：至少覆盖 run_id + render_scene_id + snapshot_hash。

    重复消息、乱序回调和 worker 重启必须按此键收敛为同一 case 与一次 PBR
    影子执行。使用 SHA-256 规范化，避免拼接字符串的长度歧义。
    """
    payload = canonical_json_bytes(
        {
            "run_id": run_id,
            "render_scene_id": render_scene_id,
            "snapshot_hash": snapshot_hash,
        }
    )
    return sha256_hex(payload)
