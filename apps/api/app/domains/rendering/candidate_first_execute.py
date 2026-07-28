"""阶段 C：pipeline 内 execute candidate-first 编排（设计 §5.2、§8、§10）。

把 execute 决策外化为 RenderPipeline 可执行的旁路：generation A 落 candidate →
Q0-Q3 同步候选闸 → 恢复决策 → ACCEPT / 单 bbox 修复 B / 一次全局重生成 A2 /
备用模型 / DEFER / 稳定失败 → fencing 事务选择唯一可交付候选或失败。

本模块只做**编排与判定**，不持有 renderer/storage（由 pipeline 以 hook 注入付费
动作），因此可独立测试。off/plan_only 绝不进入本模块——pipeline 仅在
``frozen_execute_policy`` 命中 execute 时调用。

铁律：execute 下未经质量闸与候选裁决的图片不得标记 selected；Q3 UNKNOWN 不
触发付费修复、不冒充通过；B 硬漂移绝不交付。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.db import models as db_models
from app.domains.rendering import error_codes
from app.domains.rendering.candidate_orchestrator import (
    CandidateOrchestrator,
    CandidateVerdict,
)
from app.domains.rendering.edit_comparison import (
    EDIT_ACCEPTED,
)
from app.domains.rendering.recovery_contracts import (
    RECOVERY_ACTION_ACCEPT_PRIMARY,
    RECOVERY_ACTION_DEFER,
    RECOVERY_ACTION_FAIL,
    RECOVERY_ACTION_GLOBAL_REGENERATE,
    RECOVERY_ACTION_LOCAL_BBOX_REPAIR,
    RECOVERY_ACTION_USE_BACKUP_MODEL,
)


@dataclass(frozen=True)
class ExecuteOutcome:
    """execute 编排终局：pipeline 据此外化 scene 终态与唯一 selected。"""

    outcome: Literal["selected", "failed"]
    selected_candidate_id: str | None
    failure_code: str | None
    failure_reason: str
    action_sequence: tuple[str, ...]


def run_candidate_first_execute(
    *,
    db_session: Session,
    orchestrator: CandidateOrchestrator,
    scene: db_models.RenderScene,
    tenant_id: str,
    primary_candidate_id: str,
    verdict_a: CandidateVerdict,
    repair_region,
    projected_cost_fen: int,
    budget_remaining_fen: int,
    backup_available: bool,
    # 付费/评测 hook（由 pipeline 注入；本模块不直接调供应商）。
    evaluate_candidate: Callable[[str], CandidateVerdict],
    run_repair: Callable[[str, Any], str],
    run_regenerate: Callable[[str], str],
    compare_ab: Callable[[str, str, CandidateVerdict, CandidateVerdict], str],
    generation_cost_fen: int,
    repair_cost_fen: int,
    backup_cost_fen: int | None,
    recovery_deadline_exceeded: Callable[[], bool],
) -> ExecuteOutcome:
    """execute candidate-first 主流程。返回终局，不写 scene/selected。

    - ``primary_candidate_id``：已落 candidate 的 A；
    - ``evaluate_candidate(candidate_id) -> CandidateVerdict``：同步 Q0-Q3 候选闸；
    - ``run_repair(source_candidate_id, region) -> candidate_id``：一次 bbox 修复；
    - ``run_regenerate(kind) -> candidate_id``：一次全局重生成（"prompt_delta"|"backup"）；
    - ``compare_ab(source_id, candidate_id, verdict_a, verdict_b)``：C4 硬闸。
    """
    generation_used = orchestrator.generation_attempts_used(scene.id)
    repair_used = orchestrator.repair_attempts_used(scene.id)
    actions: list[str] = []
    deadline_exceeded = recovery_deadline_exceeded

    decision, _row = orchestrator.decide(
        scene=scene,
        asset=_candidate(db_session, primary_candidate_id),
        verdict=verdict_a,
        repair_region=repair_region,
        generation_attempts_used=generation_used,
        repair_attempts_used=repair_used,
        projected_cost_fen=projected_cost_fen,
        generation_cost_fen=generation_cost_fen,
        repair_cost_fen=repair_cost_fen,
        backup_cost_fen=backup_cost_fen,
        budget_remaining_fen=budget_remaining_fen,
        deadline_exceeded=deadline_exceeded(),
        backup_available=backup_available,
    )
    action = decision.action
    actions.append(action)

    if action == RECOVERY_ACTION_ACCEPT_PRIMARY:
        return ExecuteOutcome(
            "selected", primary_candidate_id, None, "accepted_primary", tuple(actions)
        )

    if action == RECOVERY_ACTION_DEFER:
        return ExecuteOutcome(
            "failed", None,
            error_codes.SYSTEM_CANDIDATE_SELECTION_UNCERTAIN,
            f"execute 候选证据不足（{decision.reason_code}），进入可重试失败",
            tuple(actions),
        )

    if action == RECOVERY_ACTION_FAIL:
        return ExecuteOutcome(
            "failed", None,
            decision.reason_code or error_codes.SYSTEM_AUTOMATIC_RECOVERY_EXHAUSTED,
            f"execute 候选不可交付且不可恢复（{decision.reason_code}）",
            tuple(actions),
        )

    if action == RECOVERY_ACTION_LOCAL_BBOX_REPAIR:
        if deadline_exceeded():
            return _deadline_failure(actions)
        b_id = run_repair(primary_candidate_id, repair_region)
        actions.append("repair_done")
        verdict_b = evaluate_candidate(b_id)
        verdict_b = replace(
            verdict_b,
            new_blocking_issue=bool(
                set(verdict_b.issue_codes) - set(verdict_a.issue_codes)
            ),
        )
        actions.append(f"b_q3_{verdict_b.q3_state}")
        comparison = compare_ab(primary_candidate_id, b_id, verdict_a, verdict_b)
        actions.append(f"comparison_{comparison}")
        if (
            comparison == EDIT_ACCEPTED
            and verdict_b.deliverable
            and verdict_b.q3_state == "PASS"
            and not verdict_b.new_blocking_issue
        ):
            return ExecuteOutcome("selected", b_id, None, "repair_accepted", tuple(actions))
        # B 被拒/不确定：A 可交付→选 A；否则全局重生成或失败。
        if verdict_a.deliverable:
            return ExecuteOutcome(
                "selected", primary_candidate_id, None, "fallback_to_primary", tuple(actions)
            )
        return _regenerate_or_fail(
            db_session=db_session,
            orchestrator=orchestrator,
            scene=scene,
            tenant_id=tenant_id,
            base_candidate_id=primary_candidate_id,
            evaluate_candidate=evaluate_candidate,
            run_regenerate=run_regenerate,
            actions=actions,
            budget_remaining_fen=max(0, budget_remaining_fen - repair_cost_fen),
            backup_available=backup_available,
            generation_cost_fen=generation_cost_fen,
            backup_cost_fen=backup_cost_fen,
            deadline_exceeded=deadline_exceeded,
        )

    if action in (RECOVERY_ACTION_GLOBAL_REGENERATE, RECOVERY_ACTION_USE_BACKUP_MODEL):
        kind = "backup" if action == RECOVERY_ACTION_USE_BACKUP_MODEL else "prompt_delta"
        return _regenerate_or_fail(
            db_session=db_session,
            orchestrator=orchestrator,
            scene=scene,
            tenant_id=tenant_id,
            base_candidate_id=primary_candidate_id,
            evaluate_candidate=evaluate_candidate,
            run_regenerate=run_regenerate,
            actions=actions,
            budget_remaining_fen=budget_remaining_fen,
            backup_available=backup_available,
            generation_cost_fen=generation_cost_fen,
            backup_cost_fen=backup_cost_fen,
            deadline_exceeded=deadline_exceeded,
            kind=kind,
        )

    return ExecuteOutcome(
        "failed", None,
        error_codes.SYSTEM_AUTOMATIC_RECOVERY_EXHAUSTED,
        "execute 编排未达任何可交付分支",
        tuple(actions),
    )


def _regenerate_or_fail(
    *,
    db_session: Session,
    orchestrator: CandidateOrchestrator,
    scene: db_models.RenderScene,
    tenant_id: str,
    base_candidate_id: str,
    evaluate_candidate: Callable[[str], CandidateVerdict],
    run_regenerate: Callable[[str], str],
    actions: list[str],
    budget_remaining_fen: int,
    backup_available: bool,
    generation_cost_fen: int,
    backup_cost_fen: int | None,
    deadline_exceeded: Callable[[], bool],
    kind: str = "prompt_delta",
) -> ExecuteOutcome:
    if deadline_exceeded():
        return _deadline_failure(actions)
    projected_cost_fen = (
        backup_cost_fen if kind == "backup" else generation_cost_fen
    )
    if projected_cost_fen is None or projected_cost_fen > budget_remaining_fen:
        return _budget_failure(actions)
    a2_id = run_regenerate(kind)
    actions.append(f"regenerate_{kind}")
    verdict_a2 = evaluate_candidate(a2_id)
    actions.append(f"a2_q3_{verdict_a2.q3_state}")
    deliverable_a2 = (
        verdict_a2.deliverable
        and verdict_a2.q3_state == "PASS"
        and not verdict_a2.new_blocking_issue
    )
    if deliverable_a2:
        return ExecuteOutcome(
            "selected", a2_id, None, f"regenerate_{kind}_accepted", tuple(actions)
        )
    return ExecuteOutcome(
        "failed", None,
        error_codes.SYSTEM_AUTOMATIC_RECOVERY_EXHAUSTED,
        f"execute 全局重生成后仍不可交付（q3={verdict_a2.q3_state}）",
        tuple(actions),
    )


def _deadline_failure(actions: list[str]) -> ExecuteOutcome:
    actions.append("blocked_recovery_deadline")
    return ExecuteOutcome(
        "failed",
        None,
        error_codes.SYSTEM_RECOVERY_DEADLINE_EXCEEDED,
        "execute 恢复 deadline 已到期，停止新的付费恢复",
        tuple(actions),
    )


def _budget_failure(actions: list[str]) -> ExecuteOutcome:
    actions.append("blocked_recovery_budget")
    return ExecuteOutcome(
        "failed",
        None,
        error_codes.SYSTEM_RECOVERY_BUDGET_EXHAUSTED,
        "execute 恢复预算不足，停止新的付费恢复",
        tuple(actions),
    )


def _candidate(db_session: Session, candidate_id: str) -> db_models.RenderAsset:
    asset = db_session.get(db_models.RenderAsset, candidate_id)
    if asset is None:
        raise ValueError(f"execute 候选不存在: {candidate_id}")
    return asset
