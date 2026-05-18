from time import perf_counter

from app.core.config import get_settings
from app.core.logging import log_event, trace_context
from app.core.metrics import record_worker_job
from app.core.storage import build_storage
from app.db.session import SessionLocal
from app.domains.rendering.pipeline import RenderPipeline
from app.domains.rendering.service import get_render_done_notification_context
from app.integrations.ai_render.mock import MockAiRenderAdapter
from app.integrations.wechat.subscribe_message import (
    RenderDoneSubscribeMessage,
    WechatSubscribeMessageClient,
    WechatSubscribeMessageError,
)
from app.workers.celery_app import celery_app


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


@celery_app.task(queue="render")
def process_render_job(job_id: str) -> None:
    db_session = SessionLocal()
    settings = get_settings()
    started_at = perf_counter()
    with trace_context(f"worker-{job_id}"):
        try:
            log_event("worker.render_job.start", render_job_id=job_id)
            RenderPipeline(
                db_session=db_session,
                renderer=MockAiRenderAdapter(),
                storage=build_storage(settings),
            ).run(job_id)
            subscribe_client = build_subscribe_message_client(settings)
            notification_context = get_render_done_notification_context(db_session, job_id)
            if subscribe_client is not None and notification_context is not None:
                try:
                    subscribe_client.send_render_done(
                        RenderDoneSubscribeMessage(
                            completed_scene_count=(
                                notification_context.completed_scene_count
                            ),
                            openid=notification_context.openid,
                            page="/pages/plan-search/index",
                            status=notification_context.status,
                            template_id=settings.wechat_subscribe_template_render_done,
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


class CeleryRenderJobQueue:
    def enqueue_render_job(self, job_id: str) -> None:
        process_render_job.delay(job_id)
