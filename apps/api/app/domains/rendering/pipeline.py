from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.storage import Storage
from app.db import models as db_models
from app.domains.rendering.control_maps import (
    SpatialModel,
    SpatialModelBuilder,
    select_target_room,
)
from app.domains.rendering.furniture_plan import build_room_furniture_plan
from app.domains.rendering.perspective import render_room_wireframe
from app.domains.rendering.prompt import RenderPromptBuilder
from app.domains.rendering.quality import QualityChecker, QualityCheckError
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from app.domains.rendering.service import RenderJobNotFoundError
from app.domains.rendering.state_machine import (
    TERMINAL_RENDER_JOB_STATUSES,
    ensure_render_job_transition_allowed,
)
from app.integrations.ai_render.base import (
    AiRenderAdapter,
    AiRenderError,
    AiRenderRequest,
    AiRenderResult,
)

ASSET_EXTENSIONS_BY_MIME_TYPE = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}


class RenderPipeline:
    def __init__(
        self,
        db_session: Session,
        renderer: AiRenderAdapter,
        storage: Storage | None = None,
        quality_checker: QualityChecker | None = None,
        control_image_size: tuple[int, int] | None = None,
    ) -> None:
        self.db_session = db_session
        self.renderer = renderer
        self.storage = storage
        self.quality_checker = quality_checker
        # 控制图画布尺寸(纵横比跟随输出 image_size, 问题 #4);None 沿用方图默认
        self.control_image_size = control_image_size

    def run(self, job_id: str) -> None:
        job = self._get_job(job_id)
        current_status = RenderJobStatus(job.status)
        if current_status in TERMINAL_RENDER_JOB_STATUSES:
            return

        self._advance_to_rendering(job)
        self.db_session.commit()
        self._render_scenes(job)
        self._summarize_job(job)
        self.db_session.commit()

    def _get_job(self, job_id: str) -> db_models.RenderJob:
        job = self.db_session.scalar(
            select(db_models.RenderJob)
            .where(db_models.RenderJob.id == job_id)
            .options(
                selectinload(db_models.RenderJob.structure_snapshot),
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
            self._set_job_status(job, RenderJobStatus.QUEUED)
            current_status = RenderJobStatus.QUEUED
        if current_status == RenderJobStatus.QUEUED:
            self._set_job_status(job, RenderJobStatus.RENDERING)

    def _render_scenes(self, job: db_models.RenderJob) -> None:
        spatial_model = self._prepare_spatial_model(job)
        prompt_builder = RenderPromptBuilder()
        for scene in sorted(job.scenes, key=lambda render_scene: render_scene.room_type):
            scene_status = RenderSceneStatus(scene.status)
            if scene_status == RenderSceneStatus.SUCCEEDED:
                continue

            scene.status = RenderSceneStatus.RENDERING.value
            self.db_session.commit()
            try:
                control_width, control_height = self.control_image_size or (1280, 1280)
                control_png = (
                    render_room_wireframe(
                        spatial_model,
                        scene.room_type,
                        width=control_width,
                        height=control_height,
                        room_id=scene.structure_room_id,
                    )
                    if spatial_model is not None
                    else None
                )
                if control_png is not None and self.storage is not None:
                    self.storage.put_bytes(
                        f"render-jobs/{job.id}/control-maps/{scene.id}.png",
                        "image/png",
                        control_png,
                    )
                furniture_plan_text = ""
                if spatial_model is not None:
                    target_room = select_target_room(
                        spatial_model.rooms, scene.structure_room_id, scene.room_type
                    )
                    if target_room is not None:
                        furniture_plan_text = build_room_furniture_plan(
                            scene.room_type, target_room, spatial_model.openings
                        ).to_prompt_text()
                render_prompt = prompt_builder.build(
                    model=spatial_model,
                    room_type=scene.room_type,
                    style_name=job.style_template.name,
                    style_prompt_config=job.style_template.prompt_config,
                    has_control_image=control_png is not None,
                    room_id=scene.structure_room_id,
                    furniture_plan_text=furniture_plan_text,
                )
                result = self.renderer.render_scene(
                    AiRenderRequest(
                        job_id=job.id,
                        scene_id=scene.id,
                        room_type=scene.room_type,
                        style_code=job.style_template.code,
                        prompt=render_prompt.prompt,
                        negative_prompt=render_prompt.negative_prompt,
                        control_image_bytes=control_png,
                    )
                )
            except AiRenderError as error:
                scene.status = RenderSceneStatus.FAILED.value
                scene.failure_reason = str(error)
                self.db_session.commit()
                continue

            try:
                self._check_render_result(scene.id, result)
                image_url = self._store_render_result(job.id, scene.id, result)
                self._check_asset(scene.id, image_url, result)
            except QualityCheckError as error:
                scene.status = RenderSceneStatus.FAILED.value
                scene.failure_reason = str(error)
                self.db_session.commit()
                continue

            asset = db_models.RenderAsset(
                id=str(uuid4()),
                render_scene_id=scene.id,
                image_url=image_url,
                width=result.width,
                height=result.height,
                provider_request_id=result.provider_request_id,
            )
            scene.assets.append(asset)
            scene.status = RenderSceneStatus.SUCCEEDED.value
            scene.failure_reason = None
            self.db_session.commit()

        try:
            self._check_job(job)
        except QualityCheckError as error:
            self._apply_job_quality_failure(job, error)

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

    def _asset_path(self, job_id: str, scene_id: str, result: AiRenderResult) -> str:
        extension = ASSET_EXTENSIONS_BY_MIME_TYPE.get(result.mime_type, "jpg")
        return f"render-jobs/{job_id}/scenes/{scene_id}.{extension}"

    def _prepare_spatial_model(self, job: db_models.RenderJob) -> SpatialModel | None:
        if job.structure_snapshot is None:
            return None
        return SpatialModelBuilder().build(self._structure_snapshot_source(job.structure_snapshot))

    def _structure_snapshot_source(
        self,
        structure_snapshot: db_models.StructureSnapshot,
    ) -> dict[str, object]:
        return {
            "roomInfoList": structure_snapshot.rooms or [],
            "wallProfile": structure_snapshot.walls or [],
            "holeInfoList": structure_snapshot.openings or [],
            "elementMeshInfoList": structure_snapshot.element_mesh_summary or [],
        }

    def _store_render_result(
        self,
        job_id: str,
        scene_id: str,
        result: AiRenderResult,
    ) -> str:
        if self.storage is None:
            return result.image_url
        return self.storage.put_bytes(
            self._asset_path(job_id, scene_id, result),
            result.mime_type,
            result.image_bytes or result.image_url.encode("utf-8"),
        ).url

    def _check_render_result(self, scene_id: str, result: AiRenderResult) -> None:
        if self.quality_checker is not None:
            self.quality_checker.check_render_result(scene_id, result)

    def _check_asset(
        self,
        scene_id: str,
        image_url: str,
        result: AiRenderResult,
    ) -> None:
        if self.quality_checker is not None:
            self.quality_checker.check_asset(
                scene_id=scene_id,
                image_url=image_url,
                width=result.width,
                height=result.height,
            )

    def _check_job(self, job: db_models.RenderJob) -> None:
        if self.quality_checker is not None:
            self.quality_checker.check_job(job)

    def _apply_job_quality_failure(
        self,
        job: db_models.RenderJob,
        error: QualityCheckError,
    ) -> None:
        issues_by_scene_id = {
            issue.scene_id: issue for issue in error.issues if issue.scene_id is not None
        }
        for scene in job.scenes:
            issue = issues_by_scene_id.get(scene.id)
            if issue is None:
                continue
            scene.status = RenderSceneStatus.FAILED.value
            scene.failure_reason = f"{issue.code}: {issue.message}"
