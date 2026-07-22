"""SHADOW-001 步骤 3：独立 PBR 影子臂的发现、背压与投递。

本模块绝不调用正式 AI 链，也不写 RenderJob/RenderScene、配额、selected 资产或
通知。正式 PBR worker 只能消费本模块投递到 ``shadow-pbr`` 队列的 case id；终态
归集和证据登记由步骤 4 实现。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db import models as db_models
from app.domains.outbox.service import OutboxService
from app.domains.shadow.schemas import ShadowCaseStatus, ShadowRunStatus
from app.domains.shadow.service import (
    ShadowCaseTransitionError,
    ShadowEvaluationService,
    ShadowInputValidationError,
)


class ShadowScheduleOutcome(StrEnum):
    DISABLED = "disabled"
    PBR_DISABLED = "pbr_disabled"
    BACKPRESSURE = "backpressure"
    DISCOVERED = "discovered"
    ENQUEUED = "enqueued"
    ALREADY_ENQUEUED = "already_enqueued"


@dataclass(frozen=True)
class ShadowScheduleResult:
    outcome: ShadowScheduleOutcome
    case_id: str | None = None


class ShadowPbrOrchestrator:
    """影子 case 的幂等发现和独立队列投递。

    ``discover_case`` 仅能在 DRAFT run 建立冻结样本；``enqueue_case`` 仅能在
    EVALUATING run 调度。双重开关检查和 status 转换共同保证重复消息不会产生
    第二个 case 或第二次投递。
    """

    def __init__(
        self,
        *,
        db: Session,
        settings: Settings,
    ) -> None:
        self.db = db
        self.settings = settings
        self.service = ShadowEvaluationService(db)

    def discover_case(
        self,
        *,
        run: db_models.ShadowEvaluationRun,
        render_scene_id: str,
    ) -> ShadowScheduleResult:
        """在 flag 开启时创建同源 case；关闭时不写 shadow 表。"""
        if not self.settings.shadow_dual_pipeline_enabled:
            return ShadowScheduleResult(ShadowScheduleOutcome.DISABLED)
        if not self.settings.pbr_base_pipeline_enabled:
            return ShadowScheduleResult(ShadowScheduleOutcome.PBR_DISABLED)
        case, _created = self.service.get_or_create_case(
            run=run, render_scene_id=render_scene_id
        )
        return ShadowScheduleResult(ShadowScheduleOutcome.DISCOVERED, case.id)

    def enqueue_case(
        self, case: db_models.ShadowEvaluationCase
    ) -> ShadowScheduleResult:
        """为一个已冻结 case 原子写入独立 PBR 影子任务。

        关闭 flag/PBR 能力、run 非 EVALUATING 或背压饱和时均不投递；调用方可在
        后续步骤按稳定 outcome 记录审计原因。case 状态与 outbox 事件在同一事务
        提交；Celery 实际投递由 ``shadow.pbr.enqueue`` handler 完成，进程在提交后
        崩溃也不会丢失任务。
        """
        # 一条 run 行作为此 run 背压判定的串行化锁：同一 run 的多个发现/重投不会
        # 同时越过 max_active_cases。锁定 case 则使重复 outbox 消息收敛为 no-op。
        run = self.service._lock_run(case.run_id)
        if run is None:
            raise ShadowInputValidationError(f"run {case.run_id} not found")
        if run.status != ShadowRunStatus.EVALUATING.value:
            raise ShadowCaseTransitionError(
                f"run {run.id} must be EVALUATING before shadow enqueue"
            )
        if not self.settings.shadow_dual_pipeline_enabled:
            return ShadowScheduleResult(ShadowScheduleOutcome.DISABLED, case.id)
        if not self.settings.pbr_base_pipeline_enabled:
            return ShadowScheduleResult(ShadowScheduleOutcome.PBR_DISABLED, case.id)

        fresh = self.service._lock_case(case.id)
        if fresh is None:
            raise ShadowInputValidationError(f"case {case.id} not found")
        if fresh.status in (
            ShadowCaseStatus.PBR_QUEUED.value,
            ShadowCaseStatus.PBR_RUNNING.value,
        ):
            return ShadowScheduleResult(ShadowScheduleOutcome.ALREADY_ENQUEUED, fresh.id)
        if fresh.status == ShadowCaseStatus.DISCOVERED.value:
            fresh.status = ShadowCaseStatus.READY.value
        if fresh.status != ShadowCaseStatus.READY.value:
            raise ShadowCaseTransitionError(
                f"case {fresh.id} cannot be enqueued from {fresh.status}"
            )

        active = self.db.scalar(
            select(func.count())
            .select_from(db_models.ShadowEvaluationCase)
            .where(
                db_models.ShadowEvaluationCase.run_id == run.id,
                db_models.ShadowEvaluationCase.status.in_(
                    (
                        ShadowCaseStatus.PBR_QUEUED.value,
                        ShadowCaseStatus.PBR_RUNNING.value,
                    )
                ),
            )
        )
        if (active or 0) >= self.settings.shadow_pbr_max_active_cases:
            # DISCOVERED → READY 是本次资格确认的审计事实；背压只阻止投递，不能
            # 把已确认可调度的 case 静默退回发现态。后续调度可从 READY 重试。
            self.db.commit()
            self.db.refresh(fresh)
            return ShadowScheduleResult(ShadowScheduleOutcome.BACKPRESSURE, fresh.id)

        try:
            fresh.status = ShadowCaseStatus.PBR_QUEUED.value
            fresh.queued_at = datetime.now(UTC)
            OutboxService(self.db).write_event(
                tenant_id=run.tenant_id,
                event_type="shadow.pbr.enqueue",
                aggregate_id=fresh.id,
                payload={"case_id": fresh.id},
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        self.db.refresh(fresh)
        return ShadowScheduleResult(ShadowScheduleOutcome.ENQUEUED, fresh.id)
