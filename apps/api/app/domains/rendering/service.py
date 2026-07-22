from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import uuid4

from sqlalchemy import desc, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.logging import log_event
from app.db import models as db_models
from app.domains.ai_models.errors import AiModelNotFoundError
from app.domains.ai_models.service import AiModelService
from app.domains.floorplans.schemas import FloorPlanSnapshot, StructureSnapshot
from app.domains.floorplans.service import FloorPlanService
from app.domains.outbox.service import OutboxService
from app.domains.quotas.service import QuotaExceededError, QuotaService
from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.rendering.routing import RenderPipelineRoute
from app.domains.rendering.schemas import (
    CreateRenderJobRequest,
    RenderAsset,
    RenderJob,
    RenderJobListItem,
    RenderJobStatus,
    RenderScene,
    RenderSceneStatus,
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
from app.domains.scenes.freezing import freeze_job_scenes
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
        render_pipeline: RenderPipelineRoute = RenderPipelineRoute.AI,
    ) -> None:
        self.db_session = db_session
        self.floorplan_service = floorplan_service
        self.quota_service = quota_service
        self.queue = queue
        self.scene_max_retries = scene_max_retries
        # 运行时配置仅在 service 构造时读取；创建后的 job 使用自身 render_strategy。
        self.render_pipeline = render_pipeline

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
                render_strategy=self.render_pipeline.value,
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
            freeze_job_scenes(
                self.db_session,
                job=job,
                structure_snapshot=structure_snapshot,
                style_template=style_template,
                scenes=scenes,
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

    def get_admin_render_job(self, job_id: str) -> RenderJob:
        job = self._find_render_job_with_details(job_id=job_id)
        if job is None:
            raise RenderJobNotFoundError(job_id)
        return self._to_render_job_schema(job, include_all_assets=True)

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
            self.db_session.execute(
                update(db_models.RenderAttempt)
                .where(
                    db_models.RenderAttempt.render_scene_id == scene.id,
                    db_models.RenderAttempt.status == "RUNNING",
                )
                .values(status="INTERRUPTED", finished_at=now)
            )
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
    ) -> db_models.RenderJob | None:
        query = select(db_models.RenderJob).where(db_models.RenderJob.id == job_id)
        if user_id is not None:
            query = query.where(db_models.RenderJob.user_id == user_id)

        return self.db_session.scalar(
            query.options(
                selectinload(db_models.RenderJob.floor_plan_snapshot),
                selectinload(db_models.RenderJob.structure_snapshot),
                selectinload(db_models.RenderJob.style_template),
                selectinload(db_models.RenderJob.scenes).selectinload(
                    db_models.RenderScene.assets
                ),
            )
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
    ) -> tuple[db_models.FloorPlanSnapshot, db_models.StructureSnapshot]:
        if structure_snapshot_id is not None:
            normalized_id = structure_snapshot_id.strip()
            if not normalized_id:
                raise StructureSnapshotNotFoundError(structure_snapshot_id)
            return self._resolve_explicit_structure_snapshot(plan_id, normalized_id)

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
    ) -> tuple[db_models.FloorPlanSnapshot, db_models.StructureSnapshot]:
        structure_snapshot = self.db_session.scalar(
            select(db_models.StructureSnapshot)
            .where(db_models.StructureSnapshot.id == structure_snapshot_id)
            .options(selectinload(db_models.StructureSnapshot.floor_plan_snapshot))
        )
        if structure_snapshot is None:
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
                db_models.StructureSnapshot.floor_plan_snapshot_id == floorplan_snapshot.id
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
        return RenderJob(
            id=job.id,
            user_id=job.user_id,
            status=RenderJobStatus(job.status),
            render_pipeline=RenderPipelineRoute(job.render_strategy or "ai"),
            floor_plan_snapshot=self._to_floorplan_snapshot_schema(
                job.floor_plan_snapshot
            ),
            structure_snapshot=self._to_structure_snapshot_schema(job.structure_snapshot),
            style_template=self._to_style_template_schema(job.style_template),
            scenes=[
                self._to_render_scene_schema(scene, include_all_assets=include_all_assets)
                for scene in scenes
            ],
            completed_scene_count=completed_scene_count,
            failed_scene_count=failed_scene_count,
            failure_summary=job.failure_summary,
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
            render_pipeline=RenderPipelineRoute(job.render_strategy or "ai"),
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

        建 job 时不卡几何合法性:机位只影响构图,陈旧/出界值由 pipeline 回退
        启发式机位,不阻断已扣配额的渲染。
        """
        return {
            override.room_id.strip(): {
                "v": 1,
                "eye": [override.eye_x_mm, override.eye_y_mm],
                "target": [override.target_x_mm, override.target_y_mm],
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
    ) -> RenderScene:
        # 消费端默认只回 selected 候选;评测/管理端 include_all_assets 回全部候选(OPT1-13 S10)
        assets = sorted(scene.assets, key=lambda asset: asset.id)
        if not include_all_assets:
            assets = [asset for asset in assets if asset.status == "selected"]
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
