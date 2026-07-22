from celery import Celery
from kombu import Queue

from app.core.config import get_settings

WORKER_QUEUE_NAMES = (
    "default",
    "kujiale",
    "render",
    "pbr-render",
    "shadow-pbr",
    "ai",
    "quality",
)


def create_celery_app() -> Celery:
    settings = get_settings()
    app = Celery(
        "ai_interior_worker",
        broker=settings.redis_url,
        include=("app.workers.tasks",),
    )
    app.conf.update(
        task_default_queue="default",
        task_queues=tuple(Queue(queue_name) for queue_name in WORKER_QUEUE_NAMES),
        beat_schedule={
            "expire-stale-render-jobs": {
                "task": "app.workers.tasks.expire_stale_render_jobs",
                "schedule": settings.render_job_expiry_check_interval_seconds,
                "options": {"queue": "default"},
            },
            "dispatch-outbox-events": {
                "task": "app.workers.tasks.dispatch_outbox_events",
                "schedule": settings.outbox_dispatch_interval_seconds,
                "options": {"queue": "default"},
            },
            "reconcile-shadow-evaluation-cases": {
                "task": "app.workers.tasks.reconcile_shadow_evaluation_cases",
                "schedule": settings.outbox_dispatch_interval_seconds,
                "options": {"queue": "default"},
            },
        },
    )
    return app


celery_app = create_celery_app()
