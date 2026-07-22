from datetime import UTC, datetime, timedelta
from time import perf_counter
from uuid import uuid4

from sqlalchemy import or_, select, update

from app.core import redis_lock
from app.core.config import get_settings
from app.core.logging import log_event, trace_context
from app.core.metrics import record_worker_job
from app.core.runtime_config import get_effective_config
from app.core.storage import build_storage
from app.db import models as db_models
from app.db.session import SessionLocal
from app.domains.ai_models.errors import AiModelNotFoundError
from app.domains.ai_models.service import AiModelService
from app.domains.floorplans.service import FloorPlanService
from app.domains.outbox import dispatcher as outbox_dispatcher
from app.domains.quotas.service import QuotaService
from app.domains.rendering.pbr_pipeline import PbrRenderPipeline, PbrRenderPipelineError
from app.domains.rendering.pbr_primary import PbrPrimaryRenderPipeline
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.quality import BasicQualityChecker
from app.domains.rendering.routing import RenderPipelineRoute
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from app.domains.rendering.service import (
    RenderJobService,
    claim_render_done_notification_context,
)
from app.domains.shadow.reconciliation import ShadowEvidenceReconciler
from app.domains.shadow.schemas import ShadowCaseStatus, ShadowRunStatus
from app.domains.shadow.service import ShadowEvaluationService
from app.integrations.ai_render.base import AiRenderAdapter, control_canvas_for_image_size
from app.integrations.ai_render.factory import build_ai_renderer_from_model
from app.integrations.ai_render.provider_guard import guard_ai_renderer
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.factory import LazyKujialeAdapter, build_kujiale_adapter
from app.integrations.scene_renderer.factory import build_scene_renderer
from app.integrations.wechat.subscribe_message import (
    RenderDoneSubscribeMessage,
    WechatSubscribeMessageClient,
    WechatSubscribeMessageError,
)
from app.workers.celery_app import celery_app
from app.workers.quantity_export_tasks import export_quantity  # noqa: F401


def build_subscribe_message_client(settings) -> WechatSubscribeMessageClient | None:
    if (
        not settings.wechat_subscribe_message_enabled
        or not settings.wechat_subscribe_template_render_done
    ):
        return None

    return WechatSubscribeMessageClient(
        app_id=settings.wechat_app_id,
        app_secret=settings.wechat_app_secret,
    )
def build_quality_checker(settings) -> BasicQualityChecker:
    return BasicQualityChecker(
        blank_min_variance=settings.render_blank_image_min_variance,
        blank_max_single_color_ratio=settings.render_blank_image_max_single_color_ratio,
    )


def get_render_job_tenant_id(db_session, job_id: str) -> str:
    render_job = db_session.get(db_models.RenderJob, job_id)
    if render_job is None:
        raise RuntimeError(f"Render job not found: {job_id}")
    return render_job.tenant_id


def build_tenant_default_renderer(db_session, tenant_id: str) -> AiRenderAdapter:
    try:
        model_config = AiModelService(db_session).get_default_entity(tenant_id=tenant_id)
    except AiModelNotFoundError as error:
        raise RuntimeError("尚未配置默认 AI 模型") from error
    renderer = build_ai_renderer_from_model(model_config)
    return guard_ai_renderer(
        renderer,
        tenant_id=tenant_id,
        model_config_id=model_config.id,
        parameters=model_config.parameters_json or {},
    )


def build_refiner(db_session, tenant_id: str, refiner_name: str):
    """OPT4-5 精修模型:按 name 取管理端配置的模型,构造 refiner renderer + 非密钥快照。

    取不到/构造失败 → (None, None):精修是增强,配错不应中断主渲染(退化为单模型)。
    """
    if not refiner_name.strip():
        return None, None
    try:
        entity = AiModelService(db_session).get_entity_by_name(
            tenant_id=tenant_id, name=refiner_name.strip()
        )
    except AiModelNotFoundError:
        log_event("worker.render_job.refiner_not_found", refiner_name=refiner_name)
        return None, None
    try:
        renderer = guard_ai_renderer(
            build_ai_renderer_from_model(entity),
            tenant_id=tenant_id,
            model_config_id=entity.id,
            parameters=entity.parameters_json or {},
        )
    except Exception:
        log_event("worker.render_job.refiner_build_failed", refiner_name=refiner_name)
        return None, None
    params = entity.parameters_json or {}
    snapshot = {
        "protocol": entity.protocol,
        "model": entity.model_id,
        "params": params,
        "unit_price": params.get("unit_price"),
    }
    return renderer, snapshot


def build_model_snapshot(db_session, tenant_id: str) -> dict | None:
    """默认模型的非密钥快照(OPT1-13),写入 RenderAttempt 留痕。取不到则 None。

    只复制 protocol/model/params/unit_price——绝不含 api_key_ciphertext(禁存密钥)。
    快照是尽力而为的观测元数据:取用失败(模型缺失/瞬时错误)一律降级为 None,
    绝不因元数据获取失败中断渲染。
    """
    try:
        cfg = AiModelService(db_session).get_default_entity(tenant_id=tenant_id)
        params = cfg.parameters_json or {}
        return {
            "protocol": cfg.protocol,
            "model": cfg.model_id,
            "params": params,
            "unit_price": params.get("unit_price"),
        }
    except Exception:
        log_event("worker.render_job.model_snapshot_unavailable", render_job_tenant=tenant_id)
        return None


def renew_render_scene_execution(
    *,
    job_id: str,
    scene_id: str,
    claim_token: str,
    lock_token: str,
    lease_seconds: int,
    active_session=None,
) -> bool:
    """以独立事务续租场景、job 活跃时间和 Redis 锁。

    DB claim token 是正确性边界；仅当场景和 job 仍属于当前执行者时才续 Redis。
    active_session 仅供测试中 SessionLocal 被替换为同一 session 时避免误关闭。
    """
    heartbeat_session = SessionLocal()
    owns_session = heartbeat_session is not active_session
    now = datetime.now(UTC)
    try:
        scene_result = heartbeat_session.execute(
            update(db_models.RenderScene)
            .where(
                db_models.RenderScene.id == scene_id,
                db_models.RenderScene.status == RenderSceneStatus.RENDERING.value,
                db_models.RenderScene.claim_token == claim_token,
            )
            .values(
                heartbeat_at=now,
                lease_expires_at=now + timedelta(seconds=lease_seconds),
            )
        )
        job_result = heartbeat_session.execute(
            update(db_models.RenderJob)
            .where(
                db_models.RenderJob.id == job_id,
                db_models.RenderJob.status == RenderJobStatus.RENDERING.value,
            )
            .values(updated_at=now)
        )
        if scene_result.rowcount != 1 or job_result.rowcount != 1:
            heartbeat_session.rollback()
            return False
        heartbeat_session.commit()
    except Exception as error:  # noqa: BLE001 — pipeline 由 fencing 兜底
        heartbeat_session.rollback()
        log_event(
            "worker.render_job.heartbeat_failed",
            render_job_id=job_id,
            render_scene_id=scene_id,
            error_code=error.__class__.__name__,
        )
        return False
    finally:
        if owns_session:
            heartbeat_session.close()

    if not redis_lock.renew(job_id, lock_token, lease_seconds):
        # Redis 锁只是减少双 worker 空转的优化；DB 租约已成功续约时仍返回 True，
        # 避免把缓存故障误报成 claim token 丢失。
        log_event(
            "worker.render_job.redis_lock_renew_failed",
            render_job_id=job_id,
            render_scene_id=scene_id,
        )
    return True


@celery_app.task(queue="render")
def process_render_job(job_id: str) -> None:
    # acks_late 保持关闭(默认):worker 崩溃后的恢复靠 scene lease + watchdog + claim token
    # fencing(OPT1-5),而非消息重投——重投会与 lease 恢复叠加,反而制造双跑窗口。
    _run_render_job_pipeline(job_id=job_id, settings=get_settings())


@celery_app.task(queue="pbr-render")
def render_pbr_scene(scene_id: str, claim_token: str | None = None) -> str | None:
    db_session = SessionLocal()
    acquired_token: str | None = None
    try:
        scene = db_session.get(db_models.RenderScene, scene_id)
        if scene is None:
            raise RuntimeError(f"Render scene not found: {scene_id}")
        cfg = get_effective_config(db_session, scene.render_job.tenant_id)
        if not cfg.pbr_base_pipeline_enabled:
            log_event("pbr.worker.disabled", render_scene_id=scene_id)
            return None
        if claim_token is None:
            claim_token = _claim_pbr_scene(
                db_session=db_session,
                scene_id=scene_id,
                lease_seconds=cfg.render_scene_lease_seconds,
            )
            acquired_token = claim_token
        asset = PbrRenderPipeline(
            db_session=db_session,
            storage=build_storage(cfg),
            renderer=build_scene_renderer(cfg),
            settings=cfg,
        ).run_scene(scene_id=scene_id, claim_token=claim_token)
        return asset.id if asset is not None else None
    finally:
        if acquired_token is not None:
            _release_pbr_scene_claim(
                db_session=db_session, scene_id=scene_id, claim_token=acquired_token
            )
        db_session.close()


@celery_app.task(queue="shadow-pbr")
def process_shadow_pbr_case(case_id: str) -> str | None:
    """认领影子 PBR case；绝不改写正式 ``RenderScene`` 的 claim/lease。

    步骤 3 只负责独立队列、幂等认领和背压。步骤 4 将在此入口后接入 PBR 执行、
    attempt/asset 证据归集与终态转换；在此之前任务只把 PBR_QUEUED 原子推进到
    PBR_RUNNING，不能调用 ``render_pbr_scene``（该函数操作正式场景租约）。
    """
    db_session = SessionLocal()
    try:
        case = db_session.get(db_models.ShadowEvaluationCase, case_id)
        if case is None:
            log_event("shadow.pbr.case_missing", shadow_case_id=case_id)
            return None
        run = db_session.get(db_models.ShadowEvaluationRun, case.run_id)
        if run is None or run.status != ShadowRunStatus.EVALUATING.value:
            log_event("shadow.pbr.run_not_evaluating", shadow_case_id=case_id)
            return None
        cfg = get_effective_config(db_session, run.tenant_id)
        if not cfg.shadow_dual_pipeline_enabled or not cfg.pbr_base_pipeline_enabled:
            # 已经 PBR_RUNNING 的任务可能仍在独立 worker/Blender 中执行；不通过
            # 状态机强杀它，避免把仍会写 attempt 的执行者变成孤儿。尚未开始的
            # PBR_QUEUED 则可安全取消，且绝不影响正式 scene。
            if case.status == ShadowCaseStatus.PBR_QUEUED.value:
                ShadowEvaluationService(db_session).transition_case(
                    case,
                    ShadowCaseStatus.CANCELLED,
                    terminal_reason="cancelled_by_flag_off",
                )
            log_event("shadow.pbr.disabled", shadow_case_id=case_id)
            return None
        if case.status == ShadowCaseStatus.PBR_RUNNING.value:
            return case.id
        if case.status != ShadowCaseStatus.PBR_QUEUED.value:
            log_event(
                "shadow.pbr.case_not_queued",
                shadow_case_id=case_id,
                shadow_case_status=case.status,
            )
            return None
        running = ShadowEvaluationService(db_session).transition_case(
            case, ShadowCaseStatus.PBR_RUNNING
        )
        log_event("shadow.pbr.claimed", shadow_case_id=running.id)
        storage = build_storage(cfg)
        try:
            asset = PbrRenderPipeline(
                db_session=db_session,
                storage=storage,
                renderer=build_scene_renderer(cfg),
                settings=cfg,
            ).run_scene(
                scene_id=running.render_scene_id,
                enforce_scene_fencing=False,
            )
        except PbrRenderPipelineError as error:
            result = ShadowEvidenceReconciler(db_session, storage).reconcile_case(
                running.id, pbr_failure_code=error.code
            )
            log_event(
                "shadow.pbr.failed",
                shadow_case_id=running.id,
                error_code=error.code,
                shadow_case_status=result.status,
            )
            return None
        if asset is None:
            return None
        ShadowEvidenceReconciler(db_session, storage).reconcile_case(
            running.id, pbr_asset_id=asset.id
        )
        return asset.id
    finally:
        db_session.close()


def _claim_pbr_scene(
    *, db_session, scene_id: str, lease_seconds: int
) -> str:
    token = str(uuid4())
    now = datetime.now(UTC)
    result = db_session.execute(
        update(db_models.RenderScene)
        .where(
            db_models.RenderScene.id == scene_id,
            or_(
                db_models.RenderScene.claim_token.is_(None),
                db_models.RenderScene.lease_expires_at.is_(None),
                db_models.RenderScene.lease_expires_at <= now,
            ),
        )
        .values(
            claim_token=token,
            claimed_at=now,
            heartbeat_at=now,
            lease_expires_at=now + timedelta(seconds=lease_seconds),
        )
    )
    db_session.commit()
    if result.rowcount != 1:
        raise RuntimeError(f"Render scene lease not acquired: {scene_id}")
    return token


def _release_pbr_scene_claim(*, db_session, scene_id: str, claim_token: str) -> None:
    db_session.execute(
        update(db_models.RenderScene)
        .where(
            db_models.RenderScene.id == scene_id,
            db_models.RenderScene.claim_token == claim_token,
        )
        .values(claim_token=None, heartbeat_at=None, lease_expires_at=None)
    )
    db_session.commit()


def _run_render_job_pipeline(job_id: str, settings) -> None:
    lock_token = str(uuid4())
    lock_ttl = settings.render_scene_lease_seconds
    # per-job 锁是尽力而为的优化(避免双 worker 空转);正确性由 pipeline 场景原子抢占保证。
    if not redis_lock.acquire(job_id, lock_token, lock_ttl):
        log_event("worker.render_job.locked_skip", render_job_id=job_id)
        return

    db_session = SessionLocal()
    started_at = perf_counter()
    renderer: AiRenderAdapter | None = None
    refiner: AiRenderAdapter | None = None
    with trace_context(f"worker-{job_id}"):
        try:
            log_event("worker.render_job.start", render_job_id=job_id)
            tenant_id = get_render_job_tenant_id(db_session, job_id)
            effective = get_effective_config(db_session, tenant_id)
            job = db_session.get(db_models.RenderJob, job_id)
            if job is None:
                raise RuntimeError(f"Render job not found: {job_id}")
            route = RenderPipelineRoute(job.render_strategy or "ai")
            needs_ai_fallback = False
            if route is RenderPipelineRoute.PBR:
                pbr_pipeline = PbrRenderPipeline(
                    db_session=db_session,
                    storage=build_storage(effective),
                    renderer=build_scene_renderer(effective),
                    settings=effective,
                )
                needs_ai_fallback = PbrPrimaryRenderPipeline(
                    db_session=db_session,
                    run_pbr_scene=lambda scene_id, claim_token: pbr_pipeline.run_scene(
                        scene_id=scene_id, claim_token=claim_token
                    ),
                    scene_lease_seconds=effective.render_scene_lease_seconds,
                ).run(job_id)
            if route is RenderPipelineRoute.AI or needs_ai_fallback:
                renderer = build_tenant_default_renderer(db_session, tenant_id)
                model_snapshot = build_model_snapshot(db_session, tenant_id)
                # OPT4-5 双模型串联:配了精修模型则两跳,否则单模型(现状)
                refiner, refiner_snapshot = build_refiner(
                    db_session, tenant_id, effective.render_refiner_model_name
                )
                RenderPipeline(
                    db_session=db_session,
                    renderer=renderer,
                    storage=build_storage(settings),
                    quality_checker=build_quality_checker(settings),
                    # 适配器的 size 同源于模型配置 image_size;取不到(如测试 Fake)回退方图
                    control_image_size=control_canvas_for_image_size(
                        getattr(renderer, "size", None)
                    ),
                    scene_lease_seconds=settings.render_scene_lease_seconds,
                    # 每完成一个场景续租 per-job 锁,使多场景 job 全程持锁
                    on_scene_progress=lambda: redis_lock.renew(job_id, lock_token, lock_ttl),
                    on_scene_heartbeat=lambda scene_id, claim_token: (
                        renew_render_scene_execution(
                            job_id=job_id,
                            scene_id=scene_id,
                            claim_token=claim_token,
                            lock_token=lock_token,
                            lease_seconds=lock_ttl,
                            active_session=db_session,
                        )
                    ),
                    model_snapshot=model_snapshot,
                    control_map_style=effective.render_control_map_style,
                    furniture_control_style=effective.render_furniture_control_style,
                    # 渲染模式随默认模型的 parameters_json 配置(OPT1-11),取不到回退 reference
                    render_mode=str((model_snapshot or {}).get("params", {}).get(
                        "render_mode", "reference"
                    )),
                    refiner=refiner,
                    refiner_snapshot=refiner_snapshot,
                ).run(job_id)
            cfg = get_effective_config(db_session, tenant_id)
            subscribe_client = build_subscribe_message_client(cfg)
            notification_context = (
                claim_render_done_notification_context(db_session, job_id)
                if subscribe_client is not None
                else None
            )
            if notification_context is not None:
                try:
                    subscribe_client.send_render_done(
                        RenderDoneSubscribeMessage(
                            completed_scene_count=(
                                notification_context.completed_scene_count
                            ),
                            openid=notification_context.openid,
                            page="/pages/plan-search/index",
                            status=notification_context.status,
                            template_id=cfg.wechat_subscribe_template_render_done,
                        )
                    )
                except WechatSubscribeMessageError as error:
                    log_event(
                        "worker.render_job.subscribe_message_failed",
                        render_job_id=job_id,
                        error_code=error.__class__.__name__,
                    )
            record_worker_job("succeeded")
            log_event(
                "worker.render_job.finish",
                render_job_id=job_id,
                duration_ms=int((perf_counter() - started_at) * 1000),
            )
        except Exception as error:
            record_worker_job("failed")
            log_event(
                "worker.render_job.failed",
                render_job_id=job_id,
                duration_ms=int((perf_counter() - started_at) * 1000),
                error_code=error.__class__.__name__,
            )
            raise
        finally:
            try:
                for active_renderer in (renderer, refiner):
                    close_renderer = getattr(active_renderer, "close", None)
                    if callable(close_renderer):
                        close_renderer()
            finally:
                redis_lock.release(job_id, lock_token)
                db_session.close()


@celery_app.task(queue="default")
def expire_stale_render_jobs() -> int:
    db_session = SessionLocal()
    cfg = get_effective_config(db_session)
    try:
        service = RenderJobService(
            db_session=db_session,
            floorplan_service=FloorPlanService(
                db_session=db_session,
                # expire/reclaim 不建快照、不触 adapter;懒构建使 kujiale 错配不炸 beat。
                adapter=LazyKujialeAdapter(lambda: build_kujiale_adapter(cfg)),
                cache=KujialeCache(db_session),
            ),
            quota_service=QuotaService(
                db_session=db_session,
                daily_limit=cfg.daily_free_quota,
            ),
            queue=CeleryRenderJobQueue(),
        )
        # 先回收崩溃卡住的场景(重置 PENDING + 重入队),再过期真正无进展的 job(OPT1-5)
        reclaimed_count = service.reclaim_expired_scene_leases(
            now=datetime.now(UTC),
            grace_seconds=cfg.render_scene_lease_grace_seconds,
        )
        expired_count = service.expire_stale_jobs(
            now=datetime.now(UTC),
            expire_after_minutes=cfg.render_job_expire_after_minutes,
        )
        log_event(
            "worker.render_job.expire_stale",
            expired_count=expired_count,
            reclaimed_count=reclaimed_count,
        )
        return expired_count
    finally:
        db_session.close()


@celery_app.task(queue="default")
def dispatch_outbox_events() -> int:
    db_session = SessionLocal()
    cfg = get_effective_config(db_session)
    try:
        from app.domains.outbox.dispatcher import dispatch_pending

        now = datetime.now(UTC)
        return dispatch_pending(
            db_session,
            now,
            max_attempts=cfg.outbox_max_attempts,
        )
    finally:
        db_session.close()


@celery_app.task(queue="default")
def reconcile_shadow_evaluation_cases() -> int:
    """补偿 AI/PBR 任一臂晚到后的证据归集，不对正式链执行任何写入。"""
    db_session = SessionLocal()
    reconciled = 0
    try:
        cases = list(
            db_session.scalars(
                select(db_models.ShadowEvaluationCase).where(
                    db_models.ShadowEvaluationCase.status == ShadowCaseStatus.PBR_RUNNING.value
                )
            )
        )
        for case in cases:
            try:
                cfg = get_effective_config(db_session, case.tenant_id)
                reconciler = ShadowEvidenceReconciler(
                    db_session, build_storage(cfg)
                )
                result = reconciler.reconcile_case(case.id)
                refreshed = db_session.get(db_models.ShadowEvaluationCase, case.id)
                updated_at = refreshed.updated_at if refreshed is not None else None
                if updated_at is not None and updated_at.tzinfo is None:
                    updated_at = updated_at.replace(tzinfo=UTC)
                if (
                    result.status == ShadowCaseStatus.PBR_RUNNING.value
                    and refreshed is not None
                    and refreshed.pbr_success is None
                    and updated_at is not None
                    and updated_at <= datetime.now(UTC)
                    - timedelta(seconds=cfg.shadow_pbr_worker_recovery_seconds)
                ):
                    ShadowEvaluationService(db_session).transition_case(
                        refreshed,
                        ShadowCaseStatus.FAILED_SHADOW,
                        terminal_reason="worker_lost",
                    )
                    log_event("shadow.pbr.worker_lost", shadow_case_id=case.id)
                reconciled += 1
            except Exception as error:  # noqa: BLE001 — 下一轮补偿重试
                log_event(
                    "shadow.reconciliation.failed",
                    shadow_case_id=case.id,
                    error_code=error.__class__.__name__,
                )
        return reconciled
    finally:
        db_session.close()


outbox_dispatcher.register(
    "render.job.enqueue",
    lambda payload: process_render_job.delay(payload["job_id"]),
)
outbox_dispatcher.register(
    "shadow.pbr.enqueue",
    lambda payload: process_shadow_pbr_case.delay(payload["case_id"]),
)


class CeleryRenderJobQueue:
    def enqueue_render_job(self, job_id: str) -> None:
        process_render_job.delay(job_id)
