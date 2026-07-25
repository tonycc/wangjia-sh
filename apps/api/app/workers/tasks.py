from datetime import UTC, datetime, timedelta
from time import perf_counter
from uuid import uuid4

from sqlalchemy import update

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
from app.domains.rendering.config_freeze import (
    filter_secret_like_params,
    resolve_model_entity_by_id,
)
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.quality import BasicQualityChecker
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from app.domains.rendering.service import (
    RenderJobService,
    claim_render_done_notification_context,
)
from app.integrations.ai_render.base import AiRenderAdapter, control_canvas_for_image_size
from app.integrations.ai_render.factory import build_ai_renderer_from_model
from app.integrations.ai_render.provider_guard import guard_ai_renderer
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.factory import LazyKujialeAdapter, build_kujiale_adapter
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


def build_quality_checker_from_snapshot(quality: dict) -> BasicQualityChecker:
    """A9:按 job 冻结的 quality 阈值重建质检(设计 §4 原则 #10)。

    字段缺失(快照残缺)时各值回退 BasicQualityChecker 代码默认——与冻结写入侧
    (config_freeze.QUALITY_MIN_DIMENSION 等)同源,不在 worker 新造口径。
    """
    return BasicQualityChecker(
        min_width=int(quality.get("min_width", 256)),
        min_height=int(quality.get("min_height", 256)),
        require_public_url=bool(quality.get("require_public_url", True)),
        blank_min_variance=float(quality.get("blank_min_variance", 16.0)),
        blank_max_single_color_ratio=float(
            quality.get("blank_max_single_color_ratio", 0.92)
        ),
    )


def get_render_job(db_session, job_id: str) -> db_models.RenderJob:
    render_job = db_session.get(db_models.RenderJob, job_id)
    if render_job is None:
        raise RuntimeError(f"Render job not found: {job_id}")
    return render_job


def get_render_job_tenant_id(db_session, job_id: str) -> str:
    return get_render_job(db_session, job_id).tenant_id


def build_renderer_for_config(
    db_session, tenant_id: str, model_config
) -> AiRenderAdapter:
    renderer = build_ai_renderer_from_model(model_config)
    return guard_ai_renderer(
        renderer,
        tenant_id=tenant_id,
        model_config_id=model_config.id,
        parameters=model_config.parameters_json or {},
    )


def build_tenant_default_renderer(db_session, tenant_id: str) -> AiRenderAdapter:
    try:
        model_config = AiModelService(db_session).get_default_entity(tenant_id=tenant_id)
    except AiModelNotFoundError as error:
        raise RuntimeError("尚未配置默认 AI 模型") from error
    return build_renderer_for_config(db_session, tenant_id, model_config)


def build_renderer_from_frozen_snapshot(
    db_session, tenant_id: str, snapshot: dict
) -> AiRenderAdapter:
    """A9 冻结优先:按快照的 model.config_id 从 DB 取实体重建 renderer。

    快照决定"用哪个模型/哪些参数"(冻结的 protocol/model/params 回填实体),
    DB 实体只提供密钥(api_key_ciphertext)与端点——运营换默认模型、改模型参数
    均不影响进行中的 job;唯独换密钥影响进行中 job,与换默认模型同属运营显式
    运维动作。实体已删除/租户不匹配 → RuntimeError,主链不静默降级。
    """
    model_snapshot = snapshot.get("model") or {}
    config_id = model_snapshot.get("config_id")
    entity = (
        resolve_model_entity_by_id(db_session, tenant_id, str(config_id))
        if config_id
        else None
    )
    if entity is None:
        # 与无冻结路径"尚未配置默认 AI 模型"同族错误:消费方按配置缺失处理
        raise RuntimeError("冻结的渲染模型配置已不存在，无法重建渲染器")
    # 冻结值只覆盖构建期视图,绝不能随意外 commit 写回实体——先脱离 session
    db_session.expunge(entity)
    entity.protocol = str(model_snapshot.get("protocol", entity.protocol))
    entity.model_id = str(model_snapshot.get("model", entity.model_id))
    # 回填的是冻结时已过滤的 params;再过滤一道兜底手写/污染快照
    entity.parameters_json = filter_secret_like_params(model_snapshot.get("params"))
    return build_renderer_for_config(db_session, tenant_id, entity)


def build_refiner_from_frozen_snapshot(
    db_session, tenant_id: str, refiner_snapshot: dict
) -> AiRenderAdapter | None:
    """冻结 refiner 快照 → refiner renderer;取不到/构建失败 → None(尽力而为)。

    与运行时 ``build_refiner`` 容错语义一致:精修是增强,配错/模型删除不中断主渲染,
    退化为单模型。密钥同样按快照 config_id 从 DB 实体取(快照绝不含密钥)。
    """
    config_id = refiner_snapshot.get("config_id")
    entity = (
        resolve_model_entity_by_id(db_session, tenant_id, str(config_id))
        if config_id
        else None
    )
    if entity is None:
        log_event("worker.render_job.frozen_refiner_not_found")
        return None
    # 同主链:冻结覆盖仅限构建期视图,先脱离 session 防写回
    db_session.expunge(entity)
    entity.protocol = str(refiner_snapshot.get("protocol", entity.protocol))
    entity.model_id = str(refiner_snapshot.get("model", entity.model_id))
    entity.parameters_json = filter_secret_like_params(refiner_snapshot.get("params"))
    try:
        return build_renderer_for_config(db_session, tenant_id, entity)
    except Exception:
        log_event("worker.render_job.frozen_refiner_build_failed")
        return None


def frozen_control_image_size(snapshot: dict, renderer: AiRenderAdapter) -> tuple[int, int]:
    """worker 的控制图尺寸与冻结 size_contract.provider_input 一致(A8 pipeline 同源)。

    快照缺 size_contract(残缺)时回退适配器尺寸推导(与无冻结路径口径一致)。
    """
    raw = (snapshot or {}).get("size_contract")
    if isinstance(raw, dict):
        provider_input = raw.get("provider_input")
        if (
            isinstance(provider_input, (list, tuple))
            and len(provider_input) == 2
            and all(isinstance(dimension, (int, float)) for dimension in provider_input)
        ):
            return int(provider_input[0]), int(provider_input[1])
    return control_canvas_for_image_size(getattr(renderer, "size", None))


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
            render_job = get_render_job(db_session, job_id)
            tenant_id = render_job.tenant_id
            # A9 冻结优先(设计 §4 原则 #10):job 带冻结配置则 renderer/链路风格/
            # render_mode/quality/control_image_size 全部取冻结值;无冻结(旧数据)
            # 回退运行时取数,行为与现状一致。
            frozen_snapshot = render_job.renderer_config_snapshot_json
            if frozen_snapshot:
                renderer = build_renderer_from_frozen_snapshot(
                    db_session, tenant_id, frozen_snapshot
                )
                model_snapshot = frozen_snapshot.get("model") or {}
                control_map_style = frozen_snapshot.get("control_map_style", "lineart")
                furniture_control_style = frozen_snapshot.get(
                    "furniture_control_style", "none"
                )
                render_mode = str(frozen_snapshot.get("render_mode", "reference"))
                quality_checker = build_quality_checker_from_snapshot(
                    frozen_snapshot.get("quality") or {}
                )
                frozen_refiner_snapshot = frozen_snapshot.get("refiner")
                if isinstance(frozen_refiner_snapshot, dict):
                    refiner = build_refiner_from_frozen_snapshot(
                        db_session, tenant_id, frozen_refiner_snapshot
                    )
                    refiner_snapshot = (
                        frozen_refiner_snapshot if refiner is not None else {}
                    )
                else:
                    refiner = None
                    refiner_snapshot = {}
                control_image_size = frozen_control_image_size(
                    frozen_snapshot, renderer
                )
            else:
                effective = get_effective_config(db_session, tenant_id)
                renderer = build_tenant_default_renderer(db_session, tenant_id)
                model_snapshot = build_model_snapshot(db_session, tenant_id) or {}
                # OPT4-5 双模型串联:配了精修模型则两跳,否则单模型(现状)
                refiner, refiner_snapshot = build_refiner(
                    db_session, tenant_id, effective.render_refiner_model_name
                )
                control_map_style = effective.render_control_map_style
                furniture_control_style = effective.render_furniture_control_style
                # 渲染模式随默认模型的 parameters_json 配置(OPT1-11),取不到回退 reference
                render_mode = str(
                    model_snapshot.get("params", {}).get("render_mode", "reference")
                )
                quality_checker = build_quality_checker(settings)
                # 适配器的 size 同源于模型配置 image_size;取不到(如测试 Fake)回退方图
                control_image_size = control_canvas_for_image_size(
                    getattr(renderer, "size", None)
                )
            RenderPipeline(
                db_session=db_session,
                renderer=renderer,
                storage=build_storage(settings),
                quality_checker=quality_checker,
                control_image_size=control_image_size,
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
                control_map_style=control_map_style,
                furniture_control_style=furniture_control_style,
                render_mode=render_mode,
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


outbox_dispatcher.register(
    "render.job.enqueue",
    lambda payload: process_render_job.delay(payload["job_id"]),
)
class CeleryRenderJobQueue:
    def enqueue_render_job(self, job_id: str) -> None:
        process_render_job.delay(job_id)
