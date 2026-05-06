from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.storage import Storage
from app.db import models as db_models
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from app.domains.rendering.service import RenderJobNotFoundError
from app.domains.rendering.state_machine import (
    TERMINAL_RENDER_JOB_STATUSES,
    ensure_render_job_transition_allowed,
)
from app.integrations.ai_render.base import AiRenderAdapter, AiRenderError, AiRenderRequest


class RenderPipeline:
    def __init__(
        self,
        db_session: Session,
        renderer: AiRenderAdapter,
        storage: Storage | None = None,
    ) -> None:
        self.db_session = db_session
        self.renderer = renderer
        self.storage = storage

    def run(self, job_id: str) -> None:
        job = self._get_job(job_id)
        current_status = RenderJobStatus(job.status)
        if current_status in TERMINAL_RENDER_JOB_STATUSES:
            return

        self._advance_to_rendering(job)
        self._render_scenes(job)
        self._summarize_job(job)
        self.db_session.commit()

    def _get_job(self, job_id: str) -> db_models.RenderJob:
        job = self.db_session.scalar(
            select(db_models.RenderJob)
            .where(db_models.RenderJob.id == job_id)
            .options(
                selectinload(db_models.RenderJob.style_template),
                selectinload(db_models.RenderJob.scenes).selectinload(
                    db_models.RenderScene.assets
                ),
            )
        )
        if job is None:
            raise RenderJobNotFoundError(job_id)
        return job

    def _advance_to_rendering(self, job: db_models.RenderJob) -> None:
        current_status = RenderJobStatus(job.status)
        if current_status == RenderJobStatus.CREATED:
            self._set_job_status(job, RenderJobStatus.PLAN_RESOLVED)
            current_status = RenderJobStatus.PLAN_RESOLVED
        if current_status == RenderJobStatus.PLAN_RESOLVED:
            self._set_job_status(job, RenderJobStatus.STRUCTURE_READY)
            current_status = RenderJobStatus.STRUCTURE_READY
        if current_status == RenderJobStatus.STRUCTURE_READY:
            self._set_job_status(job, RenderJobStatus.RENDERING)

    def _render_scenes(self, job: db_models.RenderJob) -> None:
        for scene in sorted(job.scenes, key=lambda render_scene: render_scene.room_type):
            scene_status = RenderSceneStatus(scene.status)
            if scene_status == RenderSceneStatus.SUCCEEDED:
                continue

            scene.status = RenderSceneStatus.RENDERING.value
            try:
                result = self.renderer.render_scene(
                    AiRenderRequest(
                        job_id=job.id,
                        scene_id=scene.id,
                        room_type=scene.room_type,
                        style_code=job.style_template.code,
                    )
                )
            except AiRenderError as error:
                scene.status = RenderSceneStatus.FAILED.value
                scene.failure_reason = str(error)
                continue

            image_url = result.image_url
            if self.storage is not None:
                image_url = self.storage.put_bytes(
                    f"render-jobs/{job.id}/scenes/{scene.id}.jpg",
                    "image/jpeg",
                    result.image_url.encode("utf-8"),
                ).url

            self.db_session.add(
                db_models.RenderAsset(
                    id=f"asset-{scene.id}",
                    render_scene_id=scene.id,
                    image_url=image_url,
                    width=result.width,
                    height=result.height,
                    provider_request_id=result.provider_request_id,
                )
            )
            scene.status = RenderSceneStatus.SUCCEEDED.value
            scene.failure_reason = None

    def _summarize_job(self, job: db_models.RenderJob) -> None:
        success_count = sum(
            scene.status == RenderSceneStatus.SUCCEEDED.value for scene in job.scenes
        )
        failed_count = sum(
            scene.status == RenderSceneStatus.FAILED.value for scene in job.scenes
        )

        if failed_count == 0:
            self._set_job_status(job, RenderJobStatus.SUCCEEDED)
            job.failure_summary = None
        elif success_count == 0:
            self._set_job_status(job, RenderJobStatus.FAILED)
            job.failure_summary = f"{failed_count} 个场景渲染失败"
        else:
            self._set_job_status(job, RenderJobStatus.PARTIAL_READY)
            job.failure_summary = f"{failed_count} 个场景渲染失败"

    def _set_job_status(self, job: db_models.RenderJob, target: RenderJobStatus) -> None:
        current = RenderJobStatus(job.status)
        if current == target:
            return
        ensure_render_job_transition_allowed(current, target)
        job.status = target.value
