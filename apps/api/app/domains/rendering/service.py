import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import uuid4

from sqlalchemy import desc, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.logging import log_event
from app.core.storage import Storage
from app.db import models as db_models
from app.domains.ai_models.errors import AiModelNotFoundError
from app.domains.ai_models.service import AiModelService
from app.domains.floorplans.schemas import FloorPlanSnapshot, StructureSnapshot
from app.domains.floorplans.service import FloorPlanService
from app.domains.outbox.service import OutboxService
from app.domains.quotas.service import QuotaExceededError, QuotaService
from app.domains.rendering.attempt_fencing import interrupt_running_attempts
from app.domains.rendering.config_freeze import build_renderer_config_snapshot
from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.rendering.schemas import (
    AdminRenderJobDetail,
    CreateRenderJobRequest,
    RenderAsset,
    RenderAttemptDetail,
    RenderControlMapArtifact,
    RenderInputProfile,
    RenderJob,
    RenderJobListItem,
    RenderJobStatus,
    RenderQualityReportDetail,
    RenderRecoveryDecisionDetail,
    RenderScene,
    RenderSceneExecutionDetail,
    RenderSceneSpecSnapshot,
    RenderSceneStatus,
    RenderShadowQualitySummary,
    RenderSpaceTaskJob,
    RenderSpaceTaskSummary,
    RetryRenderSceneResponse,
)
from app.domains.rendering.state_machine import (
    ACTIVE_RENDER_JOB_STATUSES,
    ensure_render_job_transition_allowed,
)
from app.domains.rendering.structure_validation import (
    structure_snapshot_source,
    validate_spatial_model,
)
from app.domains.rendering.viewport_contract import CameraViewportContractV2
from app.domains.scenes.freezing import SceneSpecFreezeError, freeze_job_scenes
from app.domains.styles.schemas import StyleTemplate
from app.domains.styles.seed import seed_default_style_templates

FALLBACK_RENDER_SCENE_ROOM_TYPE = "空间 1"
UNKNOWN_ROOM_TYPE_VALUES = {"unknown", "未命名空间", ""}


class RenderJobNotFoundError(Exception):
    pass


class RenderSceneNotFoundError(Exception):
    pass


class RenderSceneNotRetryableError(Exception):
    pass


class RenderSceneRetryLimitError(Exception):
    """OPT3-2:场景手动重试已达上限,拒绝再试(明确区别于状态不可重试)。"""

    def __init__(self, scene_id: str, retry_count: int, limit: int) -> None:
        self.scene_id = scene_id
        self.retry_count = retry_count
        self.limit = limit
        super().__init__(f"scene {scene_id} retry limit reached ({retry_count}/{limit})")


class StyleTemplateUnavailableError(Exception):
    pass


class StructureSemanticInvalidError(Exception):
    """结构语义校验不过(OPT1-14):构建后无任何有效房间,拒绝在扣配额前建 job。"""

    def __init__(self, issue_codes: list[str]) -> None:
        self.issue_codes = issue_codes
        super().__init__(f"structure semantically invalid: {issue_codes}")


class NoRenderableRoomsError(Exception):
    """逐空间渲染:指定的 structure_room_ids 在结构快照中无任何匹配房间。"""

    def __init__(self, requested: list[str]) -> None:
        self.requested = requested
        super().__init__(f"no renderable rooms matched selection: {requested}")


class StructureSnapshotNotFoundError(Exception):
    """create 指定的 structure_snapshot_id 不存在。"""

    def __init__(self, snapshot_id: str) -> None:
        self.snapshot_id = snapshot_id
        super().__init__(f"structure snapshot not found: {snapshot_id}")


class StructureSnapshotPlanMismatchError(Exception):
    """structure_snapshot_id 与 plan_id 不匹配(防串户型出图)。"""

    def __init__(self, snapshot_id: str, plan_id: str) -> None:
        self.snapshot_id = snapshot_id
        self.plan_id = plan_id
        super().__init__(
            f"structure snapshot {snapshot_id} does not belong to plan {plan_id}"
        )


class DefaultAiModelNotConfiguredError(Exception):
    def __init__(self, tenant_id: str) -> None:
        self.tenant_id = tenant_id
        super().__init__(f"Default AI model is not configured for tenant: {tenant_id}")


@dataclass(frozen=True)
class RenderDoneNotificationContext:
    completed_scene_count: int
    openid: str
    status: str


class RenderJobQueue(Protocol):
    def enqueue_render_job(self, job_id: str) -> None:
        pass


def get_render_done_notification_context(
    db_session: Session,
    job_id: str,
) -> RenderDoneNotificationContext | None:
    job = db_session.scalar(
        select(db_models.RenderJob)
        .where(db_models.RenderJob.id == job_id)
        .options(
            selectinload(db_models.RenderJob.user),
            selectinload(db_models.RenderJob.scenes),
        )
    )
    if job is None:
        return None

    if job.status not in {
        RenderJobStatus.PARTIAL_READY.value,
        RenderJobStatus.SUCCEEDED.value,
    }:
        return None

    completed_scene_count = sum(
        scene.status == RenderSceneStatus.SUCCEEDED.value for scene in job.scenes
    )
    return RenderDoneNotificationContext(
        completed_scene_count=completed_scene_count,
        openid=job.user.openid,
        status=job.status,
    )


def claim_render_done_notification_context(
    db_session: Session,
    job_id: str,
) -> RenderDoneNotificationContext | None:
    """原子领取一次完成通知，防止顺序或并发重复投递重复通知用户。

    通知发送器本身没有幂等键；因此先以数据库条件更新取得发送权。发送失败仍沿用
    既有的“记录失败、不阻塞结果”的策略，不能借重复 worker 消息反复骚扰用户。
    """

    now = datetime.now(UTC)
    claimed = db_session.execute(
        update(db_models.RenderJob)
        .where(
            db_models.RenderJob.id == job_id,
            db_models.RenderJob.status.in_(
                (RenderJobStatus.PARTIAL_READY.value, RenderJobStatus.SUCCEEDED.value)
            ),
            db_models.RenderJob.render_done_notified_at.is_(None),
        )
        .values(render_done_notified_at=now)
    )
    if claimed.rowcount != 1:
        db_session.rollback()
        return None
    db_session.commit()
    return get_render_done_notification_context(db_session, job_id)


class RenderJobService:
    def __init__(
        self,
        db_session: Session,
        floorplan_service: FloorPlanService,
        quota_service: QuotaService,
        queue: RenderJobQueue,
        scene_max_retries: int = 3,
        storage: Storage | None = None,
    ) -> None:
        self.db_session = db_session
        self.floorplan_service = floorplan_service
        self.quota_service = quota_service
        self.queue = queue
        self.scene_max_retries = scene_max_retries
        self.storage = storage

    def create_render_job(
        self,
        user_id: str,
        request: CreateRenderJobRequest,
        *,
        tenant_id: str,
        idempotency_key: str | None = None,
    ) -> RenderJob:
        idempotency_key = self._normalize_idempotency_key(idempotency_key)
        if idempotency_key is not None:
            existing_job = self._find_job_by_idempotency_key(user_id, idempotency_key)
            if existing_job is not None:
                return self.get_render_job(user_id=user_id, job_id=existing_job.id)

        self._require_default_ai_model(tenant_id)
        quota = self.quota_service.get_today_quota(user_id)
        if quota.remaining <= 0:
            raise QuotaExceededError(user_id)

        style_template = self._get_available_style_template(request.style_template_id)
        floorplan_snapshot, structure_snapshot = self._resolve_snapshots(
            request.plan_id,
            structure_snapshot_id=request.structure_snapshot_id,
            user_id=user_id,
        )
        self._require_usable_structure(structure_snapshot, plan_id=request.plan_id)

        # 逐空间渲染:解析+校验选中房间前置于建 job(拒绝时不建 job、不扣配额)
        room_name_overrides = self._resolve_room_name_overrides(request)
        room_cameras = self._resolve_room_cameras(request)
        selected_room_ids = self._normalize_selected_room_ids(request.structure_room_ids)
        scene_rooms = self._resolve_initial_scene_rooms(
            structure_snapshot,
            room_name_overrides,
            selected_room_ids,
        )
        if selected_room_ids is not None and not scene_rooms:
            raise NoRenderableRoomsError(sorted(selected_room_ids))
        missing_camera_room_ids = [
            room_id
            for room_id, _room_type in scene_rooms
            if room_id is None or room_id not in room_cameras
        ]
        if missing_camera_room_ids:
            raise SceneSpecFreezeError(
                "input_camera_required",
                "缺少待渲空间的完整用户相机: "
                + ", ".join(str(room_id) for room_id in missing_camera_room_ids),
            )

        # 原则 #10「配置变更只影响新任务」:建单前读取与 worker 同源的 effective 配置,
        # 冻结链路/模型(非密钥)/质量/尺寸契约进 job;创建后再改运营配置不影响本任务。
        renderer_config_snapshot = build_renderer_config_snapshot(
            self.db_session, tenant_id
        )

        # 创建事务由本方法负责：job/scenes/冻结/配额/outbox 任一失败都显式回滚，
        # 避免调用方捕获异常后继续 commit 写出残缺任务。
        outbox_event = None
        try:
            job = db_models.RenderJob(
                id=str(uuid4()),
                tenant_id=tenant_id,
                user_id=user_id,
                floor_plan_snapshot_id=floorplan_snapshot.id,
                structure_snapshot_id=structure_snapshot.id,
                style_template_id=style_template.id,
                idempotency_key=idempotency_key,
                status=self._creation_ready_status().value,
                renderer_config_snapshot_json=renderer_config_snapshot,
            )
            self.db_session.add(job)
            self.db_session.flush()

            scenes: list[db_models.RenderScene] = []
            for structure_room_id, room_type in scene_rooms:
                scene = db_models.RenderScene(
                    id=str(uuid4()),
                    render_job_id=job.id,
                    room_type=room_type,
                    structure_room_id=structure_room_id,
                    camera_params=room_cameras.get(structure_room_id or ""),
                    status=RenderSceneStatus.PENDING.value,
                )
                self.db_session.add(scene)
                scenes.append(scene)
            self.db_session.flush()

            # SCENE-002:逐场景冻结 SceneSpecSnapshot（扣配额/outbox 之前）
            # BINDING-CONTEXT-001-C：binding_preparation_token 必填，服务端装载持久化
            # prepare 快照冻结（不重解析）；不存在 None/asset_bindings 兼容路径。
            from app.domains.rendering.binding_preparation import (
                BindingPreparationService,
            )

            preparation_snapshot = BindingPreparationService(
                self.db_session
            ).load_for_submit(
                token=request.binding_preparation_token,
                user_id=user_id,
                tenant_id=tenant_id,
                structure_snapshot_id=structure_snapshot.id,
                structure_room_ids=request.structure_room_ids,
                style_template_id=request.style_template_id,
            )
            freeze_job_scenes(
                self.db_session,
                job=job,
                structure_snapshot=structure_snapshot,
                style_template=style_template,
                scenes=scenes,
                preparation_snapshot=preparation_snapshot,
            )
            BindingPreparationService(self.db_session).mark_consumed(
                preparation_snapshot, job.id
                )

            self.quota_service.deduct_for_render_job(
                user_id=user_id, render_job_id=job.id, commit=False
            )

            outbox = OutboxService(self.db_session)
            outbox_event = outbox.write_event(
                tenant_id=tenant_id,
                event_type="render.job.enqueue",
                aggregate_id=job.id,
                payload={"job_id": job.id},
            )

            self.db_session.commit()
        except IntegrityError:
            self.db_session.rollback()
            if idempotency_key is not None:
                existing_job = self._find_job_by_idempotency_key(user_id, idempotency_key)
                if existing_job is not None:
                    return self.get_render_job(user_id=user_id, job_id=existing_job.id)
            raise
        except Exception:
            self.db_session.rollback()
            raise

        try:
            self.queue.enqueue_render_job(job.id)
            assert outbox_event is not None
            outbox_event.status = "published"
            outbox_event.published_at = datetime.now(UTC)
            self.db_session.commit()
        except Exception:
            log_event("render.job.enqueue_deferred", render_job_id=job.id)

        self.db_session.expire_all()
        return self.get_render_job(user_id=user_id, job_id=job.id)

    def get_render_job(self, user_id: str, job_id: str) -> RenderJob:
        job = self._find_render_job_with_details(
            job_id=job_id,
            user_id=user_id,
        )
        if job is None:
            raise RenderJobNotFoundError(job_id)
        return self._to_render_job_schema(job)

    def get_admin_render_job(self, job_id: str) -> AdminRenderJobDetail:
        job = self._find_render_job_with_details(
            job_id=job_id,
            include_execution_evidence=True,
        )
        if job is None:
            raise RenderJobNotFoundError(job_id)
        render_job = self._to_render_job_schema(job, include_all_assets=True)
        return AdminRenderJobDetail(
            **render_job.model_dump(),
            renderer_config_snapshot=job.renderer_config_snapshot_json,
            execution_details=self._build_execution_details(job),
        )

    def list_user_render_jobs(
        self,
        user_id: str,
        status: RenderJobStatus | None = None,
    ) -> list[RenderJobListItem]:
        query = select(db_models.RenderJob).where(db_models.RenderJob.user_id == user_id)
        if status is not None:
            query = query.where(db_models.RenderJob.status == status.value)

        jobs = self.db_session.scalars(
            query.order_by(
                desc(db_models.RenderJob.updated_at),
                desc(db_models.RenderJob.created_at),
            ).options(
                selectinload(db_models.RenderJob.floor_plan_snapshot),
                selectinload(db_models.RenderJob.style_template),
                selectinload(db_models.RenderJob.scenes),
            )
        ).all()
        return [self._to_render_job_list_item_schema(job) for job in jobs]

    def get_user_render_space_task_summary(
        self,
        user_id: str,
        *,
        structure_snapshot_id: str,
        style_template_id: str,
    ) -> RenderSpaceTaskSummary:
        job_model = db_models.RenderJob
        scene_model = db_models.RenderScene
        scope = (
            job_model.user_id == user_id,
            job_model.structure_snapshot_id == structure_snapshot_id,
            job_model.style_template_id == style_template_id,
        )
        # 在数据库中选出每房最新记录，历史数量不再决定详情查询数量和响应体积。
        # 排序与原列表恢复一致，补充稳定主键以消除相同时间戳时的不确定性。
        ranked_scenes = (
            select(
                scene_model.id.label("scene_id"),
                func.row_number().over(
                    partition_by=scene_model.structure_room_id,
                    order_by=(
                        desc(job_model.updated_at),
                        desc(job_model.created_at),
                        desc(job_model.id),
                        desc(scene_model.id),
                    ),
                ).label("room_rank"),
            )
            .join(job_model, job_model.id == scene_model.render_job_id)
            .where(
                *scope,
                scene_model.structure_room_id.is_not(None),
                scene_model.structure_room_id != "",
            )
            .subquery()
        )
        scenes = self.db_session.scalars(
            select(scene_model)
            .join(ranked_scenes, ranked_scenes.c.scene_id == scene_model.id)
            .join(job_model, job_model.id == scene_model.render_job_id)
            .where(ranked_scenes.c.room_rank == 1)
            .order_by(
                desc(job_model.updated_at),
                desc(job_model.created_at),
                desc(job_model.id),
                scene_model.structure_room_id,
            )
            .options(
                selectinload(scene_model.render_job).load_only(
                    job_model.id,
                    job_model.status,
                    job_model.created_at,
                    job_model.updated_at,
                    job_model.renderer_config_snapshot_json,
                ),
                selectinload(scene_model.assets),
                selectinload(scene_model.scene_spec_snapshot),
            )
        ).all()
        # 与每房最新展示分开计算；被新终态覆盖的旧活动任务仍然阻止并发建单。
        active_job_ids = list(self.db_session.scalars(
            select(job_model.id)
            .where(*scope, job_model.status.in_(ACTIVE_RENDER_JOB_STATUSES))
            .order_by(desc(job_model.updated_at), desc(job_model.id))
        ).all())
        reports_by_asset = self._load_shadow_quality_reports([
            asset.id
            for scene in scenes
            for asset in scene.assets
            if asset.id == scene.selected_asset_id
            or (scene.selected_asset_id is None and asset.status == "selected")
        ])
        scenes_by_job: dict[str, list[db_models.RenderScene]] = {}
        for scene in scenes:
            scenes_by_job.setdefault(scene.render_job_id, []).append(scene)
        jobs: list[RenderSpaceTaskJob] = []
        for job_scenes in scenes_by_job.values():
            job = job_scenes[0].render_job
            shadow_quality = self._build_shadow_quality_summaries(
                job, job_scenes, reports_by_asset=reports_by_asset,
            )
            jobs.append(RenderSpaceTaskJob(
                id=job.id,
                status=RenderJobStatus(job.status),
                scenes=[
                    self._to_render_scene_schema(
                        scene, shadow_quality=shadow_quality[scene.id],
                    )
                    for scene in job_scenes
                ],
                created_at=job.created_at,
                updated_at=job.updated_at,
            ))
        return RenderSpaceTaskSummary(
            structure_snapshot_id=structure_snapshot_id,
            style_template_id=style_template_id,
            jobs=jobs,
            active_job_ids=active_job_ids,
        )

    def list_admin_render_jobs(self) -> list[RenderJob]:
        jobs = self.db_session.scalars(
            select(db_models.RenderJob)
            .order_by(desc(db_models.RenderJob.created_at))
            .options(
                selectinload(db_models.RenderJob.floor_plan_snapshot),
                selectinload(db_models.RenderJob.structure_snapshot),
                selectinload(db_models.RenderJob.style_template),
                selectinload(db_models.RenderJob.scenes).selectinload(
                    db_models.RenderScene.assets
                ),
            )
        ).all()
        return [self._to_render_job_schema(job, include_all_assets=True) for job in jobs]

    def expire_stale_jobs(
        self,
        now: datetime,
        expire_after_minutes: int,
    ) -> int:
        cutoff = now - timedelta(minutes=expire_after_minutes)
        active_status_values = [status.value for status in ACTIVE_RENDER_JOB_STATUSES]
        # 排除仍持未过期场景租约的 job(OPT1-6 第二道防线):心跳落地后此条冗余
        # (lease 420s < 过期窗,有效租约蕴含 job 刚被 touch),保留以护住"lease 被配得
        # 大于过期窗"的错配,避免正在渲染的场景被误过期。
        has_active_scene_lease = (
            select(db_models.RenderScene.id)
            .where(
                db_models.RenderScene.render_job_id == db_models.RenderJob.id,
                db_models.RenderScene.status == RenderSceneStatus.RENDERING.value,
                db_models.RenderScene.lease_expires_at.is_not(None),
                db_models.RenderScene.lease_expires_at > now,
            )
            .exists()
        )
        jobs = self.db_session.scalars(
            select(db_models.RenderJob).where(
                db_models.RenderJob.status.in_(active_status_values),
                db_models.RenderJob.updated_at <= cutoff,
                ~has_active_scene_lease,
            )
        ).all()

        for job in jobs:
            ensure_render_job_transition_allowed(
                RenderJobStatus(job.status),
                RenderJobStatus.EXPIRED,
            )
            job.status = RenderJobStatus.EXPIRED.value
            job.failure_summary = f"任务超过 {expire_after_minutes} 分钟无进展，已过期"

        self.db_session.commit()
        return len(jobs)

    def reclaim_expired_scene_leases(
        self,
        now: datetime,
        grace_seconds: int,
    ) -> int:
        """回收 worker 崩溃后卡在 RENDERING 的场景(OPT1-5):超租约 + grace 则重置回 PENDING。

        重置视作进展——刷新所属活跃 job 的 updated_at(避免被 expire_stale_jobs 误判过期)
        并重新入队。job 锁天然防止与仍存活的执行者双跑。
        """
        cutoff = now - timedelta(seconds=grace_seconds)
        stuck_scenes = self.db_session.scalars(
            select(db_models.RenderScene)
            .where(
                db_models.RenderScene.status == RenderSceneStatus.RENDERING.value,
                db_models.RenderScene.lease_expires_at.is_not(None),
                db_models.RenderScene.lease_expires_at < cutoff,
            )
            .options(selectinload(db_models.RenderScene.render_job))
        ).all()

        affected_active_job_ids: set[str] = set()
        for scene in stuck_scenes:
            scene.status = RenderSceneStatus.PENDING.value
            scene.claim_token = None
            scene.claimed_at = None
            scene.heartbeat_at = None
            scene.lease_expires_at = None
            # 崩溃执行者留下的 RUNNING attempt 收敛为 INTERRUPTED(OPT1-13):
            # 旧执行者返回时终态条件更新 WHERE status='RUNNING' 会 no-op。
            # 与 worker 抢占收敛共用同一实现(attempt_fencing),语义不漂移。
            interrupt_running_attempts(self.db_session, scene.id, now=now)
            job = scene.render_job
            if RenderJobStatus(job.status) in ACTIVE_RENDER_JOB_STATUSES:
                job.updated_at = now
                affected_active_job_ids.add(job.id)

        self.db_session.commit()
        for job_id in affected_active_job_ids:
            self.queue.enqueue_render_job(job_id)
        return len(stuck_scenes)

    def retry_failed_scene_for_user(
        self,
        user_id: str,
        job_id: str,
        scene_id: str,
    ) -> RetryRenderSceneResponse:
        """C 端/鉴权入口:校验 job 归属后再走 retry_failed_scene。"""
        job = self._find_render_job_with_details(job_id=job_id, user_id=user_id)
        if job is None:
            raise RenderJobNotFoundError(job_id)
        if not any(scene.id == scene_id for scene in job.scenes):
            raise RenderSceneNotFoundError(scene_id)
        return self.retry_failed_scene(scene_id)

    def reverse_quota_for_user(self, user_id: str, job_id: str):
        """C 端失败冲正:仅系统/供应商归因且终态失败时可退当日额度。"""
        from app.domains.quotas.schemas import QuotaSummary

        job = self._find_render_job_with_details(job_id=job_id, user_id=user_id)
        if job is None:
            raise RenderJobNotFoundError(job_id)
        summary: QuotaSummary = self.quota_service.reverse_for_render_job(
            user_id, job_id
        )
        return summary

    def retry_failed_scene(
        self,
        scene_id: str,
        commit: bool = True,
        enqueue: bool = True,
    ) -> RetryRenderSceneResponse:
        scene = self.db_session.scalar(
            select(db_models.RenderScene)
            .where(db_models.RenderScene.id == scene_id)
            .options(selectinload(db_models.RenderScene.render_job))
        )
        if scene is None:
            raise RenderSceneNotFoundError(scene_id)
        if scene.status != RenderSceneStatus.FAILED.value:
            raise RenderSceneNotRetryableError(scene_id)

        job = scene.render_job
        current_job_status = RenderJobStatus(job.status)
        if current_job_status not in {
            RenderJobStatus.FAILED,
            RenderJobStatus.PARTIAL_READY,
        }:
            raise RenderSceneNotRetryableError(scene_id)

        has_reversal = self.db_session.scalar(
            select(db_models.DailyQuotaLedger.id).where(
                db_models.DailyQuotaLedger.render_job_id == job.id,
                db_models.DailyQuotaLedger.entry_type == "reversal",
            )
        )
        if has_reversal is not None:
            raise RenderSceneNotRetryableError(scene_id)

        if scene.retry_count >= self.scene_max_retries:
            raise RenderSceneRetryLimitError(
                scene_id, scene.retry_count, self.scene_max_retries
            )

        ensure_render_job_transition_allowed(
            current_job_status,
            RenderJobStatus.RENDERING,
        )
        job.status = RenderJobStatus.RENDERING.value

        scene.status = RenderSceneStatus.PENDING.value
        scene.failure_reason = None
        scene.failure_code = None
        scene.failure_origin = None
        scene.retry_count += 1
        job.failure_summary = None

        if commit:
            self.db_session.commit()
        else:
            self.db_session.flush()

        if enqueue:
            self.queue.enqueue_render_job(job.id)
        return RetryRenderSceneResponse(
            scene_id=scene.id,
            status=RenderSceneStatus.PENDING,
            retry_count=scene.retry_count,
        )

    def _creation_ready_status(self) -> RenderJobStatus:
        ensure_render_job_transition_allowed(
            RenderJobStatus.CREATED,
            RenderJobStatus.PLAN_RESOLVED,
        )
        ensure_render_job_transition_allowed(
            RenderJobStatus.PLAN_RESOLVED,
            RenderJobStatus.STRUCTURE_READY,
        )
        ensure_render_job_transition_allowed(
            RenderJobStatus.STRUCTURE_READY,
            RenderJobStatus.QUEUED,
        )
        return RenderJobStatus.QUEUED

    def _normalize_idempotency_key(self, idempotency_key: str | None) -> str | None:
        if idempotency_key is None:
            return None
        normalized = idempotency_key.strip()
        return normalized or None

    def _require_default_ai_model(self, tenant_id: str) -> None:
        try:
            AiModelService(self.db_session).get_default_entity(tenant_id=tenant_id)
        except AiModelNotFoundError as error:
            raise DefaultAiModelNotConfiguredError(tenant_id) from error

    def _find_job_by_idempotency_key(
        self,
        user_id: str,
        idempotency_key: str,
    ) -> db_models.RenderJob | None:
        return self.db_session.scalar(
            select(db_models.RenderJob).where(
                db_models.RenderJob.user_id == user_id,
                db_models.RenderJob.idempotency_key == idempotency_key,
            )
        )

    def _find_render_job_with_details(
        self,
        job_id: str,
        user_id: str | None = None,
        *,
        include_execution_evidence: bool = False,
    ) -> db_models.RenderJob | None:
        query = select(db_models.RenderJob).where(db_models.RenderJob.id == job_id)
        if user_id is not None:
            query = query.where(db_models.RenderJob.user_id == user_id)

        options = [
            selectinload(db_models.RenderJob.floor_plan_snapshot),
            selectinload(db_models.RenderJob.structure_snapshot),
            selectinload(db_models.RenderJob.style_template),
            selectinload(db_models.RenderJob.scenes).selectinload(
                db_models.RenderScene.assets
            ),
        ]
        if include_execution_evidence:
            options.extend(
                [
                    selectinload(db_models.RenderJob.scenes).selectinload(
                        db_models.RenderScene.attempts
                    ),
                    selectinload(db_models.RenderJob.scenes).selectinload(
                        db_models.RenderScene.scene_spec_snapshot
                    ),
                ]
            )
        return self.db_session.scalar(
            query.options(*options)
        )

    def _build_execution_details(
        self,
        job: db_models.RenderJob,
    ) -> list[RenderSceneExecutionDetail]:
        scenes = sorted(job.scenes, key=lambda scene: scene.room_type)
        scene_ids = [scene.id for scene in scenes]
        if not scene_ids:
            return []

        reports = list(
            self.db_session.scalars(
                select(db_models.RenderQualityReport)
                .where(db_models.RenderQualityReport.render_scene_id.in_(scene_ids))
                .order_by(
                    db_models.RenderQualityReport.created_at,
                    db_models.RenderQualityReport.id,
                )
            )
        )
        decisions = list(
            self.db_session.scalars(
                select(db_models.RenderRecoveryDecision)
                .where(db_models.RenderRecoveryDecision.render_scene_id.in_(scene_ids))
                .order_by(
                    db_models.RenderRecoveryDecision.created_at,
                    db_models.RenderRecoveryDecision.id,
                )
            )
        )
        decision_report_ids: dict[str, list[str]] = {}
        if decisions:
            links = self.db_session.scalars(
                select(db_models.RenderRecoveryDecisionReport).where(
                    db_models.RenderRecoveryDecisionReport.render_recovery_decision_id.in_(
                        [decision.id for decision in decisions]
                    )
                )
            ).all()
            for link in links:
                decision_report_ids.setdefault(
                    link.render_recovery_decision_id, []
                ).append(link.render_quality_report_id)

        reports_by_scene: dict[str, list[db_models.RenderQualityReport]] = {}
        for report in reports:
            reports_by_scene.setdefault(report.render_scene_id, []).append(report)
        decisions_by_scene: dict[str, list[db_models.RenderRecoveryDecision]] = {}
        for decision in decisions:
            decisions_by_scene.setdefault(decision.render_scene_id, []).append(decision)

        return [
            RenderSceneExecutionDetail(
                scene_id=scene.id,
                selected_asset_id=scene.selected_asset_id,
                retry_count=scene.retry_count,
                scene_spec_snapshot=self._to_scene_spec_snapshot_schema(
                    scene.scene_spec_snapshot
                ),
                control_maps=self._build_control_map_artifacts(job, scene),
                attempts=[
                    self._to_render_attempt_detail(attempt)
                    for attempt in sorted(
                        scene.attempts,
                        key=lambda attempt: (
                            attempt.started_at or attempt.created_at,
                            attempt.attempt_type,
                            attempt.attempt_no,
                            attempt.id,
                        ),
                    )
                ],
                quality_reports=[
                    self._to_render_quality_report_detail(report)
                    for report in reports_by_scene.get(scene.id, [])
                ],
                recovery_decisions=[
                    self._to_recovery_decision_detail(
                        decision,
                        decision_report_ids.get(decision.id, []),
                    )
                    for decision in decisions_by_scene.get(scene.id, [])
                ],
            )
            for scene in scenes
        ]

    def _to_scene_spec_snapshot_schema(
        self,
        snapshot: db_models.SceneSpecSnapshot | None,
    ) -> RenderSceneSpecSnapshot | None:
        if snapshot is None:
            return None
        try:
            parsed = json.loads(snapshot.canonical_json)
        except (TypeError, ValueError):
            parsed = {"_raw": snapshot.canonical_json}
        if not isinstance(parsed, dict):
            parsed = {"_value": parsed}
        return RenderSceneSpecSnapshot(
            id=snapshot.id,
            schema_version=snapshot.schema_version,
            content_hash=snapshot.content_hash,
            revision=snapshot.revision,
            spec=parsed,
            created_at=snapshot.created_at,
        )

    def _build_control_map_artifacts(
        self,
        job: db_models.RenderJob,
        scene: db_models.RenderScene,
    ) -> list[RenderControlMapArtifact]:
        attempts_by_id = {attempt.id: attempt for attempt in scene.attempts}
        attempts_by_asset_id = {
            attempt.asset_id: attempt
            for attempt in scene.attempts
            if attempt.asset_id is not None
        }
        artifacts: dict[
            tuple[str | None, str, str],
            RenderControlMapArtifact,
        ] = {}
        for asset in sorted(scene.assets, key=lambda item: item.id):
            provenance = asset.provenance_manifest_json or {}
            generation_attempt_id = provenance.get("generation_attempt_id")
            if not isinstance(generation_attempt_id, str):
                inferred_attempt = attempts_by_asset_id.get(asset.id)
                generation_attempt_id = (
                    inferred_attempt.id if inferred_attempt is not None else None
                )
            generation_attempt = (
                attempts_by_id.get(generation_attempt_id)
                if generation_attempt_id is not None
                else None
            )
            for entry in provenance.get("control_maps_sent") or []:
                if not isinstance(entry, Mapping):
                    continue
                role = entry.get("role")
                delivery = entry.get("delivery")
                content_hash = entry.get("content_hash")
                if not all(
                    isinstance(value, str) and value
                    for value in (role, delivery, content_hash)
                ):
                    continue
                map_id = entry.get("map_id")
                map_id = map_id if isinstance(map_id, str) and map_id else None
                order = entry.get("order")
                order = order if isinstance(order, int) else None
                stored_path = entry.get("object_path")
                object_path = (
                    stored_path
                    if isinstance(stored_path, str) and stored_path
                    else None
                )
                key = (generation_attempt_id, map_id or role, content_hash)
                artifact = artifacts.get(key)
                if artifact is None:
                    attempt_no = (
                        generation_attempt.attempt_no
                        if generation_attempt is not None
                        else None
                    )
                    artifact = RenderControlMapArtifact(
                        role=role,
                        delivery=delivery,
                        content_hash=content_hash,
                        generation_attempt_id=generation_attempt_id,
                        generation_attempt_no=attempt_no,
                        object_path=object_path,
                        image_url=self._signed_artifact_url(object_path),
                        map_id=map_id,
                        order=order,
                    )
                    artifacts[key] = artifact
                if asset.id not in artifact.source_asset_ids:
                    artifact.source_asset_ids.append(asset.id)
        return sorted(
            artifacts.values(),
            key=lambda item: (
                item.generation_attempt_no or 0,
                item.order if item.order is not None else 99,
                item.map_id or "",
                {
                    "whitebox": 0,
                    "semantic": 1,
                    "style_ref": 2,
                    "instance": 3,
                    "depth": 4,
                }.get(item.role, 99),
                item.content_hash,
            ),
        )

    def _signed_artifact_url(self, object_path: str | None) -> str | None:
        if object_path is None or self.storage is None:
            return None
        try:
            return self.storage.signed_url(object_path, 3600)
        except Exception:  # noqa: BLE001 - 中间产物签名失败不阻断详情主数据。
            return None

    def _to_render_attempt_detail(
        self,
        attempt: db_models.RenderAttempt,
    ) -> RenderAttemptDetail:
        return RenderAttemptDetail(
            id=attempt.id,
            attempt_type=attempt.attempt_type,
            attempt_no=attempt.attempt_no,
            status=attempt.status,
            model_protocol=attempt.model_protocol,
            model_name=attempt.model_name,
            model_params=attempt.model_params_json,
            prompt=attempt.prompt,
            negative_prompt=attempt.negative_prompt,
            control_image_hash=attempt.control_image_hash,
            seed=attempt.seed,
            provider_request_id=attempt.provider_request_id,
            started_at=attempt.started_at,
            finished_at=attempt.finished_at,
            duration_ms=attempt.duration_ms,
            error_code=attempt.error_code,
            usage=attempt.usage_json,
            unit_price_snapshot=attempt.unit_price_snapshot_json,
            asset_id=attempt.asset_id,
            input_hash=attempt.input_hash,
            renderer_config_hash=attempt.renderer_config_hash,
            output_manifest_hash=attempt.output_manifest_hash,
            runtime_version=attempt.runtime_version_json,
        )

    def _to_render_quality_report_detail(
        self,
        report: db_models.RenderQualityReport,
    ) -> RenderQualityReportDetail:
        return RenderQualityReportDetail(
            id=report.id,
            asset_id=report.render_asset_id,
            source_attempt_id=report.source_attempt_id,
            report_type=report.report_type,
            schema_version=report.schema_version,
            policy_version=report.policy_version,
            mode=report.mode,
            decision=report.decision,
            input_hash=report.input_hash,
            input_hashes=report.input_hashes_json,
            report_hash=report.report_hash,
            rule_versions=report.rule_versions_json,
            metrics=report.metrics_json,
            issues=report.issues_json,
            runtime_version=report.runtime_version_json,
            created_at=report.created_at,
        )

    def _to_recovery_decision_detail(
        self,
        decision: db_models.RenderRecoveryDecision,
        report_ids: list[str],
    ) -> RenderRecoveryDecisionDetail:
        return RenderRecoveryDecisionDetail(
            id=decision.id,
            source_asset_id=decision.source_asset_id,
            mode=decision.mode,
            policy_version=decision.policy_version,
            policy_hash=decision.policy_hash,
            decision_hash=decision.decision_hash,
            action=decision.action,
            reason_code=decision.reason_code,
            decision=decision.decision_json,
            provenance=decision.provenance_json,
            quality_report_ids=sorted(report_ids),
            created_at=decision.created_at,
        )

    def _get_available_style_template(self, template_id: str) -> db_models.StyleTemplate:
        seed_default_style_templates(self.db_session)
        style_template = self.db_session.get(db_models.StyleTemplate, template_id)
        if style_template is None or not style_template.enabled:
            raise StyleTemplateUnavailableError(template_id)
        return style_template

    def _require_usable_structure(
        self,
        structure_snapshot: db_models.StructureSnapshot,
        *,
        plan_id: str,
    ) -> None:
        """扣配额前的硬闸(OPT1-14):构建 SpatialModel 后须至少一个语义有效房间。

        拦住 OPT1-2 原始层校验漏过的洞——复用快照 rooms 非空但轮廓全解析失败、
        坐标 NaN/退化等,否则管线会静默产出与户型无关的纯文生图并照常扣费。
        """
        model = SpatialModelBuilder().build(structure_snapshot_source(structure_snapshot))
        validation = validate_spatial_model(model)
        # 结构完整度记录(观测数据,不固化 DB 列——OPT3-2 失败归因体系再考虑)
        log_event(
            "render.job.structure_completeness",
            plan_id=plan_id,
            structure_snapshot_id=structure_snapshot.id,
            total_rooms=validation.total_rooms,
            valid_rooms=len(validation.valid_room_ids),
            issue_codes=sorted(set(validation.issues.values())),
        )
        if not validation.is_usable:
            raise StructureSemanticInvalidError(sorted(set(validation.issues.values())))

    def _resolve_snapshots(
        self,
        plan_id: str,
        *,
        structure_snapshot_id: str | None = None,
        user_id: str,
    ) -> tuple[db_models.FloorPlanSnapshot, db_models.StructureSnapshot]:
        if structure_snapshot_id is not None:
            normalized_id = structure_snapshot_id.strip()
            if not normalized_id:
                raise StructureSnapshotNotFoundError(structure_snapshot_id)
            return self._resolve_explicit_structure_snapshot(
                plan_id,
                normalized_id,
                user_id=user_id,
            )

        reusable_snapshots = self._find_reusable_snapshots(plan_id)
        if reusable_snapshots is not None:
            return reusable_snapshots

        created = self.floorplan_service.create_snapshots(plan_id)
        floorplan_snapshot = self.db_session.get(
            db_models.FloorPlanSnapshot,
            created.floor_plan_snapshot.id,
        )
        structure_snapshot = self.db_session.get(
            db_models.StructureSnapshot,
            created.structure_snapshot.id,
        )
        if floorplan_snapshot is None or structure_snapshot is None:
            raise RuntimeError("created snapshots are missing from the current session")
        return floorplan_snapshot, structure_snapshot

    def _resolve_explicit_structure_snapshot(
        self,
        plan_id: str,
        structure_snapshot_id: str,
        *,
        user_id: str,
    ) -> tuple[db_models.FloorPlanSnapshot, db_models.StructureSnapshot]:
        structure_snapshot = self.db_session.scalar(
            select(db_models.StructureSnapshot)
            .where(db_models.StructureSnapshot.id == structure_snapshot_id)
            .options(selectinload(db_models.StructureSnapshot.floor_plan_snapshot))
        )
        if structure_snapshot is None:
            raise StructureSnapshotNotFoundError(structure_snapshot_id)
        if (
            structure_snapshot.created_by_user_id is not None
            and structure_snapshot.created_by_user_id != user_id
        ):
            raise StructureSnapshotNotFoundError(structure_snapshot_id)
        floorplan_snapshot = structure_snapshot.floor_plan_snapshot
        if floorplan_snapshot is None:
            raise StructureSnapshotNotFoundError(structure_snapshot_id)
        if floorplan_snapshot.source_plan_id != plan_id:
            raise StructureSnapshotPlanMismatchError(structure_snapshot_id, plan_id)
        return floorplan_snapshot, structure_snapshot

    def _find_reusable_snapshots(
        self,
        plan_id: str,
    ) -> tuple[db_models.FloorPlanSnapshot, db_models.StructureSnapshot] | None:
        floorplan_snapshot = self.db_session.scalar(
            select(db_models.FloorPlanSnapshot)
            .where(db_models.FloorPlanSnapshot.source_plan_id == plan_id)
            .order_by(desc(db_models.FloorPlanSnapshot.created_at))
        )
        if floorplan_snapshot is None:
            return None

        structure_snapshot = self.db_session.scalar(
            select(db_models.StructureSnapshot)
            .where(
                db_models.StructureSnapshot.floor_plan_snapshot_id == floorplan_snapshot.id,
                db_models.StructureSnapshot.source_structure_snapshot_id.is_(None),
                db_models.StructureSnapshot.created_by_user_id.is_(None),
            )
            .order_by(desc(db_models.StructureSnapshot.created_at))
        )
        if structure_snapshot is None:
            return None
        if not structure_snapshot.rooms:
            return None
        return floorplan_snapshot, structure_snapshot

    def _to_render_job_schema(
        self,
        job: db_models.RenderJob,
        *,
        include_all_assets: bool = False,
    ) -> RenderJob:
        scenes = sorted(job.scenes, key=lambda scene: scene.room_type)
        completed_scene_count = sum(
            scene.status == RenderSceneStatus.SUCCEEDED.value for scene in scenes
        )
        failed_scene_count = sum(
            scene.status == RenderSceneStatus.FAILED.value for scene in scenes
        )
        shadow_quality_by_scene = self._build_shadow_quality_summaries(job, scenes)
        return RenderJob(
            id=job.id,
            user_id=job.user_id,
            status=RenderJobStatus(job.status),
            floor_plan_snapshot=self._to_floorplan_snapshot_schema(
                job.floor_plan_snapshot
            ),
            structure_snapshot=self._to_structure_snapshot_schema(job.structure_snapshot),
            style_template=self._to_style_template_schema(job.style_template),
            scenes=[
                self._to_render_scene_schema(
                    scene,
                    include_all_assets=include_all_assets,
                    shadow_quality=shadow_quality_by_scene[scene.id],
                )
                for scene in scenes
            ],
            completed_scene_count=completed_scene_count,
            failed_scene_count=failed_scene_count,
            failure_summary=job.failure_summary,
            input_profile=self._build_render_input_profile(job),
            created_at=job.created_at,
            updated_at=job.updated_at,
        )

    def _to_render_job_list_item_schema(
        self,
        job: db_models.RenderJob,
    ) -> RenderJobListItem:
        scenes = sorted(job.scenes, key=lambda scene: scene.room_type)
        completed_scene_count = sum(
            scene.status == RenderSceneStatus.SUCCEEDED.value for scene in scenes
        )
        failed_scene_count = sum(
            scene.status == RenderSceneStatus.FAILED.value for scene in scenes
        )
        return RenderJobListItem(
            id=job.id,
            status=RenderJobStatus(job.status),
            floor_plan_snapshot=self._to_floorplan_snapshot_schema(
                job.floor_plan_snapshot
            ),
            style_template=self._to_style_template_schema(job.style_template),
            completed_scene_count=completed_scene_count,
            failed_scene_count=failed_scene_count,
            failure_summary=job.failure_summary,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )

    def _to_floorplan_snapshot_schema(
        self,
        floorplan: db_models.FloorPlanSnapshot | None,
    ) -> FloorPlanSnapshot | None:
        if floorplan is None:
            return None
        return FloorPlanSnapshot(
            id=floorplan.id,
            source_plan_id=floorplan.source_plan_id,
            city=floorplan.city,
            community_name=floorplan.community_name,
            name=floorplan.name,
            area_square_meters=float(floorplan.area_square_meters),
            room_summary=floorplan.room_summary,
            raw_snapshot_url=floorplan.raw_snapshot_url,
        )

    def _to_structure_snapshot_schema(
        self,
        structure: db_models.StructureSnapshot | None,
    ) -> StructureSnapshot | None:
        if structure is None:
            return None
        return StructureSnapshot(
            id=structure.id,
            floor_plan_snapshot_id=structure.floor_plan_snapshot_id,
            rooms=structure.rooms,
            walls=structure.walls,
            openings=structure.openings,
            element_mesh_summary=structure.element_mesh_summary,
            raw_snapshot_url=structure.raw_snapshot_url,
            source_structure_snapshot_id=structure.source_structure_snapshot_id,
            created_by_user_id=structure.created_by_user_id,
            edit_revision=structure.edit_revision,
            edit_request_id=structure.edit_request_id,
            edit_operations=structure.edit_operations,
        )

    def _resolve_initial_scene_rooms(
        self,
        structure_snapshot: db_models.StructureSnapshot,
        room_name_overrides: Mapping[str, str],
        selected_room_ids: set[str] | None = None,
    ) -> list[tuple[str | None, str]]:
        rooms: list[tuple[str | None, str]] = []
        for index, room in enumerate(structure_snapshot.rooms or []):
            room_type = self._room_type_from_structure_room(
                room,
                index,
                room_name_overrides,
            )
            if room_type is None:
                continue
            room_id = (
                self._room_id_from_structure_room(room, index)
                if isinstance(room, Mapping)
                else None
            )
            # 逐空间渲染:仅保留被选中的房间
            if selected_room_ids is not None and room_id not in selected_room_ids:
                continue
            rooms.append((room_id, room_type))
        if selected_room_ids is not None:
            # 指定模式不兜底(空 → 上层报 NoRenderableRoomsError,不建空 job/不扣配额)
            return rooms
        return rooms or [(None, FALLBACK_RENDER_SCENE_ROOM_TYPE)]

    def _resolve_room_name_overrides(
        self,
        request: CreateRenderJobRequest,
    ) -> dict[str, str]:
        return {
            override.room_id.strip(): override.name.strip()
            for override in request.room_name_overrides
            if override.room_id.strip() and override.name.strip()
        }

    def _resolve_room_cameras(
        self,
        request: CreateRenderJobRequest,
    ) -> dict[str, dict]:
        """机位覆盖收敛为 structure_room_id → camera_params(scene JSON 列格式)。

        此处只做字段归一化；几何合法性及 R3 camera hash 在扣额事务内的
        SceneSpec 冻结阶段硬校验，禁止陈旧/出界机位静默回退。
        """
        return {
            override.room_id.strip(): {
                "v": 3,
                "eye": [override.eye_x_mm, override.eye_y_mm],
                "target": [override.target_x_mm, override.target_y_mm],
                "eye_height_mm": override.eye_height_mm,
                "target_height_mm": override.target_height_mm,
                "fov_horizontal_deg": override.fov_horizontal_deg,
                "selection_mode": "user",
            }
            for override in request.room_cameras
            if override.room_id.strip()
        }

    @staticmethod
    def _normalize_selected_room_ids(raw: list[str] | None) -> set[str] | None:
        """逐空间渲染:None → 整户(不过滤);列表 → 去空白后的 id 集合(空集将无匹配→报错)。"""
        if raw is None:
            return None
        return {room_id.strip() for room_id in raw if room_id and room_id.strip()}

    def _room_type_from_structure_room(
        self,
        room: object,
        index: int,
        room_name_overrides: Mapping[str, str],
    ) -> str | None:
        if not isinstance(room, Mapping):
            return None

        room_id = self._room_id_from_structure_room(room, index)
        if room_id in room_name_overrides:
            return room_name_overrides[room_id]

        room_type = self._clean_room_value(
            room.get("roomType") or room.get("room_type") or room.get("type")
        )
        room_name = self._clean_room_value(room.get("name") or room.get("roomName"))

        if room_type and room_type.casefold() not in UNKNOWN_ROOM_TYPE_VALUES:
            return room_type
        if room_name:
            return room_name
        if room_type:
            return room_type
        return f"空间 {index + 1}"

    def _room_id_from_structure_room(
        self,
        room: Mapping,
        index: int,
    ) -> str:
        return (
            self._clean_room_value(room.get("roomId"))
            or self._clean_room_value(room.get("id"))
            or f"room-{index}"
        )

    def _clean_room_value(self, value: object) -> str | None:
        if not isinstance(value, str):
            return None
        cleaned = value.strip()
        return cleaned or None

    def _to_style_template_schema(
        self,
        style_template: db_models.StyleTemplate | None,
    ) -> StyleTemplate | None:
        if style_template is None:
            return None
        return StyleTemplate(
            id=style_template.id,
            code=style_template.code,
            name=style_template.name,
            description=style_template.description,
            enabled=style_template.enabled,
            prompt_config=style_template.prompt_config,
        )

    def _to_render_scene_schema(
        self,
        scene: db_models.RenderScene,
        *,
        include_all_assets: bool = False,
        shadow_quality: RenderShadowQualitySummary | None = None,
    ) -> RenderScene:
        # 消费端默认只回 selected 候选;评测/管理端 include_all_assets 回全部候选(OPT1-13 S10)
        assets = sorted(scene.assets, key=lambda asset: asset.id)
        if not include_all_assets:
            assets = [asset for asset in assets if asset.status == "selected"]
        camera_viewport = None
        snapshot = scene.scene_spec_snapshot
        if snapshot is not None and snapshot.schema_version >= 2:
            try:
                payload = json.loads(snapshot.canonical_json)
                raw_viewport = (
                    (payload.get("presentation") or {}).get("viewport_contract")
                )
                if isinstance(raw_viewport, dict):
                    camera_viewport = CameraViewportContractV2.model_validate(
                        raw_viewport
                    )
            except (TypeError, ValueError):
                camera_viewport = None
        selected_asset = next(
            (
                asset
                for asset in scene.assets
                if asset.id == scene.selected_asset_id
                or (
                    scene.selected_asset_id is None
                    and asset.status == "selected"
                )
            ),
            None,
        )
        if selected_asset is not None:
            result_state = "ai_result"
            result_source = selected_asset.variant
        elif scene.status == RenderSceneStatus.FAILED.value:
            result_state = "failed"
            result_source = None
        elif camera_viewport is not None and camera_viewport.preview_asset_id:
            result_state = "preview_only"
            result_source = "camera_preview"
        else:
            result_state = "pending"
            result_source = None
        return RenderScene(
            id=scene.id,
            job_id=scene.render_job_id,
            room_type=scene.room_type,
            status=RenderSceneStatus(scene.status),
            assets=[self._to_render_asset_schema(asset) for asset in assets],
            failure_reason=scene.failure_reason,
            failure_code=scene.failure_code,
            failure_origin=scene.failure_origin,
            structure_room_id=scene.structure_room_id,
            camera_params=scene.camera_params,
            camera_viewport=camera_viewport,
            selected_asset_id=selected_asset.id if selected_asset is not None else None,
            result_state=result_state,
            result_source=result_source,
            shadow_quality=(
                shadow_quality
                or RenderShadowQualitySummary(status="not_applicable")
            ),
        )

    def _build_shadow_quality_summaries(
        self,
        job: db_models.RenderJob,
        scenes: list[db_models.RenderScene],
        *,
        reports_by_asset: dict[str, list[db_models.RenderQualityReport]] | None = None,
    ) -> dict[str, RenderShadowQualitySummary]:
        renderer_snapshot = (
            job.renderer_config_snapshot_json
            if isinstance(job.renderer_config_snapshot_json, dict)
            else {}
        )
        quality_gate = renderer_snapshot.get("quality_gate")
        quality_gate = quality_gate if isinstance(quality_gate, dict) else {}
        shadow_expected = any(
            quality_gate.get(key) == "shadow"
            for key in ("q2_mode", "q3_mode")
        )
        selected_by_scene = {
            scene.id: scene.selected_asset_id
            or next(
                (
                    asset.id
                    for asset in scene.assets
                    if asset.status == "selected"
                ),
                None,
            )
            for scene in scenes
        }
        selected_asset_ids = [
            asset_id for asset_id in selected_by_scene.values() if asset_id
        ]
        if reports_by_asset is None:
            reports_by_asset = self._load_shadow_quality_reports(selected_asset_ids)

        summaries: dict[str, RenderShadowQualitySummary] = {}
        for scene in scenes:
            selected_asset_id = selected_by_scene[scene.id]
            if selected_asset_id is None:
                summaries[scene.id] = RenderShadowQualitySummary(
                    status="not_applicable"
                )
                continue
            reports = reports_by_asset.get(selected_asset_id, [])
            if not reports:
                summaries[scene.id] = RenderShadowQualitySummary(
                    status="pending" if shadow_expected else "not_applicable"
                )
                continue
            report_types = sorted({report.report_type for report in reports})
            decisions = {report.decision for report in reports}
            if "FAIL" in decisions:
                decision = "FAIL"
            elif "UNKNOWN" in decisions:
                decision = "UNKNOWN"
            else:
                decision = "PASS"
            issue_codes = sorted(
                {
                    str(code)
                    for report in reports
                    for issue in (report.issues_json or [])
                    if isinstance(issue, dict)
                    for code in [issue.get("code") or issue.get("issue_code")]
                    if isinstance(code, str) and code
                }
            )
            summaries[scene.id] = RenderShadowQualitySummary(
                status=(
                    "completed"
                    if {"deterministic", "semantic"}.issubset(report_types)
                    else "partial"
                ),
                decision=decision,
                report_count=len(reports),
                report_types=report_types,
                issue_codes=issue_codes,
            )
        return summaries

    def _load_shadow_quality_reports(
        self,
        selected_asset_ids: list[str],
    ) -> dict[str, list[db_models.RenderQualityReport]]:
        reports_by_asset: dict[str, list[db_models.RenderQualityReport]] = {}
        if not selected_asset_ids:
            return reports_by_asset
        reports = self.db_session.scalars(
            select(db_models.RenderQualityReport)
            .where(
                db_models.RenderQualityReport.render_asset_id.in_(selected_asset_ids),
                db_models.RenderQualityReport.mode == "shadow",
            )
            .order_by(
                db_models.RenderQualityReport.created_at,
                db_models.RenderQualityReport.id,
            )
        ).all()
        for report in reports:
            reports_by_asset.setdefault(report.render_asset_id, []).append(report)
        return reports_by_asset

    def _build_render_input_profile(
        self,
        job: db_models.RenderJob,
    ) -> RenderInputProfile:
        snapshot = (
            job.renderer_config_snapshot_json
            if isinstance(job.renderer_config_snapshot_json, dict)
            else {}
        )
        model = snapshot.get("model")
        model = model if isinstance(model, dict) else {}
        input_contract = snapshot.get("input_contract")
        input_contract = input_contract if isinstance(input_contract, dict) else {}
        has_style_reference = any(
            self._scene_uses_style_reference(scene)
            for scene in job.scenes
        )
        structure_types = sorted(
            {
                str(value)
                for opening in (
                    job.structure_snapshot.openings
                    if job.structure_snapshot is not None
                    and isinstance(job.structure_snapshot.openings, list)
                    else []
                )
                if isinstance(opening, dict)
                for value in [
                    opening.get("raw_type")
                    or opening.get("opening_subtype")
                    or opening.get("opening_kind")
                    or opening.get("tp")
                ]
                if value
            }
        )
        return RenderInputProfile(
            model_protocol=(
                str(model["protocol"]) if model.get("protocol") else None
            ),
            model_name=str(model["model"]) if model.get("model") else None,
            input_recipe=(
                "whitebox+semantic+style_ref"
                if has_style_reference
                else "whitebox+semantic"
            ),
            control_bundle_schema_version=(
                str(input_contract["control_bundle_schema_version"])
                if input_contract.get("control_bundle_schema_version")
                else None
            ),
            structure_parser_version=(
                str(input_contract["structure_parser_version"])
                if input_contract.get("structure_parser_version")
                else None
            ),
            kujiale_structure_types=structure_types,
        )

    def _scene_uses_style_reference(self, scene: db_models.RenderScene) -> bool:
        snapshot = scene.scene_spec_snapshot
        if snapshot is not None:
            try:
                document = json.loads(snapshot.canonical_json)
                style_reference = (
                    (document.get("design") or {}).get("style_reference")
                    if isinstance(document, dict)
                    else None
                )
                if isinstance(style_reference, dict) and style_reference:
                    return True
            except (TypeError, ValueError):
                pass
        return any(
            any(
                item.get("role") == "style_ref"
                and item.get("delivery") == "model_input"
                for item in (
                    (asset.provenance_manifest_json or {}).get("control_maps_sent")
                    or []
                )
                if isinstance(item, dict)
            )
            for asset in scene.assets
            if isinstance(asset.provenance_manifest_json, dict)
        )

    def _to_render_asset_schema(self, asset: db_models.RenderAsset) -> RenderAsset:
        return RenderAsset(
            id=asset.id,
            scene_id=asset.render_scene_id,
            image_url=asset.image_url,
            width=asset.width,
            height=asset.height,
            provider_request_id=asset.provider_request_id,
            status=asset.status,
            variant=asset.variant,
            content_hash=asset.content_hash,
            provenance=asset.provenance_manifest_json,
        )
