from time import perf_counter

from app.core.config import get_settings
from app.core.logging import log_event, trace_context
from app.core.metrics import record_worker_job
from app.core.storage import build_storage
from app.db.session import SessionLocal
from app.domains.rendering.pipeline import RenderPipeline
from app.integrations.ai_render.mock import MockAiRenderAdapter
from app.workers.celery_app import celery_app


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
