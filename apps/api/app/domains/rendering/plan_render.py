"""RENDER-DOC：按户型方案文档为单个房间建效果图任务。

一个房间一次生成 = 一个任务一个场景 = 1 次配额。家具布局取自文档原样冻结，
服务端只复核机位与结构对应关系；建单、冻结、扣额、投递在同一事务内完成。
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.db import models as db_models
from app.domains.ai_models.errors import AiModelNotFoundError
from app.domains.ai_models.service import AiModelService
from app.domains.outbox.service import OutboxService
from app.domains.plan_documents.schemas import PlanPoint
from app.domains.plan_furniture.service import (
    is_explicit_preset,
    resolve_builtin_asset_bindings,
    resolve_custom_asset_bindings,
)
from app.domains.quotas.service import QuotaExceededError, QuotaService
from app.domains.rendering.config_freeze import build_renderer_config_snapshot
from app.domains.rendering.schemas import (
    CreatePlanRenderJobRequest,
    PlanRenderCamera,
    PlanRenderCameraPreview,
    PlanRenderCameraPreviewRequest,
    PlanRoomCameraPreview,
    RenderJob,
    RenderJobStatus,
    RenderSceneStatus,
)
from app.domains.rendering.service import RenderJobQueue, RenderJobService
from app.domains.rendering.state_machine import ACTIVE_RENDER_JOB_STATUSES
from app.domains.scenes.document_freezing import (
    DocumentFreezeError,
    auto_camera_candidates,
    auto_camera_params,
    freeze_document_scene,
    resolve_document_room,
)
from app.domains.scenes.document_layout import room_type_label
from app.domains.scenes.plan_assets import resolve_mismatched_presets
from app.domains.styles.seed import seed_default_style_templates

# 可归因于提交内容的错误 → 422；其余冻结错误按服务端故障处理。
CLIENT_PLAN_RENDER_CODES = frozenset({
    "document_room_missing",
    "document_room_unrenderable",
    "structure_room_missing",
    "input_camera_invalid",
    "input_camera_required",
    "no_safe_camera",
})


class PlanRenderError(Exception):
    """带稳定错误码的建单拒绝；status_code 由路由按 code 决定。"""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


def _plan_camera(params: dict) -> PlanRenderCamera:
    return PlanRenderCamera(
        eye=PlanPoint(x=params["eye"][0], y=params["eye"][1]),
        target=PlanPoint(x=params["target"][0], y=params["target"][1]),
        eye_height_mm=params["eye_height_mm"],
        target_height_mm=params["target_height_mm"],
        fov_horizontal_deg=params["fov_horizontal_deg"],
    )


def document_sha256(document_json: dict) -> str:
    blob = json.dumps(document_json, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class PlanRenderJobService:
    def __init__(
        self,
        db_session: Session,
        *,
        quota_service: QuotaService,
        queue: RenderJobQueue,
        render_jobs: RenderJobService,
    ) -> None:
        self.db_session = db_session
        self.quota_service = quota_service
        self.queue = queue
        self.render_jobs = render_jobs

    def create(
        self,
        user_id: str,
        request: CreatePlanRenderJobRequest,
        *,
        tenant_id: str,
        idempotency_key: str | None = None,
    ) -> RenderJob:
        idempotency_key = (idempotency_key or "").strip() or None
        if idempotency_key is not None:
            existing = self._find_by_idempotency_key(user_id, idempotency_key)
            if existing is not None:
                return self.render_jobs.get_render_job(user_id, existing.id)

        document = request.document
        if document.source.kujialePlanId != request.plan_id:
            raise PlanRenderError("plan_mismatch", "方案文档与户型不一致")
        try:
            AiModelService(self.db_session).get_default_entity(tenant_id=tenant_id)
        except AiModelNotFoundError as error:
            raise PlanRenderError("ai_model_not_configured", "尚未配置默认 AI 模型") from error
        style_template = self._style_template(request.style_template_id)
        structure = self._structure(str(document.source.structureSnapshotId), request.plan_id)

        try:
            custom_bindings = resolve_custom_asset_bindings(
                self.db_session,
                tenant_id=tenant_id,
                preset_ids=(item.presetId for item in document.furniture.values()),
            )
            builtin_bindings = resolve_builtin_asset_bindings(
                self.db_session,
                tenant_id=tenant_id,
                categories=(
                    item.categoryId
                    for item in document.furniture.values()
                    if not is_explicit_preset(item.presetId)
                ),
            )
            context = resolve_document_room(
                structure,
                document,
                request.room_id,
                custom_asset_bindings=custom_bindings,
                builtin_asset_bindings=builtin_bindings,
                mismatched_presets=resolve_mismatched_presets(
                    self.db_session,
                    tenant_id=tenant_id,
                    furniture=(
                        (item.categoryId, item.presetId) for item in document.furniture.values()
                    ),
                ),
            )
            if request.camera is None:
                camera_params = auto_camera_params(context)
            else:
                camera = request.camera
                camera_params = {
                    "v": 3,
                    "eye": [camera.eye.x, camera.eye.y],
                    "target": [camera.target.x, camera.target.y],
                    "eye_height_mm": camera.eye_height_mm,
                    "target_height_mm": camera.target_height_mm,
                    "fov_horizontal_deg": camera.fov_horizontal_deg,
                    "selection_mode": "user",
                }
        except DocumentFreezeError as error:
            raise PlanRenderError(error.code, error.message) from error
        self._reject_active_room(user_id, structure.id, context.room.id)
        if self.quota_service.get_today_quota(user_id).remaining <= 0:
            raise QuotaExceededError(user_id)

        document_json = document.model_dump(mode="json")
        renderer_config_snapshot = build_renderer_config_snapshot(self.db_session, tenant_id)
        outbox_event = None
        try:
            job = db_models.RenderJob(
                id=str(uuid4()),
                tenant_id=tenant_id,
                user_id=user_id,
                floor_plan_snapshot_id=structure.floor_plan_snapshot_id,
                structure_snapshot_id=structure.id,
                style_template_id=style_template.id,
                idempotency_key=idempotency_key,
                status=RenderJobStatus.QUEUED.value,
                renderer_config_snapshot_json=renderer_config_snapshot,
                plan_document_json=document_json,
                plan_document_sha256=document_sha256(document_json),
            )
            self.db_session.add(job)
            self.db_session.flush()
            scene = db_models.RenderScene(
                id=str(uuid4()),
                render_job_id=job.id,
                room_type=room_type_label(document, request.room_id),
                structure_room_id=context.room.id,
                plan_room_id=request.room_id,
                camera_params=camera_params,
                status=RenderSceneStatus.PENDING.value,
            )
            self.db_session.add(scene)
            self.db_session.flush()
            freeze_document_scene(
                self.db_session,
                job=job,
                structure_snapshot=structure,
                style_template=style_template,
                scene=scene,
                context=context,
            )
            self.quota_service.deduct_for_render_job(
                user_id=user_id, render_job_id=job.id, commit=False
            )
            outbox_event = OutboxService(self.db_session).write_event(
                tenant_id=tenant_id,
                event_type="render.job.enqueue",
                aggregate_id=job.id,
                payload={"job_id": job.id},
            )
            self.db_session.commit()
        except IntegrityError:
            self.db_session.rollback()
            if idempotency_key is not None:
                existing = self._find_by_idempotency_key(user_id, idempotency_key)
                if existing is not None:
                    return self.render_jobs.get_render_job(user_id, existing.id)
            raise
        except DocumentFreezeError as error:
            self.db_session.rollback()
            raise PlanRenderError(error.code, error.message) from error
        except Exception:
            self.db_session.rollback()
            raise

        try:
            self.queue.enqueue_render_job(job.id)
            outbox_event.status = "published"
            outbox_event.published_at = datetime.now(UTC)
            self.db_session.commit()
        except Exception:  # noqa: BLE001 — outbox 补投，不影响建单结果
            log_event("render.job.enqueue_deferred", render_job_id=job.id)
        self.db_session.expire_all()
        return self.render_jobs.get_render_job(user_id, job.id)

    def preview_cameras(self, request: PlanRenderCameraPreviewRequest) -> PlanRenderCameraPreview:
        """逐房间计算建单缺省时将使用的自动机位；单个房间失败不影响其余房间。"""
        document = request.document
        if document.source.kujialePlanId != request.plan_id:
            raise PlanRenderError("plan_mismatch", "方案文档与户型不一致")
        structure = self._structure(str(document.source.structureSnapshotId), request.plan_id)
        room_ids = request.room_ids if request.room_ids is not None else list(document.rooms)
        cameras: list[PlanRoomCameraPreview] = []
        for room_id in dict.fromkeys(room_ids):
            try:
                context = resolve_document_room(structure, document, room_id)
                candidates = auto_camera_candidates(context, request.candidate_count)
            except DocumentFreezeError as error:
                cameras.append(PlanRoomCameraPreview(room_id=room_id, error_code=error.code))
                continue
            options = [_plan_camera(params) for params in candidates]
            cameras.append(
                PlanRoomCameraPreview(room_id=room_id, camera=options[0], candidates=options)
            )
        return PlanRenderCameraPreview(cameras=cameras)

    def _find_by_idempotency_key(
        self, user_id: str, idempotency_key: str
    ) -> db_models.RenderJob | None:
        return self.db_session.scalar(
            select(db_models.RenderJob).where(
                db_models.RenderJob.user_id == user_id,
                db_models.RenderJob.idempotency_key == idempotency_key,
            )
        )

    def _style_template(self, template_id: str) -> db_models.StyleTemplate:
        seed_default_style_templates(self.db_session)
        style_template = self.db_session.get(db_models.StyleTemplate, template_id)
        if style_template is None or not style_template.enabled:
            raise PlanRenderError("style_template_unavailable", "所选风格不可用")
        return style_template

    def _structure(self, snapshot_id: str, plan_id: str) -> db_models.StructureSnapshot:
        structure = self.db_session.get(db_models.StructureSnapshot, snapshot_id)
        if structure is None:
            raise PlanRenderError("structure_snapshot_not_found", "户型结构不存在或已失效")
        if structure.floor_plan_snapshot.source_plan_id != plan_id:
            raise PlanRenderError("plan_mismatch", "户型结构与户型不一致")
        return structure

    def _reject_active_room(self, user_id: str, structure_id: str, room_id: str) -> None:
        """同一房间已有进行中的任务时拒绝，避免连点重复扣额。"""
        active = self.db_session.scalar(
            select(db_models.RenderScene.id)
            .join(
                db_models.RenderJob,
                db_models.RenderJob.id == db_models.RenderScene.render_job_id,
            )
            .where(
                db_models.RenderJob.user_id == user_id,
                db_models.RenderJob.structure_snapshot_id == structure_id,
                db_models.RenderJob.status.in_(ACTIVE_RENDER_JOB_STATUSES),
                db_models.RenderScene.structure_room_id == room_id,
            )
            .limit(1)
        )
        if active is not None:
            raise PlanRenderError("room_render_in_progress", "该房间正在生成，请稍候")
