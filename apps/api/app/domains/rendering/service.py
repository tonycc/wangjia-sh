"""直通单跳渲染任务服务：单请求原子建单、多轮对话微调版本链、超时自动退额与管理端查询。"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import uuid4

from sqlalchemy import desc, select, update
from sqlalchemy.orm import Session, selectinload

from app.core.logging import log_event
from app.core.runtime_config import get_effective_config
from app.core.storage import Storage
from app.db import models as db_models
from app.domains.ai_models.models import AiModelConfig
from app.domains.floorplans.schemas import FloorPlanSnapshot, StructureSnapshot
from app.domains.floorplans.service import FloorPlanService
from app.domains.quotas.service import QuotaService
from app.domains.rendering.image_validation import (
    BaseImageValidationError,
    normalize_base_image,
    validate_base_image,
)
from app.domains.rendering.schemas import (
    AdminRenderJobDetail,
    CreateDirectRenderJobPayload,
    RenderAsset,
    RenderAttemptDetail,
    RenderInputProfile,
    RenderJob,
    RenderJobListItem,
    RenderJobStatus,
    RenderScene,
    RenderSceneExecutionDetail,
    RenderSceneStatus,
    RenderSpaceTaskSummary,
    RenderSpaceTaskSummaryItem,
)
from app.domains.styles.schemas import StyleTemplate
from app.domains.styles.service import StyleTemplateService

ACTIVE_JOB_STATUSES = (
    RenderJobStatus.QUEUED.value,
    RenderJobStatus.RENDERING.value,
)


class RenderJobQueue(Protocol):
    def enqueue_render_job(self, job_id: str) -> None: ...


class RenderJobNotFoundError(Exception):
    def __init__(self, job_id: str) -> None:
        self.job_id = job_id
        super().__init__(f"Render job not found: {job_id}")


class DirectRenderError(Exception):
    def __init__(self, code: str, message: str, *, status_code: int = 422) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class RenderJobService:
    def __init__(
        self,
        db_session: Session,
        floorplan_service: FloorPlanService | None = None,
        quota_service: QuotaService | None = None,
        queue: RenderJobQueue | None = None,
        scene_max_retries: int = 3,
        storage: Storage | None = None,
    ) -> None:
        self.db_session = db_session
        self.floorplan_service = floorplan_service
        self.quota_service = quota_service
        self.queue = queue
        self.scene_max_retries = scene_max_retries
        self.storage = storage

    def create_direct_render_job(
        self,
        *,
        user_id: str,
        tenant_id: str,
        payload: CreateDirectRenderJobPayload,
        base_image_bytes: bytes | None,
        preview_image_bytes: bytes | None = None,
        idempotency_key: str | None = None,
    ) -> RenderJob:
        """单请求原子建单：幂等防重 → 房间互斥 → 风格/底图校验（不扣额）→ 存底图 → 事务扣额入队。"""
        cfg = get_effective_config(self.db_session, tenant_id=tenant_id)

        # 1. 幂等校验
        if idempotency_key:
            existing = self.db_session.scalar(
                self._job_query().where(
                    db_models.RenderJob.user_id == user_id,
                    db_models.RenderJob.idempotency_key == idempotency_key,
                )
            )
            if existing is not None:
                return self._to_job_schema(existing)

        # 2. 同房间进行中互斥检查
        in_flight_stmt = select(db_models.RenderJob.id).where(
            db_models.RenderJob.user_id == user_id,
            db_models.RenderJob.room_id == payload.room_id,
            db_models.RenderJob.status.in_(ACTIVE_JOB_STATUSES),
        )
        if payload.user_plan_id:
            in_flight_stmt = in_flight_stmt.where(
                db_models.RenderJob.user_plan_id == payload.user_plan_id
            )
        elif payload.structure_snapshot_id:
            in_flight_stmt = in_flight_stmt.where(
                db_models.RenderJob.structure_snapshot_id == payload.structure_snapshot_id
            )
        if self.db_session.scalar(in_flight_stmt) is not None:
            raise DirectRenderError(
                "room_render_in_progress",
                "该房间已有效果图正在生成中，请稍候完成后再试",
                status_code=409,
            )

        # 3. 校验风格模板与可用 AI 模型
        style = self.db_session.get(db_models.StyleTemplate, payload.style_template_id)
        if style is None:
            from app.domains.styles.seed import seed_default_style_templates

            seed_default_style_templates(self.db_session)
            style = self.db_session.get(db_models.StyleTemplate, payload.style_template_id)
        if style is None or not style.enabled:
            raise DirectRenderError(
                "style_template_unavailable",
                "所选风格不可用，请重新选择风格",
                status_code=404,
            )
        active_model = self._resolve_active_model(tenant_id)
        if active_model is None:
            raise DirectRenderError(
                "ai_model_not_configured",
                "AI 出图模型尚未配置，请联系管理员",
                status_code=503,
            )

        # 4. 校验微调父任务或上传的 3D 底图（均在扣额度之前）
        parent_job: db_models.RenderJob | None = None
        root_job_id: str | None = None
        version = 1
        base_object_path: str | None = None
        base_sha256: str | None = None
        preview_object_path: str | None = None

        if payload.parent_job_id:
            parent_job = self.db_session.scalar(
                self._job_query().where(
                    db_models.RenderJob.id == payload.parent_job_id,
                    db_models.RenderJob.user_id == user_id,
                )
            )
            if parent_job is None:
                raise DirectRenderError(
                    "parent_job_not_found",
                    "未找到待微调的原效果图",
                    status_code=404,
                )
            if parent_job.status != RenderJobStatus.SUCCEEDED.value:
                raise DirectRenderError(
                    "parent_job_not_ready",
                    "原效果图尚未生成完成，暂不可微调",
                    status_code=409,
                )
            if not (payload.user_prompt and payload.user_prompt.strip()):
                raise DirectRenderError(
                    "refinement_prompt_required",
                    "请描述希望微调的内容（如调整灯光、窗帘或墙面颜色）",
                    status_code=422,
                )
            root_job_id = parent_job.root_job_id or parent_job.id
            version = (parent_job.version or 1) + 1
            base_object_path = parent_job.base_image_object_path
            base_sha256 = parent_job.base_image_sha256
            preview_object_path = parent_job.preview_image_object_path
        else:
            if not base_image_bytes:
                raise DirectRenderError(
                    "base_image_required",
                    "缺少 3D 视角底图，请重新拍摄当前视角",
                    status_code=422,
                )
            try:
                validate_base_image(
                    base_image_bytes,
                    min_variance=cfg.render_blank_image_min_variance,
                    max_single_color_ratio=cfg.render_blank_image_max_single_color_ratio,
                )
            except BaseImageValidationError as error:
                raise DirectRenderError(error.code, error.message, status_code=422) from error
            base_image_bytes = normalize_base_image(base_image_bytes)

        # 5. 上传底图与可选 3D 实时取景原图至对象存储（仅首图需要）
        job_id = str(uuid4())
        scene_id = str(uuid4())
        if not payload.parent_job_id and base_image_bytes is not None:
            base_sha256 = hashlib.sha256(base_image_bytes).hexdigest()
            base_object_path = f"renders/{tenant_id}/{job_id}/base.jpg"
            if self.storage is not None:
                self.storage.put_bytes(
                    base_object_path,
                    "image/jpeg",
                    base_image_bytes,
                )
            if preview_image_bytes:
                preview_object_path = f"renders/{tenant_id}/{job_id}/preview.jpg"
                if self.storage is not None:
                    self.storage.put_bytes(
                        preview_object_path,
                        "image/jpeg",
                        preview_image_bytes,
                    )

        # 6. 单事务写入任务、单场景并原子扣减额度
        clean_clay = [item.strip() for item in payload.clay_categories if item.strip()][:20]
        floor_plan_snapshot_id = (
            payload.floor_plan_snapshot_id
            or (parent_job.floor_plan_snapshot_id if parent_job else None)
        )
        structure_snapshot_id = (
            payload.structure_snapshot_id
            or (parent_job.structure_snapshot_id if parent_job else None)
        )
        job = db_models.RenderJob(
            id=job_id,
            tenant_id=tenant_id,
            user_id=user_id,
            floor_plan_snapshot_id=floor_plan_snapshot_id,
            structure_snapshot_id=structure_snapshot_id,
            style_template_id=style.id,
            idempotency_key=idempotency_key,
            status=RenderJobStatus.QUEUED.value,
            user_plan_id=payload.user_plan_id or (parent_job.user_plan_id if parent_job else None),
            parent_job_id=parent_job.id if parent_job else None,
            root_job_id=root_job_id or job_id,
            version=version,
            room_id=payload.room_id,
            room_type=payload.room_type,
            room_label=payload.room_label,
            focal_zone=payload.focal_zone,
            user_prompt=payload.user_prompt.strip() if payload.user_prompt else None,
            clay_categories_json=clean_clay,
            base_image_object_path=base_object_path,
            base_image_sha256=base_sha256,
            preview_image_object_path=preview_object_path,
            renderer_config_snapshot_json={
                "model_id": active_model.id,
                "model_protocol": active_model.protocol,
                "model_name": active_model.model_id,
                "input_recipe": "direct_refine_4x3_v1" if parent_job else "direct_4x3_v1",
            },
        )
        scene = db_models.RenderScene(
            id=scene_id,
            render_job_id=job_id,
            room_type=payload.room_type,
            plan_room_id=payload.room_id,
            status=RenderSceneStatus.PENDING.value,
        )
        self.db_session.add(job)
        self.db_session.add(scene)
        self.db_session.flush()

        if self.quota_service is not None:
            self.quota_service.deduct_for_render_job(user_id, job_id, commit=False)

        self.db_session.commit()

        if self.queue is not None:
            self.queue.enqueue_render_job(job_id)

        return self.get_render_job(user_id, job_id)

    def get_render_job(self, user_id: str, job_id: str) -> RenderJob:
        job = self.db_session.scalar(
            self._job_query().where(
                db_models.RenderJob.id == job_id,
                db_models.RenderJob.user_id == user_id,
            )
        )
        if job is None:
            raise RenderJobNotFoundError(job_id)
        return self._to_job_schema(job)

    def list_user_render_jobs(
        self,
        user_id: str,
        status_filter: RenderJobStatus | None = None,
        user_plan_id: str | None = None,
    ) -> list[RenderJobListItem]:
        stmt = self._job_query().where(db_models.RenderJob.user_id == user_id)
        if status_filter is not None:
            stmt = stmt.where(db_models.RenderJob.status == status_filter.value)
        if user_plan_id is not None:
            stmt = stmt.where(db_models.RenderJob.user_plan_id == user_plan_id)
        stmt = stmt.order_by(desc(db_models.RenderJob.created_at))
        jobs = self.db_session.scalars(stmt).all()
        return [self._to_list_item(job) for job in jobs]

    def get_user_render_space_task_summary(
        self,
        user_id: str,
        *,
        structure_snapshot_id: str,
        style_template_id: str,
    ) -> RenderSpaceTaskSummary:
        stmt = (
            self._job_query()
            .where(
                db_models.RenderJob.user_id == user_id,
                db_models.RenderJob.structure_snapshot_id == structure_snapshot_id,
                db_models.RenderJob.style_template_id == style_template_id,
            )
            .order_by(desc(db_models.RenderJob.created_at))
        )
        jobs = self.db_session.scalars(stmt).all()
        seen_rooms: set[str] = set()
        spaces: list[RenderSpaceTaskSummaryItem] = []
        for job in jobs:
            rid = job.room_id or (job.scenes[0].plan_room_id if job.scenes else None)
            if not rid or rid in seen_rooms:
                continue
            seen_rooms.add(rid)
            spaces.append(
                RenderSpaceTaskSummaryItem(
                    room_id=rid,
                    job_id=job.id,
                    status=RenderJobStatus(job.status),
                    result_image_url=self._result_image_url(job),
                    updated_at=job.updated_at,
                )
            )
        return RenderSpaceTaskSummary(
            structure_snapshot_id=structure_snapshot_id,
            style_template_id=style_template_id,
            spaces=spaces,
        )

    def list_admin_render_jobs(self) -> list[RenderJob]:
        stmt = self._job_query().order_by(desc(db_models.RenderJob.created_at))
        jobs = self.db_session.scalars(stmt).all()
        return [self._to_job_schema(job) for job in jobs]

    def get_admin_render_job(self, job_id: str) -> AdminRenderJobDetail:
        job = self.db_session.scalar(
            self._job_query()
            .options(
                selectinload(db_models.RenderJob.scenes).selectinload(
                    db_models.RenderScene.attempts
                )
            )
            .where(db_models.RenderJob.id == job_id)
        )
        if job is None:
            raise RenderJobNotFoundError(job_id)

        base = self._to_job_schema(job)
        style_ref_url: str | None = None
        if job.style_template is not None:
            ref_path = self._style_reference_path(job.style_template)
            if ref_path:
                style_ref_url = self._sign_url(ref_path)

        execution_details: list[RenderSceneExecutionDetail] = []
        for scene in job.scenes:
            attempts = [
                RenderAttemptDetail(
                    id=a.id,
                    attempt_type=a.attempt_type,
                    attempt_no=a.attempt_no,
                    status=a.status,
                    model_protocol=a.model_protocol,
                    model_name=a.model_name,
                    model_params=a.model_params_json,
                    prompt=a.prompt,
                    negative_prompt=a.negative_prompt,
                    seed=a.seed,
                    provider_request_id=a.provider_request_id,
                    started_at=a.started_at,
                    finished_at=a.finished_at,
                    duration_ms=a.duration_ms,
                    error_code=a.error_code,
                    usage=a.usage_json,
                    unit_price_snapshot=a.unit_price_snapshot_json,
                    asset_id=a.asset_id,
                )
                for a in sorted(scene.attempts, key=lambda item: item.attempt_no)
            ]
            execution_details.append(
                RenderSceneExecutionDetail(
                    scene_id=scene.id,
                    selected_asset_id=scene.selected_asset_id,
                    attempts=attempts,
                )
            )
        return AdminRenderJobDetail(
            **base.model_dump(),
            style_reference_image_url=style_ref_url,
            execution_details=execution_details,
        )

    def expire_stale_jobs(self, *, now: datetime | None = None) -> int:
        """统一超时规则：超时即 CAS 标 FAILED 并在同一事务内自动退还用户额度。"""
        current = now or datetime.now(UTC)
        cfg = get_effective_config(self.db_session)
        cutoff = current - timedelta(minutes=cfg.render_job_expire_after_minutes)

        stale_jobs = self.db_session.scalars(
            select(db_models.RenderJob).where(
                db_models.RenderJob.status.in_(ACTIVE_JOB_STATUSES),
                db_models.RenderJob.created_at <= cutoff,
            )
        ).all()

        expired_count = 0
        quota_svc = self.quota_service or QuotaService(
            self.db_session, daily_limit=cfg.daily_free_quota
        )
        for job in stale_jobs:
            res = self.db_session.execute(
                update(db_models.RenderJob)
                .where(
                    db_models.RenderJob.id == job.id,
                    db_models.RenderJob.status.in_(ACTIVE_JOB_STATUSES),
                )
                .values(
                    status=RenderJobStatus.FAILED.value,
                    failure_code="job_timeout",
                    failure_origin="system",
                    failure_summary="效果图生成超时，已自动退还本次额度",
                    updated_at=current,
                )
            )
            if res.rowcount != 1:
                continue

            self.db_session.execute(
                update(db_models.RenderScene)
                .where(
                    db_models.RenderScene.render_job_id == job.id,
                    db_models.RenderScene.status.in_(
                        (RenderSceneStatus.PENDING.value, RenderSceneStatus.RENDERING.value)
                    ),
                )
                .values(
                    status=RenderSceneStatus.FAILED.value,
                    failure_code="job_timeout",
                    failure_origin="system",
                    failure_reason="效果图生成超时，已自动退还本次额度",
                    updated_at=current,
                )
            )
            scene_ids = list(
                self.db_session.scalars(
                    select(db_models.RenderScene.id).where(
                        db_models.RenderScene.render_job_id == job.id
                    )
                ).all()
            )
            if scene_ids:
                self.db_session.execute(
                    update(db_models.RenderAttempt)
                    .where(
                        db_models.RenderAttempt.render_scene_id.in_(scene_ids),
                        db_models.RenderAttempt.status == "RUNNING",
                    )
                    .values(
                        status="INTERRUPTED",
                        error_code="job_timeout",
                        finished_at=current,
                    )
                )

            quota_svc.refund_in_transaction(
                job.user_id,
                job.id,
                reason="job_timeout_auto_refund",
            )
            expired_count += 1
            log_event("render.job.timeout_failed_and_refunded", job_id=job.id, user_id=job.user_id)

        if expired_count > 0:
            self.db_session.commit()
        return expired_count

    def _resolve_active_model(self, tenant_id: str) -> AiModelConfig | None:
        return self.db_session.scalar(
            select(AiModelConfig)
            .where(AiModelConfig.tenant_id == tenant_id)
            .order_by(AiModelConfig.is_default.desc(), AiModelConfig.updated_at.desc())
        )

    def _job_query(self):
        return select(db_models.RenderJob).options(
            selectinload(db_models.RenderJob.floor_plan_snapshot),
            selectinload(db_models.RenderJob.structure_snapshot),
            selectinload(db_models.RenderJob.style_template),
            selectinload(db_models.RenderJob.scenes).selectinload(
                db_models.RenderScene.assets
            ),
        )

    def _sign_url(self, raw_or_path: str | None) -> str | None:
        if not raw_or_path:
            return None
        if raw_or_path.startswith(("http://", "https://", "data:")):
            return raw_or_path
        if self.storage is not None:
            return self.storage.signed_url(raw_or_path, 3600)
        return raw_or_path

    def _result_image_url(self, job: db_models.RenderJob) -> str | None:
        for scene in job.scenes:
            for asset in scene.assets:
                if scene.selected_asset_id and asset.id == scene.selected_asset_id:
                    return self._sign_url(asset.object_path or asset.image_url)
            if scene.assets:
                first = scene.assets[0]
                return self._sign_url(first.object_path or first.image_url)
        return None

    def _style_reference_path(self, style: db_models.StyleTemplate) -> str | None:
        if style.active_cover_asset is not None and style.active_cover_asset.object_path:
            return style.active_cover_asset.object_path
        for ref in style.style_reference_assets or []:
            if ref.object_path:
                return ref.object_path
        return None

    def _to_style_schema(self, style: db_models.StyleTemplate | None) -> StyleTemplate | None:
        if style is None:
            return None
        return StyleTemplateService(self.db_session, storage=self.storage)._to_schema(style)

    def _to_floor_plan_schema(
        self, snapshot: db_models.FloorPlanSnapshot | None
    ) -> FloorPlanSnapshot | None:
        if snapshot is None:
            return None
        return FloorPlanSnapshot(
            id=snapshot.id,
            source_plan_id=snapshot.source_plan_id,
            city=snapshot.city,
            community_name=snapshot.community_name,
            name=snapshot.name,
            area_square_meters=float(snapshot.area_square_meters),
            room_summary=snapshot.room_summary,
            raw_snapshot_url=self._sign_url(snapshot.raw_snapshot_url),
        )

    def _to_structure_schema(
        self, snapshot: db_models.StructureSnapshot | None
    ) -> StructureSnapshot | None:
        if snapshot is None:
            return None
        return StructureSnapshot(
            id=snapshot.id,
            floor_plan_snapshot_id=snapshot.floor_plan_snapshot_id,
            rooms=snapshot.rooms or [],
            walls=snapshot.walls or [],
            openings=snapshot.openings or [],
            element_mesh_summary=snapshot.element_mesh_summary or [],
            raw_snapshot_url=self._sign_url(snapshot.raw_snapshot_url),
        )

    def _to_job_schema(self, job: db_models.RenderJob) -> RenderJob:
        scenes: list[RenderScene] = []
        completed_count = 0
        failed_count = 0
        for scene in job.scenes:
            if scene.status == RenderSceneStatus.SUCCEEDED.value:
                completed_count += 1
            elif scene.status == RenderSceneStatus.FAILED.value:
                failed_count += 1
            assets = [
                RenderAsset(
                    id=a.id,
                    scene_id=scene.id,
                    image_url=self._sign_url(a.object_path or a.image_url) or a.image_url,
                    width=a.width,
                    height=a.height,
                    provider_request_id=a.provider_request_id,
                    status=a.status,
                    variant=a.variant,
                    content_hash=a.content_hash,
                    provenance=a.provenance_manifest_json,
                )
                for a in scene.assets
            ]
            result_state = (
                "ai_result"
                if scene.status == RenderSceneStatus.SUCCEEDED.value and assets
                else "failed"
                if scene.status == RenderSceneStatus.FAILED.value
                else "pending"
            )
            scenes.append(
                RenderScene(
                    id=scene.id,
                    job_id=job.id,
                    room_type=scene.room_type,
                    status=RenderSceneStatus(scene.status),
                    assets=assets,
                    failure_reason=scene.failure_reason,
                    failure_code=scene.failure_code,
                    failure_origin=scene.failure_origin,
                    structure_room_id=scene.structure_room_id,
                    plan_room_id=scene.plan_room_id,
                    selected_asset_id=scene.selected_asset_id,
                    result_state=result_state,
                )
            )
        snap = job.renderer_config_snapshot_json or {}
        return RenderJob(
            id=job.id,
            user_id=job.user_id,
            status=RenderJobStatus(job.status),
            user_plan_id=job.user_plan_id,
            parent_job_id=job.parent_job_id,
            root_job_id=job.root_job_id,
            version=job.version or 1,
            room_id=job.room_id,
            room_type=job.room_type,
            room_label=job.room_label,
            focal_zone=job.focal_zone,
            user_prompt=job.user_prompt,
            clay_categories=list(job.clay_categories_json or []),
            base_image_url=self._sign_url(job.base_image_object_path),
            preview_image_url=self._sign_url(job.preview_image_object_path),
            result_image_url=self._result_image_url(job),
            floor_plan_snapshot=self._to_floor_plan_schema(job.floor_plan_snapshot),
            structure_snapshot=self._to_structure_schema(job.structure_snapshot),
            style_template=self._to_style_schema(job.style_template),
            scenes=scenes,
            completed_scene_count=completed_count,
            failed_scene_count=failed_count,
            failure_summary=job.failure_summary,
            failure_code=job.failure_code,
            failure_origin=job.failure_origin,
            input_profile=RenderInputProfile(
                model_protocol=snap.get("model_protocol"),
                model_name=snap.get("model_name"),
                input_recipe=snap.get("input_recipe", "direct_4x3_v1"),
            ),
            created_at=job.created_at,
            updated_at=job.updated_at,
        )

    def _to_list_item(self, job: db_models.RenderJob) -> RenderJobListItem:
        completed = sum(1 for s in job.scenes if s.status == RenderSceneStatus.SUCCEEDED.value)
        failed = sum(1 for s in job.scenes if s.status == RenderSceneStatus.FAILED.value)
        return RenderJobListItem(
            id=job.id,
            status=RenderJobStatus(job.status),
            user_plan_id=job.user_plan_id,
            parent_job_id=job.parent_job_id,
            root_job_id=job.root_job_id,
            version=job.version or 1,
            room_id=job.room_id,
            room_label=job.room_label,
            focal_zone=job.focal_zone,
            user_prompt=job.user_prompt,
            base_image_url=self._sign_url(job.base_image_object_path),
            preview_image_url=self._sign_url(job.preview_image_object_path),
            result_image_url=self._result_image_url(job),
            floor_plan_snapshot=self._to_floor_plan_schema(job.floor_plan_snapshot),
            style_template=self._to_style_schema(job.style_template),
            completed_scene_count=completed,
            failed_scene_count=failed,
            failure_summary=job.failure_summary,
            failure_code=job.failure_code,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )
