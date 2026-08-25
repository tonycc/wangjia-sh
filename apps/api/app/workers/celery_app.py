from celery import Celery
from kombu import Queue

from app.core.config import get_settings

WORKER_QUEUE_NAMES = (
    "default",
    "kujiale",
    "render",
    "ai",
    "quality",
    "model-derivation",
)


def create_celery_app() -> Celery:
    settings = get_settings()
    app = Celery(
        "ai_interior_worker",
        broker=settings.redis_url,
        # quality_tasks 独立模块(阶段 B1 异步 shadow):注册即绑定 quality queue;
        # 部署侧 docker-compose/start-local.sh 的 worker -Q 已含 quality。
        include=(
            "app.workers.tasks",
            "app.workers.quality_tasks",
            "app.workers.design_asset_tasks",
        ),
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
            "dispatch-design-asset-derivations": {
                "task": "design_asset.dispatch_derivations",
                "schedule": settings.model_derivation_dispatch_interval_seconds,
                "options": {"queue": "default"},
            },
            "cleanup-binding-preparation-snapshots": {
                "task": "app.workers.tasks.cleanup_binding_preparation_snapshots",
                "schedule": settings.binding_preparation_cleanup_interval_seconds,
                "options": {"queue": "default"},
            },
            "collect-style-cover-garbage": {
                "task": "app.workers.tasks.collect_style_cover_garbage",
                "schedule": settings.style_cover_gc_interval_seconds,
                "options": {"queue": "default"},
            },
        },
    )
    return app


celery_app = create_celery_app()
