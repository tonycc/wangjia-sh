from app.core.config import get_settings
from app.core.storage import build_storage
from app.db.session import SessionLocal
from app.domains.rendering.pipeline import RenderPipeline
from app.integrations.ai_render.mock import MockAiRenderAdapter
from app.workers.celery_app import celery_app


@celery_app.task(queue="render")
def process_render_job(job_id: str) -> None:
    db_session = SessionLocal()
    settings = get_settings()
    try:
        RenderPipeline(
            db_session=db_session,
            renderer=MockAiRenderAdapter(),
            storage=build_storage(settings),
        ).run(job_id)
    finally:
        db_session.close()


class CeleryRenderJobQueue:
    def enqueue_render_job(self, job_id: str) -> None:
        process_render_job.delay(job_id)
