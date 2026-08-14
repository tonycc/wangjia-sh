"""Celery entrypoints for CPU-only design-model derivation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.logging import log_event
from app.core.storage import build_design_model_storage
from app.db.session import SessionLocal
from app.domains.design_assets.derivation import SubprocessDerivationConverter
from app.domains.design_assets.derivation_service import DesignAssetDerivationService
from app.domains.design_assets.models import DesignAssetDerivationJob
from app.workers.celery_app import celery_app


@celery_app.task(
    name="design_asset.derive",
    queue="model-derivation",
    acks_late=True,
    reject_on_worker_lost=True,
)
def process_design_asset_derivation(job_id: str) -> dict[str, str | None]:
    settings = get_settings()
    workspace_root = Path(settings.model_derivation_workspace_root)
    workspace_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = SessionLocal()
    try:
        result = DesignAssetDerivationService(
            db,
            build_design_model_storage(settings),
            _build_converter(settings),
            workspace_root=workspace_root,
            minimum_free_bytes=settings.model_derivation_min_free_bytes,
            max_attempts=settings.model_derivation_max_attempts,
        ).run(job_id)
        log_event(
            "worker.design_asset.derivation_settled",
            derivation_job_id=job_id,
            status=result.status,
            error_code=result.error_code,
        )
        return {
            "job_id": result.job_id,
            "status": result.status,
            "error_code": result.error_code,
        }
    finally:
        db.close()


@celery_app.task(name="design_asset.dispatch_derivations", queue="default")
def dispatch_design_asset_derivations() -> int:
    """Recover stale work and at-least-once dispatch queued jobs."""

    settings = get_settings()
    db = SessionLocal()
    try:
        now = datetime.now(UTC)
        stale_before = now - timedelta(
            seconds=settings.model_derivation_stale_after_seconds
        )
        stale_jobs = list(
            db.scalars(
                select(DesignAssetDerivationJob)
                .where(
                    DesignAssetDerivationJob.status == "processing",
                    DesignAssetDerivationJob.updated_at < stale_before,
                    DesignAssetDerivationJob.deleted_at.is_(None),
                )
                .with_for_update()
            ).all()
        )
        recovered_count = 0
        exhausted_count = 0
        for job in stale_jobs:
            if job.attempt_count >= settings.model_derivation_max_attempts:
                job.status = "failed"
                job.current_stage = "failed"
                job.error_code = "DERIVATION_ATTEMPTS_EXHAUSTED"
                job.error_message = "模型派生 Worker 超时或中断，且重试次数已耗尽"
                job.finished_at = now
                exhausted_count += 1
            else:
                job.status = "queued"
                job.current_stage = "queued"
                job.error_code = "DERIVATION_WORKER_LOST"
                job.error_message = "模型派生 Worker 超时或中断，已等待重新投递"
                job.finished_at = None
                recovered_count += 1
            job.updated_by = "system:model-derivation"
        db.commit()

        job_ids = list(
            db.scalars(
                select(DesignAssetDerivationJob.id)
                .where(
                    DesignAssetDerivationJob.status == "queued",
                    DesignAssetDerivationJob.attempt_count
                    < settings.model_derivation_max_attempts,
                    DesignAssetDerivationJob.deleted_at.is_(None),
                )
                .order_by(DesignAssetDerivationJob.created_at.asc())
                .limit(settings.model_derivation_dispatch_batch_size)
            ).all()
        )
        dispatched = 0
        for job_id in job_ids:
            try:
                process_design_asset_derivation.delay(job_id)
            except Exception as error:  # noqa: BLE001 - next beat pass retries queued work
                log_event(
                    "worker.design_asset.derivation_enqueue_deferred",
                    derivation_job_id=job_id,
                    error_type=error.__class__.__name__,
                )
                continue
            dispatched += 1
        if stale_jobs or job_ids:
            log_event(
                "worker.design_asset.derivation_dispatch",
                recovered_count=recovered_count,
                exhausted_count=exhausted_count,
                queued_count=len(job_ids),
                dispatched_count=dispatched,
            )
        return dispatched
    finally:
        db.close()


class CeleryDesignAssetDerivationQueue:
    def enqueue_design_asset_derivation(self, job_id: str) -> None:
        process_design_asset_derivation.delay(job_id)


def _build_converter(settings: Settings) -> SubprocessDerivationConverter:
    return SubprocessDerivationConverter(
        (
            settings.model_derivation_blender_executable,
            "--background",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "70",
            "--python",
            settings.model_derivation_converter_script,
            "--",
        ),
        timeout_seconds=settings.model_derivation_timeout_seconds,
    )
