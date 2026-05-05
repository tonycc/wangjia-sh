from app.db.session import SessionLocal
from app.domains.rendering.pipeline import RenderPipeline
from app.integrations.ai_render.mock import MockAiRenderAdapter
from app.workers.celery_app import celery_app


@celery_app.task(queue="render")
def process_render_job(job_id: str) -> None:
    db_session = SessionLocal()
    try:
        RenderPipeline(
            db_session=db_session,
            renderer=MockAiRenderAdapter(),
        ).run(job_id)
    finally:
        db_session.close()


class CeleryRenderJobQueue:
    def enqueue_render_job(self, job_id: str) -> None:
        process_render_job.delay(job_id)
