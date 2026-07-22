"""SHADOW-001 ShadowEvaluationConfigV1 冻结契约、状态机与幂等键测试。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.domains.shadow.schemas import (
    CASE_TERMINAL_STATUSES,
    ELIGIBLE_ROOM_TYPES,
    SHADOW_EVAL_CONFIG_VERSION,
    SHADOW_EVAL_SCHEMA_VERSION,
    ArmKind,
    ShadowCaseStatus,
    ShadowEvaluationConfigV1,
    ShadowEvaluationDecision,
    ShadowIneligibleReason,
    ShadowRunStatus,
    ShadowTerminalReason,
    can_transition_case,
    can_transition_run,
    case_idempotency_key,
    default_shadow_config,
    shadow_config_hash,
)

# ---------------------------------------------------------------------------
# 版本常量冻结
# ---------------------------------------------------------------------------


def test_config_version_frozen():
    assert SHADOW_EVAL_CONFIG_VERSION == "shadow-eval-config-v1"


def test_schema_version_frozen():
    assert SHADOW_EVAL_SCHEMA_VERSION == 1


def test_eligible_room_types_frozen():
    assert ELIGIBLE_ROOM_TYPES == ("living_room", "bedroom")


def test_arm_kinds_frozen():
    assert {a.value for a in ArmKind} == {"ai_legacy", "pbr_base"}


# ---------------------------------------------------------------------------
# 计划确认冻结值（绝对 SLA、PBR 单价、门槛）
# ---------------------------------------------------------------------------


def test_absolute_sla_frozen_at_90s():
    cfg = default_shadow_config()
    assert cfg.thresholds.latency_p95_absolute_max_seconds == 90.0


def test_pbr_unit_price_frozen_at_0_02_per_gpu_second():
    cfg = default_shadow_config()
    assert cfg.pricing.pbr_unit_price_per_gpu_second == 0.02
    assert cfg.pricing.currency == "CNY"
    assert cfg.pricing.pbr_price_version == "pbr-price-v1"


def test_ai_price_reuses_attempt_snapshot():
    cfg = default_shadow_config()
    # AI 臂价格不新造，只复用正式 attempt 的 unit_price_snapshot。
    assert cfg.pricing.ai_price_source == "render_attempt_unit_price_snapshot"


def test_recommended_thresholds_frozen():
    th = default_shadow_config().thresholds
    assert th.min_sample_total == 60
    assert th.min_sample_per_room_type == 30
    assert th.structure_hard_pass_rate_min == 1.0
    assert th.fixture_regression_pass_rate_min == 1.0
    assert th.success_rate_diff_min == -0.05
    assert th.latency_p95_ratio_max == 1.20
    assert th.aesthetic_overall_disadvantage_max == 0.30
    assert th.aesthetic_per_room_disadvantage_max == 0.50


def test_stats_missing_value_strategy_is_unknown_not_zero():
    st = default_shadow_config().stats
    assert st.missing_value_strategy == "unknown_not_zero"
    assert st.p95_method == "nearest_rank"
    assert st.unknown_cost_ratio_max == 0.05


def test_blind_eval_requires_two_scorers_and_fixed_seed():
    be = default_shadow_config().blind_eval
    assert be.min_scorers == 2
    assert be.randomization_seed == 20260722
    assert be.vlm_allowed_as_supplement_only is True
    assert be.unblind_rule == "unblind_after_scores_sealed"


# ---------------------------------------------------------------------------
# canonical hash 确定性
# ---------------------------------------------------------------------------


def test_config_hash_is_deterministic():
    a = default_shadow_config()
    b = default_shadow_config()
    assert shadow_config_hash(a) == shadow_config_hash(b)
    assert a.canonical_json() == b.canonical_json()


def test_config_hash_changes_when_threshold_changes():
    base = default_shadow_config()
    changed = default_shadow_config()
    changed.thresholds.latency_p95_absolute_max_seconds = 120.0
    assert shadow_config_hash(base) != shadow_config_hash(changed)


def test_config_hash_changes_when_price_changes():
    base = default_shadow_config()
    changed = default_shadow_config()
    changed.pricing.pbr_unit_price_per_gpu_second = 0.03
    assert shadow_config_hash(base) != shadow_config_hash(changed)


def test_config_forbids_extra_fields():
    with pytest.raises(ValidationError):
        ShadowEvaluationConfigV1(unknown_field="x")  # type: ignore[call-arg]


def test_config_hash_is_64_hex():
    h = shadow_config_hash(default_shadow_config())
    assert len(h) == 64
    int(h, 16)  # valid hex


# ---------------------------------------------------------------------------
# 稳定排除码与终态码
# ---------------------------------------------------------------------------


def test_ineligible_reasons_include_same_source_and_versions():
    values = {r.value for r in ShadowIneligibleReason}
    assert "input_not_shared" in values
    assert "snapshot_version_mismatch" in values
    assert "compiler_version_mismatch" in values
    assert "quality_version_mismatch" in values
    assert "asset_missing" in values
    assert "human_input_replaced" in values
    assert "ai_attempt_missing" in values


def test_terminal_reasons_cover_failure_injection_cases():
    values = {r.value for r in ShadowTerminalReason}
    for expected in (
        "pbr_render_failed",
        "quality_gate_failed",
        "timeout",
        "enqueue_failed",
        "worker_lost",
        "storage_failed",
        "db_failed",
        "ai_legacy_failed",
        "cancelled_by_flag_off",
    ):
        assert expected in values


def test_decision_values():
    assert {d.value for d in ShadowEvaluationDecision} == {"GO", "EXTEND", "NO_GO"}


# ---------------------------------------------------------------------------
# case 状态机
# ---------------------------------------------------------------------------


def test_case_happy_path_transitions():
    assert can_transition_case(
        ShadowCaseStatus.DISCOVERED, ShadowCaseStatus.READY
    )
    assert can_transition_case(ShadowCaseStatus.READY, ShadowCaseStatus.PBR_QUEUED)
    assert can_transition_case(
        ShadowCaseStatus.PBR_QUEUED, ShadowCaseStatus.PBR_RUNNING
    )
    assert can_transition_case(ShadowCaseStatus.PBR_RUNNING, ShadowCaseStatus.COMPLETE)


def test_case_ineligible_is_terminal():
    assert can_transition_case(
        ShadowCaseStatus.DISCOVERED, ShadowCaseStatus.INELIGIBLE
    )
    assert not can_transition_case(
        ShadowCaseStatus.INELIGIBLE, ShadowCaseStatus.READY
    )
    assert ShadowCaseStatus.INELIGIBLE in CASE_TERMINAL_STATUSES


def test_case_failed_shadow_is_terminal_and_reachable():
    assert can_transition_case(
        ShadowCaseStatus.PBR_RUNNING, ShadowCaseStatus.FAILED_SHADOW
    )
    assert not can_transition_case(
        ShadowCaseStatus.FAILED_SHADOW, ShadowCaseStatus.COMPLETE
    )
    assert ShadowCaseStatus.FAILED_SHADOW in CASE_TERMINAL_STATUSES


def test_case_complete_is_terminal():
    assert not can_transition_case(
        ShadowCaseStatus.COMPLETE, ShadowCaseStatus.FAILED_SHADOW
    )


def test_case_idempotent_self_transition_allowed():
    # 重复/乱序消息收敛：自环合法。
    for status in ShadowCaseStatus:
        assert can_transition_case(status, status)


def test_case_cannot_skip_states():
    assert not can_transition_case(
        ShadowCaseStatus.DISCOVERED, ShadowCaseStatus.COMPLETE
    )
    assert not can_transition_case(
        ShadowCaseStatus.READY, ShadowCaseStatus.PBR_RUNNING
    )


# ---------------------------------------------------------------------------
# run 状态机
# ---------------------------------------------------------------------------


def test_run_lifecycle_transitions():
    assert can_transition_run(ShadowRunStatus.DRAFT, ShadowRunStatus.SAMPLE_FROZEN)
    assert can_transition_run(
        ShadowRunStatus.SAMPLE_FROZEN, ShadowRunStatus.EVALUATING
    )
    assert can_transition_run(ShadowRunStatus.EVALUATING, ShadowRunStatus.SEALED)


def test_run_sealed_is_terminal_insert_only():
    assert not can_transition_run(ShadowRunStatus.SEALED, ShadowRunStatus.EVALUATING)
    assert not can_transition_run(ShadowRunStatus.SEALED, ShadowRunStatus.DRAFT)


# ---------------------------------------------------------------------------
# 幂等键
# ---------------------------------------------------------------------------


def test_idempotency_key_deterministic():
    k1 = case_idempotency_key("run-1", "scene-1", "hash-a")
    k2 = case_idempotency_key("run-1", "scene-1", "hash-a")
    assert k1 == k2
    assert len(k1) == 64


def test_idempotency_key_sensitive_to_each_component():
    base = case_idempotency_key("run-1", "scene-1", "hash-a")
    assert case_idempotency_key("run-2", "scene-1", "hash-a") != base
    assert case_idempotency_key("run-1", "scene-2", "hash-a") != base
    assert case_idempotency_key("run-1", "scene-1", "hash-b") != base
