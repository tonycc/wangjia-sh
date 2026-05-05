from celery import Celery
from kombu import Queue

from app.core.config import get_settings

WORKER_QUEUE_NAMES = ("default", "kujiale", "render", "ai", "quality")


def create_celery_app() -> Celery:
    settings = get_settings()
    app = Celery("ai_interior_worker", broker=settings.redis_url)
    app.conf.update(
        task_default_queue="default",
        task_queues=tuple(Queue(queue_name) for queue_name in WORKER_QUEUE_NAMES),
    )
    return app


celery_app = create_celery_app()
