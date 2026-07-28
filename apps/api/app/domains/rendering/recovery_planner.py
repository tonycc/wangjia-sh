"""阶段 C issue-to-action 纯规划器。

规划器只消费稳定 issue code 和冻结输入，绝不读取自由文本、数据库或供应商状态。
它在 C1 仅用于 plan_only/execute 的可复算决策；实际 attempt、候选和状态变更由
后续 C2-C8 接入。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.domains.rendering import error_codes
from app.domains.rendering.recovery_contracts import (
    RECOVERY_ACTION_ACCEPT_PRIMARY,
    RECOVERY_ACTION_DEFER,
    RECOVERY_ACTION_FAIL,
    RECOVERY_ACTION_GLOBAL_REGENERATE,
    RECOVERY_ACTION_LOCAL_BBOX_REPAIR,
    RECOVERY_ACTION_USE_BACKUP_MODEL,
    RECOVERY_MODE_EXECUTE,
    RECOVERY_MODE_PLAN_ONLY,
    RecoveryDecisionV1,
    RecoveryPolicyV1,
    RepairRegionV1,
)

_INPUT_OR_CAPABILITY_PREFIXES = ("input_", "capability_")
_GLOBAL_ISSUES = frozenset(
    {
        error_codes.QUALITY_TECHNICAL_BLANK,
        error_codes.QUALITY_TECHNICAL_CORRUPTION,
        error_codes.QUALITY_WIREFRAME_LEAK_GLOBAL,
        error_codes.QUALITY_STRUCTURE_ROOM_TYPE_MISMATCH,
        error_codes.QUALITY_STRUCTURE_OPENING_MISSING,
        error_codes.QUALITY_STRUCTURE_OPENING_UNEXPECTED,
        error_codes.QUALITY_STRUCTURE_OPENING_POSITION_DRIFT,
        error_codes.QUALITY_STRUCTURE_CAMERA_COMPOSITION_DRIFT,
        error_codes.QUALITY_STRUCTURE_SEVERE_DRIFT,
    }
)
_LOCAL_ISSUES = frozenset(
    {
        error_codes.QUALITY_WIREFRAME_LEAK_LOCAL,
        error_codes.QUALITY_STRUCTURE_FURNITURE_MISSING,
        error_codes.QUALITY_STRUCTURE_FURNITURE_POSITION_DRIFT,
    }
)
_PROVIDER_RATE_LIMITED = frozenset(
    {error_codes.PROVIDER_RATE_LIMITED, error_codes.QUALITY_VLM_RATE_LIMITED}
)
_PROVIDER_TIMEOUTS = frozenset(
    {error_codes.PROVIDER_TIMEOUT, error_codes.QUALITY_VLM_TIMEOUT}
)


@dataclass(frozen=True)
class RecoveryPlanningInputV1:
    """产生一个 ``RecoveryDecisionV1`` 所需的纯值输入。"""

    source_asset_content_hash: str
    source_report_hashes: tuple[str, ...]
    issue_codes: tuple[str, ...]
    target_object_ids: tuple[str, ...] = ()
    repair_region: RepairRegionV1 | None = None
    generation_attempts_used: int = 1
    repair_attempts_used: int = 0
    projected_cost_fen: int = 0
    generation_cost_fen: int | None = None
    repair_cost_fen: int | None = None
    backup_cost_fen: int | None = None
    budget_remaining_fen: int = 0
    deadline_exceeded: bool = False
    primary_deliverable: bool = False
    q3_state: Literal["PASS", "FAIL", "UNKNOWN"] = "PASS"
    q3_unknown_reason: Literal[
        "insufficient_evidence", "low_confidence", "provider_unavailable", "response_invalid"
    ] | None = None
    q3_error_code: str | None = None
    backup_available: bool = False


def issue_priority(code: str) -> int:
    """返回 issue 的动作优先级，数值越小越优先。"""

    if code.startswith(_INPUT_OR_CAPABILITY_PREFIXES):
        return 0
    if code in _PROVIDER_RATE_LIMITED or code in _PROVIDER_TIMEOUTS:
        return 1
    if code in _GLOBAL_ISSUES:
        return 2
    if code in _LOCAL_ISSUES:
        return 4
    return 6


def _decision(
    policy: RecoveryPolicyV1,
    planning: RecoveryPlanningInputV1,
    *,
    action: Literal[
        "ACCEPT_PRIMARY",
        "LOCAL_BBOX_REPAIR",
        "GLOBAL_REGENERATE",
        "USE_BACKUP_MODEL",
        "FAIL",
        "DEFER",
    ],
    scope: Literal["none", "local", "global", "provider"],
    reason_code: str,
) -> RecoveryDecisionV1:
    return RecoveryDecisionV1(
        policy_version=policy.policy_version,
        mode=policy.mode,
        action=action,
        scope=scope,
        source_asset_content_hash=planning.source_asset_content_hash,
        source_report_hashes=planning.source_report_hashes,
        issue_codes=planning.issue_codes,
        target_object_ids=planning.target_object_ids,
        repair_region=(
            planning.repair_region if action == RECOVERY_ACTION_LOCAL_BBOX_REPAIR else None
        ),
        generation_attempts_used=planning.generation_attempts_used,
        repair_attempts_used=planning.repair_attempts_used,
        projected_cost_fen=_projected_cost(planning, action),
        budget_remaining_fen=planning.budget_remaining_fen,
        reason_code=reason_code,
    )


def _projected_cost(
    planning: RecoveryPlanningInputV1,
    action: str,
) -> int:
    action_cost = {
        RECOVERY_ACTION_LOCAL_BBOX_REPAIR: planning.repair_cost_fen,
        RECOVERY_ACTION_GLOBAL_REGENERATE: planning.generation_cost_fen,
        RECOVERY_ACTION_USE_BACKUP_MODEL: planning.backup_cost_fen,
    }.get(action)
    return planning.projected_cost_fen if action_cost is None else action_cost


def _can_pay(planning: RecoveryPlanningInputV1, action: str) -> bool:
    return _projected_cost(planning, action) <= planning.budget_remaining_fen


def _global_or_fail(
    policy: RecoveryPolicyV1,
    planning: RecoveryPlanningInputV1,
    *,
    reason_code: str,
) -> RecoveryDecisionV1:
    budget_blocked = False
    if not planning.deadline_exceeded:
        if planning.generation_attempts_used < policy.max_generation_attempts:
            if _can_pay(planning, RECOVERY_ACTION_GLOBAL_REGENERATE):
                return _decision(
                    policy,
                    planning,
                    action=RECOVERY_ACTION_GLOBAL_REGENERATE,
                    scope="global",
                    reason_code=reason_code,
                )
            budget_blocked = True
        if planning.backup_available:
            if _can_pay(planning, RECOVERY_ACTION_USE_BACKUP_MODEL):
                return _decision(
                    policy,
                    planning,
                    action=RECOVERY_ACTION_USE_BACKUP_MODEL,
                    scope="provider",
                    reason_code=f"{reason_code}_backup",
                )
            budget_blocked = True
    if planning.primary_deliverable:
        return _decision(
            policy,
            planning,
            action=RECOVERY_ACTION_ACCEPT_PRIMARY,
            scope="none",
            reason_code=f"{reason_code}_primary_deliverable",
        )
    return _decision(
        policy,
        planning,
        action=RECOVERY_ACTION_FAIL,
        scope="none",
        reason_code=(
            error_codes.SYSTEM_RECOVERY_DEADLINE_EXCEEDED
            if planning.deadline_exceeded
            else (
                error_codes.SYSTEM_RECOVERY_BUDGET_EXHAUSTED
                if budget_blocked
                else error_codes.SYSTEM_AUTOMATIC_RECOVERY_EXHAUSTED
            )
        ),
    )


def plan_recovery(
    policy: RecoveryPolicyV1,
    planning: RecoveryPlanningInputV1,
) -> RecoveryDecisionV1:
    """按冻结矩阵生成单个、可复算的恢复决策。"""

    if policy.mode not in {RECOVERY_MODE_PLAN_ONLY, RECOVERY_MODE_EXECUTE}:
        raise ValueError("恢复规划只允许 plan_only 或 execute 模式")
    issues = tuple(sorted(set(planning.issue_codes), key=lambda code: (issue_priority(code), code)))
    # 输入、契约和能力问题优先于 Q3 状态，不能被 shadow 的 UNKNOWN 掩盖。
    if any(code.startswith(_INPUT_OR_CAPABILITY_PREFIXES) for code in issues):
        return _decision(
            policy,
            planning,
            action=RECOVERY_ACTION_FAIL,
            scope="none",
            reason_code="input_or_capability_failure",
        )
    if planning.q3_state == "UNKNOWN":
        if policy.mode == RECOVERY_MODE_PLAN_ONLY:
            return _decision(
                policy,
                planning,
                action=RECOVERY_ACTION_DEFER,
                scope="none",
                reason_code=f"q3_unknown_{planning.q3_unknown_reason or 'unspecified'}",
            )
        return _decision(
            policy,
            planning,
            action=RECOVERY_ACTION_FAIL,
            scope="none",
            reason_code=(
                error_codes.SYSTEM_CANDIDATE_SELECTION_UNCERTAIN
                if planning.q3_unknown_reason in {"insufficient_evidence", "low_confidence"}
                else planning.q3_error_code or error_codes.SYSTEM_CANDIDATE_SELECTION_UNCERTAIN
            ),
        )

    if any(code in _PROVIDER_RATE_LIMITED for code in issues):
        # 限流本身应在 attempt 内恢复；走到规划器说明该恢复已超过 deadline。
        return _global_or_fail(policy, planning, reason_code="provider_rate_limit_exhausted")
    if any(code in _PROVIDER_TIMEOUTS for code in issues):
        return _global_or_fail(policy, planning, reason_code="provider_timeout_unrecoverable")
    if any(code in _GLOBAL_ISSUES for code in issues):
        return _global_or_fail(policy, planning, reason_code="global_issue")
    if any(code in _LOCAL_ISSUES for code in issues):
        if (
            not planning.deadline_exceeded
            and planning.repair_region is not None
            and planning.repair_attempts_used < policy.max_repair_attempts
            and _can_pay(planning, RECOVERY_ACTION_LOCAL_BBOX_REPAIR)
        ):
            return _decision(
                policy,
                planning,
                action=RECOVERY_ACTION_LOCAL_BBOX_REPAIR,
                scope="local",
                reason_code="eligible_single_object_local_issue",
            )
        if planning.primary_deliverable:
            return _decision(
                policy,
                planning,
                action=RECOVERY_ACTION_ACCEPT_PRIMARY,
                scope="none",
                reason_code="local_issue_primary_deliverable",
            )
        return _global_or_fail(policy, planning, reason_code="local_issue_not_repairable")
    if planning.q3_state == "FAIL":
        return _decision(
            policy,
            planning,
            action=RECOVERY_ACTION_FAIL,
            scope="none",
            reason_code="q3_failed_without_actionable_issue",
        )
    return _decision(
        policy,
        planning,
        action=RECOVERY_ACTION_ACCEPT_PRIMARY,
        scope="none",
        reason_code="no_blocking_issue",
    )
