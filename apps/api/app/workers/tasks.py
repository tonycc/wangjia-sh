from datetime import UTC, datetime
from time import perf_counter

from app.core.config import get_settings
from app.core.logging import log_event, new_trace_id, trace_context
from app.core.metrics import record_worker_job
from app.core.runtime_config import get_effective_config
from app.core.storage import build_storage
from app.db.session import SessionLocal
from app.domains.outbox import dispatcher as outbox_dispatcher
from app.domains.quotas.service import QuotaService
from app.domains.rendering.pipeline import DirectRenderPipeline
from app.domains.rendering.service import RenderJobService
from app.workers.celery_app import celery_app
from app.workers.quantity_export_tasks import export_quantity  # noqa: F401


@celery_app.task(queue="render")
def process_render_job(job_id: str) -> str:
    started = perf_counter()
    settings = get_settings()
    db_session = SessionLocal()
    try:
        with trace_context(new_trace_id()):
            log_event("worker.render_job.start", render_job_id=job_id)
            storage = build_storage(settings)
            pipeline = DirectRenderPipeline(db_session=db_session, storage=storage)
            final_status = pipeline.run(job_id)
            duration_ms = int((perf_counter() - started) * 1000)
            log_event(
                "worker.render_job.finish",
                render_job_id=job_id,
                status=final_status,
                duration_ms=duration_ms,
            )
            record_worker_job("failed" if final_status == "FAILED" else "succeeded")
            return final_status
    except Exception:
        record_worker_job("failed")
        raise
    finally:
        db_session.close()


@celery_app.task(queue="default")
def expire_stale_render_jobs() -> int:
    db_session = SessionLocal()
    cfg = get_effective_config(db_session)
    try:
        service = RenderJobService(
            db_session=db_session,
            quota_service=QuotaService(
                db_session=db_session,
                daily_limit=cfg.daily_free_quota,
            ),
            queue=CeleryRenderJobQueue(),
        )
        expired_count = service.expire_stale_jobs(now=datetime.now(UTC))
        log_event("worker.render_job.expire_stale", expired_count=expired_count)
        return expired_count
    finally:
        db_session.close()


@celery_app.task(queue="default")
def dispatch_outbox_events() -> int:
    db_session = SessionLocal()
    cfg = get_effective_config(db_session)
    try:
        from app.domains.outbox.dispatcher import dispatch_pending

        return dispatch_pending(
            db_session,
            datetime.now(UTC),
            max_attempts=cfg.outbox_max_attempts,
        )
    finally:
        db_session.close()


@celery_app.task(queue="default")
def collect_style_cover_garbage() -> dict:
    from app.domains.styles.cover_service import StyleCoverGarbageCollector

    settings = get_settings()
    db_session = SessionLocal()
    try:
        gc = StyleCoverGarbageCollector(
            db_session=db_session, storage=build_storage(settings)
        )
        report = gc.collect()
        db_session.commit()
        log_event(
            "worker.style_cover.gc",
            deleted=report.get("deleted", 0),
            skipped_active=report.get("skipped_active", 0),
            orphan_deleted=report.get("orphan_deleted", 0),
            failed=report.get("failed", 0) + report.get("orphan_failed", 0),
        )
        return report
    except Exception:
        db_session.rollback()
        raise
    finally:
        db_session.close()


outbox_dispatcher.register(
    "render.job.enqueue",
    lambda payload: process_render_job.delay(payload["job_id"]),
)


class CeleryRenderJobQueue:
    def enqueue_render_job(self, job_id: str) -> None:
        process_render_job.delay(job_id)
