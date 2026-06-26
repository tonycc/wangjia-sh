from datetime import UTC, datetime
from time import perf_counter

from app.core.config import get_settings
from app.core.logging import log_event, trace_context
from app.core.metrics import record_worker_job
from app.core.runtime_config import get_effective_config
from app.core.storage import build_storage
from app.db.session import SessionLocal
from app.domains.floorplans.service import FloorPlanService
from app.domains.quotas.service import QuotaService
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.quality import BasicQualityChecker
from app.domains.rendering.service import (
    RenderJobService,
    get_render_done_notification_context,
)
from app.integrations.ai_render.base import AiRenderAdapter
from app.integrations.ai_render.openai_images import OpenAIImagesRenderAdapter
from app.integrations.ai_render.token_plan_images import TokenPlanImagesRenderAdapter
from app.integrations.ai_render.wanxiang_images import WanxiangImageRenderAdapter
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.mock import MockKujialeAdapter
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


def build_ai_renderer(settings) -> AiRenderAdapter:
    if settings.ai_render_provider == "wanxiang":
        if not settings.wanxiang_api_key:
            raise RuntimeError("AI_INTERIOR_WANXIANG_API_KEY is required for wanxiang renderer")
        return WanxiangImageRenderAdapter(
            api_key=settings.wanxiang_api_key,
            endpoint=settings.wanxiang_endpoint,
            model=settings.wanxiang_model,
            size=settings.wanxiang_image_size,
            timeout_seconds=settings.wanxiang_request_timeout_seconds,
        )
    if not settings.openai_api_key:
        raise RuntimeError("AI_INTERIOR_OPENAI_API_KEY is required for openai renderer")
    if is_token_plan_base_url(settings.openai_base_url):
        return TokenPlanImagesRenderAdapter(
            api_key=settings.openai_api_key,
            endpoint_url=TokenPlanImagesRenderAdapter.endpoint_from_compatible_base_url(
                settings.openai_base_url
            ),
            model=settings.openai_image_model,
            size=settings.openai_image_size,
            timeout_seconds=settings.openai_request_timeout_seconds,
        )
    return OpenAIImagesRenderAdapter(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        model=settings.openai_image_model,
        size=settings.openai_image_size,
        quality=settings.openai_image_quality,
        output_format=settings.openai_image_output_format,
        timeout_seconds=settings.openai_request_timeout_seconds,
    )


def is_token_plan_base_url(base_url: str) -> bool:
    return "token-plan." in base_url and "maas.aliyuncs.com" in base_url


def build_quality_checker(settings) -> BasicQualityChecker:
    return BasicQualityChecker()


@celery_app.task(queue="render")
def process_render_job(job_id: str) -> None:
    _run_render_job_pipeline(job_id=job_id, settings=get_settings())


def _run_render_job_pipeline(job_id: str, settings) -> None:
    db_session = SessionLocal()
    cfg = get_effective_config(db_session)
    started_at = perf_counter()
    with trace_context(f"worker-{job_id}"):
        try:
            log_event("worker.render_job.start", render_job_id=job_id)
            RenderPipeline(
                db_session=db_session,
                renderer=build_ai_renderer(cfg),
                storage=build_storage(settings),
                quality_checker=build_quality_checker(settings),
            ).run(job_id)
            subscribe_client = build_subscribe_message_client(cfg)
            notification_context = (
                get_render_done_notification_context(db_session, job_id)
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
            db_session.close()


@celery_app.task(queue="default")
def expire_stale_render_jobs() -> int:
    db_session = SessionLocal()
    cfg = get_effective_config(db_session)
    try:
        expired_count = RenderJobService(
            db_session=db_session,
            floorplan_service=FloorPlanService(
                db_session=db_session,
                adapter=MockKujialeAdapter(),
                cache=KujialeCache(db_session),
            ),
            quota_service=QuotaService(
                db_session=db_session,
                daily_limit=cfg.daily_free_quota,
            ),
            queue=CeleryRenderJobQueue(),
        ).expire_stale_jobs(
            now=datetime.now(UTC),
            expire_after_minutes=cfg.render_job_expire_after_minutes,
        )
        log_event("worker.render_job.expire_stale", expired_count=expired_count)
        return expired_count
    finally:
        db_session.close()


class CeleryRenderJobQueue:
    def enqueue_render_job(self, job_id: str) -> None:
        process_render_job.delay(job_id)
