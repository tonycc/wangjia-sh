"""阶段 C C6/C7/C8：candidate-first execute 编排（设计 §5.2、§5.4、§8-§13）。

execute 模式下，generation A 不再直接 ``selected``，而是先落 ``candidate``，
经 Q0-Q3 同步质量闸与恢复决策，按决策执行 ACCEPT / 单 bbox 修复 B /
一次全局重生成 A2 / 备用模型，最终在 fencing 事务中选择唯一可交付候选或
稳定失败。不回退其他渲染链。

铁律（设计 §2 第一性原则，逐条冻结）：
- 先有候选，后做裁决：execute 下未经质量闸和候选裁决的图片不得标记 selected；
- 只根据结构化证据行动：只消费稳定 issue code、对象 ID、bbox、置信度和报告 hash；
- 局部问题局部修，全局问题全局重生成；
- 保护区优先：修复结果必须过独立的保护区漂移硬闸（``compare_candidates``）；
- 未知不等于通过：Q3 UNKNOWN 不触发付费修复、不冒充质量通过；
- 每次付费调用先留痕：generation / repair / quality_vlm 均先 write-ahead attempt；
- 有限恢复：单场景最多一次全局重生成、一次局部修复；
- 失败可解释、可重试，不回退旧链。

模式门禁（§5.4）：execute 只有在建单时已通过
``config_freeze._validate_execute_recovery_preflight``（Q3 GO、证据 hash、价格、
能力、旧 refiner 互斥）冻结进 job 快照后才会出现；本模块运行时再次按快照
fail-closed（mode != execute → 不接管，走既有 selected 流程）。

事务与 fencing：所有 scene / candidate / attempt / selected 写操作都校验
claim token（pipeline 传入）。失去 lease 的 worker 可完成只读计算，但不得
提交新动作或最终选择。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.db import models as db_models
from app.domains.rendering import error_codes
from app.domains.rendering.edit_comparison import (
    EditComparisonPolicyV1,
    compare_candidates,
)
from app.domains.rendering.recovery_contracts import (
    RECOVERY_MODE_EXECUTE,
    RecoveryPolicyV1,
)
from app.domains.rendering.recovery_planner import (
    RecoveryPlanningInputV1,
    plan_recovery,
)
from app.domains.rendering.recovery_service import RecoveryDecisionService

# 稳定失败码（execute 终局；来自 error_codes 已有冻结值）。
_Q3_UNAVAILABLE = error_codes.QUALITY_VLM_PROVIDER_ERROR


class CandidateOrchestrationError(RuntimeError):
    """execute 编排的确定性失败（不得触发付费重试，应稳定失败场景）。"""


@dataclass(frozen=True)
class CandidateVerdict:
    """候选质量闸结论（execute 裁决输入，来自 Q0-Q3 同步评测的结构化事实）。"""

    deliverable: bool  # 是否通过全部可交付硬闸（Q0-Q2 deterministic + Q3 非 UNKNOWN/FAIL）
    q3_state: Literal["PASS", "FAIL", "UNKNOWN"]
    q3_unknown_reason: str | None
    q3_error_code: str | None
    issue_codes: tuple[str, ...]
    target_object_ids: tuple[str, ...]
    report_ids: tuple[str, ...]
    report_hashes: tuple[str, ...]
    new_blocking_issue: bool  # 相对源候选是否新增同级/更高严重度阻断 issue


@dataclass(frozen=True)
class CandidateAction:
    """编排结果：pipeline 据此外化 scene 终态（不直接写 scene）。"""

    outcome: Literal[
        "accept_primary",
        "repair_accepted",
        "regenerate",
        "use_backup_model",
        "fail",
        "defer",
    ]
    reason_code: str
    failure_code: str | None = None
    decision_id: str | None = None
    comparison_decision: str | None = None


class CandidateOrchestrator:
    """execute candidate-first 编排器。

    由 pipeline 在 execute 模式下实例化（注入 db_session 与 claim token）。
    决策持久化复用 ``RecoveryDecisionService``（insert-only 幂等）。
    """

    def __init__(
        self,
        db_session: Session,
        *,
        policy: RecoveryPolicyV1,
        policy_hash: str,
        tenant_id: str,
        claim_token: str,
        comparison_policy: EditComparisonPolicyV1 | None = None,
    ) -> None:
        if policy.mode != RECOVERY_MODE_EXECUTE:
            raise CandidateOrchestrationError(
                "CandidateOrchestrator 仅服务 execute 模式"
            )
        self.db_session = db_session
        self.policy = policy
        self.policy_hash = policy_hash
        self.tenant_id = tenant_id
        self.claim_token = claim_token
        self.comparison_policy = comparison_policy or EditComparisonPolicyV1()
        self._decisions = RecoveryDecisionService(db_session)

    # ------------------------------------------------------------------
    # 决策（纯函数 plan_recovery + 幂等持久化）
    # ------------------------------------------------------------------

    def decide(
        self,
        *,
        scene: db_models.RenderScene,
        asset: db_models.RenderAsset,
        verdict: CandidateVerdict,
        repair_region,
        generation_attempts_used: int,
        repair_attempts_used: int,
        projected_cost_fen: int,
        generation_cost_fen: int | None = None,
        repair_cost_fen: int | None = None,
        backup_cost_fen: int | None = None,
        budget_remaining_fen: int,
        deadline_exceeded: bool = False,
        backup_available: bool,
    ):
        """对候选 A 生成并持久化 execute 恢复决策（幂等）。"""
        planning = RecoveryPlanningInputV1(
            source_asset_content_hash=asset.content_hash or "",
            source_report_hashes=verdict.report_hashes,
            issue_codes=verdict.issue_codes,
            target_object_ids=verdict.target_object_ids,
            repair_region=repair_region,
            generation_attempts_used=generation_attempts_used,
            repair_attempts_used=repair_attempts_used,
            projected_cost_fen=projected_cost_fen,
            generation_cost_fen=generation_cost_fen,
            repair_cost_fen=repair_cost_fen,
            backup_cost_fen=backup_cost_fen,
            budget_remaining_fen=budget_remaining_fen,
            deadline_exceeded=deadline_exceeded,
            primary_deliverable=verdict.deliverable,
            q3_state=verdict.q3_state,
            q3_unknown_reason=verdict.q3_unknown_reason,  # type: ignore[arg-type]
            q3_error_code=verdict.q3_error_code,
            backup_available=backup_available,
        )
        decision = plan_recovery(self.policy, planning)
        row = self._decisions.save(
            decision,
            policy_hash=self.policy_hash,
            tenant_id=self.tenant_id,
            render_scene_id=scene.id,
            source_asset_id=asset.id,
            report_ids=list(verdict.report_ids),
            provenance_json={
                "render_scene_id": scene.id,
                "source_asset_id": asset.id,
                "source_asset_content_hash": asset.content_hash,
                "execute": True,
                "claim_token_fenced": True,
            },
        )
        self.db_session.commit()
        log_event(
            "render.recovery.decision_created",
            render_scene_id=scene.id,
            render_asset_id=asset.id,
            render_recovery_decision_id=row.id,
            mode="execute",
            action=row.action,
            reason_code=row.reason_code,
            decision_hash=row.decision_hash,
        )
        return decision, row

    # ------------------------------------------------------------------
    # A/B 比较（C4 硬闸）
    # ------------------------------------------------------------------

    def compare(
        self,
        *,
        source_image_bytes: bytes,
        candidate_image_bytes: bytes,
        source_asset_content_hash: str,
        candidate_asset_content_hash: str,
        region,
        target_region_improvement: Literal["pass", "fail", "unknown"],
        q3_candidate_result: Literal["pass", "fail", "unknown"],
        new_blocking_issue: bool,
    ):
        """对源候选 A 与修复候选 B 执行保护区漂移硬闸（C4）。"""
        report = compare_candidates(
            source_image_bytes=source_image_bytes,
            candidate_image_bytes=candidate_image_bytes,
            source_asset_content_hash=source_asset_content_hash,
            candidate_asset_content_hash=candidate_asset_content_hash,
            region=region,
            policy=self.comparison_policy,
            target_region_improvement=target_region_improvement,
            q3_candidate_result=q3_candidate_result,
            new_blocking_issue=new_blocking_issue,
        )
        log_event(
            "render.edit_comparison.completed",
            decision=report.decision,
            protected_region_pixel_drift=report.protected_region_pixel_drift,
            protected_region_edge_drift=report.protected_region_edge_drift,
            report_hash=report.report_hash,
        )
        return report

    # ------------------------------------------------------------------
    # attempt 预算计数（C7 硬上限）
    # ------------------------------------------------------------------

    def generation_attempts_used(self, scene_id: str) -> int:
        return int(
            self.db_session.scalar(
                select(func.count())
                .select_from(db_models.RenderAttempt)
                .where(
                    db_models.RenderAttempt.render_scene_id == scene_id,
                    db_models.RenderAttempt.attempt_type == "generation",
                )
            )
            or 0
        )

    def repair_attempts_used(self, scene_id: str) -> int:
        return int(
            self.db_session.scalar(
                select(func.count())
                .select_from(db_models.RenderAttempt)
                .where(
                    db_models.RenderAttempt.render_scene_id == scene_id,
                    db_models.RenderAttempt.attempt_type == "repair",
                )
            )
            or 0
        )


def frozen_execute_policy(
    job: db_models.RenderJob,
) -> tuple[RecoveryPolicyV1, str] | None:
    """从 job 冻结快照读取 execute 恢复策略；非 execute → None，损坏 → 失败。

    execute 策略在建单时已通过 fail-closed 准入校验；运行时只按快照重建，
    快照 mode 非 execute 即返回 None。只要快照声明了 recovery，损坏或 hash
    不一致都不得降级到既有 selected 流程。
    """
    snapshot = job.renderer_config_snapshot_json
    if not isinstance(snapshot, dict):
        return None
    if "recovery" not in snapshot:
        return None
    raw = snapshot.get("recovery")
    if not isinstance(raw, dict):
        raise CandidateOrchestrationError("冻结 recovery 策略不是对象")
    document = {key: value for key, value in raw.items() if key != "policy_hash"}
    try:
        policy = RecoveryPolicyV1.model_validate(document)
    except Exception as error:  # noqa: BLE001 — 统一转稳定域错误
        raise CandidateOrchestrationError("冻结 recovery 策略损坏") from error
    if policy.mode != RECOVERY_MODE_EXECUTE:
        return None
    policy_hash = raw.get("policy_hash")
    if not isinstance(policy_hash, str) or policy_hash != policy.policy_hash:
        raise CandidateOrchestrationError("冻结 execute 策略 hash 不一致")
    return policy, policy_hash
