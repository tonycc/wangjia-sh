"""直通单跳渲染执行管线：内存直传 Base64 → 4:3 高清出图 → 容差图检 → AIGC 元数据 → CAS 落库。"""

from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.core.logging import log_event
from app.core.runtime_config import get_effective_config
from app.core.storage import Storage
from app.db import models as db_models
from app.domains.ai_models.models import AiModelConfig
from app.domains.quotas.service import QuotaService
from app.domains.rendering.aigc_metadata import inject_aigc_metadata
from app.domains.rendering.image_validation import (
    OutputImageValidationError,
    resolve_output_target_size_from_bytes,
    validate_output_image,
)
from app.domains.rendering.prompt import build_direct_render_prompt
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from app.integrations.ai_render.base import (
    AiRenderAdapter,
    AiRenderControlMap,
    AiRenderError,
    AiRenderRequest,
    AiRenderTimeoutError,
)
from app.integrations.ai_render.factory import (
    RendererConfigError,
    build_ai_renderer_from_model,
)


class DirectRenderPipeline:
    def __init__(
        self,
        db_session: Session,
        storage: Storage,
        *,
        adapter_override: AiRenderAdapter | None = None,
    ) -> None:
        self.db_session = db_session
        self.storage = storage
        self.adapter_override = adapter_override

    def run(self, job_id: str) -> str:
        """执行单个直通渲染任务；返回最终状态字符串。"""
        now = datetime.now(UTC)

        # 1. CAS: QUEUED -> RENDERING，防止与超时回收或重复投递竞争
        claim = self.db_session.execute(
            update(db_models.RenderJob)
            .where(
                db_models.RenderJob.id == job_id,
                db_models.RenderJob.status == RenderJobStatus.QUEUED.value,
            )
            .values(status=RenderJobStatus.RENDERING.value, updated_at=now)
        )
        if claim.rowcount != 1:
            self.db_session.rollback()
            return "SKIPPED"

        self.db_session.execute(
            update(db_models.RenderScene)
            .where(db_models.RenderScene.render_job_id == job_id)
            .values(status=RenderSceneStatus.RENDERING.value, updated_at=now)
        )
        self.db_session.commit()

        job = self.db_session.scalar(
            select(db_models.RenderJob)
            .options(
                selectinload(db_models.RenderJob.style_template),
                selectinload(db_models.RenderJob.scenes),
            )
            .where(db_models.RenderJob.id == job_id)
        )
        if job is None or not job.scenes:
            return "SKIPPED"

        scene = job.scenes[0]
        cfg = get_effective_config(self.db_session, tenant_id=job.tenant_id)
        attempt_id = str(uuid4())
        started_at = datetime.now(UTC)
        t0 = time.monotonic()

        # 2. 解析模型并加载输入图（纯内存读取，0 软光栅、0 公网回读）
        try:
            model_entity, adapter = self._resolve_adapter(job)
            input_maps, is_refinement = self._load_input_images(
                job, cfg.render_style_reference_mode
            )
            style_name = job.style_template.name if job.style_template else "现代简约"
            style_prompt_cfg = (
                job.style_template.prompt_config if job.style_template else None
            )
            rendered_prompt = build_direct_render_prompt(
                room_label=job.room_label or scene.room_type,
                style_name=style_name,
                style_prompt_config=style_prompt_cfg,
                clay_categories=list(job.clay_categories_json or []),
                has_style_ref=any(m.role == "style_ref" for m in input_maps),
                user_prompt=job.user_prompt,
                is_refinement=is_refinement,
            )
        except Exception as error:
            self._fail_and_refund(
                job=job,
                scene=scene,
                attempt_id=None,
                failure_code="prepare_failed",
                failure_origin="system",
                failure_summary=f"任务准备失败：{error}",
            )
            return RenderJobStatus.FAILED.value

        # 3. 写入 write-ahead RenderAttempt（计费与审计留痕）
        attempt = db_models.RenderAttempt(
            id=attempt_id,
            render_scene_id=scene.id,
            attempt_type="generation",
            attempt_no=1,
            status="RUNNING",
            model_protocol=model_entity.protocol if model_entity else "mock",
            model_name=model_entity.model_id if model_entity else "mock",
            prompt=rendered_prompt.prompt,
            negative_prompt=rendered_prompt.negative_prompt,
            started_at=started_at,
        )
        self.db_session.add(attempt)
        self.db_session.commit()

        # 4. 单跳调用多模态编辑模型（按输入底图/父图方向自动匹配 4:3 1536×1152 或 3:4 1152×1536）
        target_output_size = resolve_output_target_size_from_bytes(
            input_maps[0].inline_bytes if input_maps else None
        )
        try:
            request = AiRenderRequest(
                job_id=job.id,
                scene_id=scene.id,
                room_type=scene.room_type,
                style_code=job.style_template.code if job.style_template else "default",
                prompt=rendered_prompt.prompt,
                negative_prompt=rendered_prompt.negative_prompt,
                control_maps=input_maps,
                requested_output_size=target_output_size,
                on_provider_request_prepared=lambda meta: self._record_prepared(attempt_id, meta),
                on_provider_request_id=lambda req_id: self._record_provider_id(attempt_id, req_id),
            )
            result = adapter.render_scene(request)
            if not result.image_bytes:
                raise AiRenderError("供应商未返回有效图片字节")

            expected_output_size = (
                None
                if model_entity and model_entity.protocol in {"openai_images", "gemini_image"}
                else target_output_size
            )
            actual_w, actual_h = validate_output_image(
                result.image_bytes,
                expected_size=expected_output_size,
                min_variance=cfg.render_blank_image_min_variance,
                max_single_color_ratio=cfg.render_blank_image_max_single_color_ratio,
            )

            asset_id = str(uuid4())
            tagged_bytes = inject_aigc_metadata(
                result.image_bytes,
                mime_type=result.mime_type,
                content_producer=cfg.aigc_content_producer,
                produce_id=job.id,
                content_propagator=cfg.aigc_content_propagator,
                propagate_id=asset_id,
            )
            ext = "png" if "png" in result.mime_type.lower() else "jpg"
            object_path = f"renders/{job.tenant_id}/{job.id}/{asset_id}.{ext}"
            self.storage.put_bytes(object_path, result.mime_type, tagged_bytes)
            content_hash = hashlib.sha256(tagged_bytes).hexdigest()

        except (
            AiRenderTimeoutError,
            AiRenderError,
            OutputImageValidationError,
            RendererConfigError,
        ) as error:
            failure_code = (
                "provider_timeout"
                if isinstance(error, AiRenderTimeoutError)
                else error.code
                if isinstance(error, OutputImageValidationError)
                else "provider_failed"
            )
            log_event(
                "render.pipeline.provider_failed",
                job_id=job.id,
                attempt_id=attempt_id,
                model_protocol=model_entity.protocol if model_entity else "mock",
                failure_code=failure_code,
                error=str(error),
            )
            self._fail_and_refund(
                job=job,
                scene=scene,
                attempt_id=attempt_id,
                failure_code=failure_code,
                failure_origin="provider",
                failure_summary="效果图生成失败，已自动退还本次额度",
                duration_ms=int((time.monotonic() - t0) * 1000),
            )
            return RenderJobStatus.FAILED.value
        except Exception as error:
            log_event("render.pipeline.unexpected_error", job_id=job.id, error=str(error))
            self._fail_and_refund(
                job=job,
                scene=scene,
                attempt_id=attempt_id,
                failure_code="system_error",
                failure_origin="system",
                failure_summary="效果图生成异常，已自动退还本次额度",
                duration_ms=int((time.monotonic() - t0) * 1000),
            )
            return RenderJobStatus.FAILED.value

        # 5. CAS 终态提交：仅当任务仍为 RENDERING 时写回 SUCCEEDED；若已超时则丢弃迟到结果！
        finished_at = datetime.now(UTC)
        duration_ms = int((time.monotonic() - t0) * 1000)
        cas = self.db_session.execute(
            update(db_models.RenderJob)
            .where(
                db_models.RenderJob.id == job.id,
                db_models.RenderJob.status == RenderJobStatus.RENDERING.value,
            )
            .values(status=RenderJobStatus.SUCCEEDED.value, updated_at=finished_at)
        )
        if cas.rowcount != 1:
            # 任务已被超时任务终止并退额：拒绝覆盖终态，清理迟到对象
            self.db_session.execute(
                update(db_models.RenderAttempt)
                .where(db_models.RenderAttempt.id == attempt_id)
                .values(
                    status="INTERRUPTED",
                    error_code="late_result_discarded",
                    finished_at=finished_at,
                    duration_ms=duration_ms,
                )
            )
            self.db_session.commit()
            self._safe_delete_object(object_path)
            log_event("render.pipeline.late_result_discarded", job_id=job.id)
            return "DISCARDED"

        asset = db_models.RenderAsset(
            id=asset_id,
            render_scene_id=scene.id,
            image_url=object_path,
            object_path=object_path,
            width=actual_w,
            height=actual_h,
            provider_request_id=result.provider_request_id,
            status="selected",
            variant="ai_primary",
            content_hash=content_hash,
            mime_type=result.mime_type,
            provenance_manifest_json={
                "aigc_metadata": True,
                "watermark": False,
                "is_refinement": is_refinement,
                "parent_job_id": job.parent_job_id,
            },
        )
        self.db_session.add(asset)
        self.db_session.execute(
            update(db_models.RenderScene)
            .where(db_models.RenderScene.id == scene.id)
            .values(
                status=RenderSceneStatus.SUCCEEDED.value,
                selected_asset_id=asset_id,
                updated_at=finished_at,
            )
        )
        self.db_session.execute(
            update(db_models.RenderAttempt)
            .where(db_models.RenderAttempt.id == attempt_id)
            .values(
                status="SUCCEEDED",
                provider_request_id=result.provider_request_id,
                usage_json=result.usage_json,
                seed=result.seed,
                asset_id=asset_id,
                finished_at=finished_at,
                duration_ms=duration_ms,
            )
        )
        self.db_session.commit()
        return RenderJobStatus.SUCCEEDED.value

    def _resolve_adapter(
        self, job: db_models.RenderJob
    ) -> tuple[AiModelConfig | None, AiRenderAdapter]:
        if self.adapter_override is not None:
            return None, self.adapter_override
        snap = job.renderer_config_snapshot_json or {}
        model_id = snap.get("model_id")
        entity = self.db_session.get(AiModelConfig, model_id) if model_id else None
        if entity is None:
            entity = self.db_session.scalar(
                select(AiModelConfig)
                .where(AiModelConfig.tenant_id == job.tenant_id)
                .order_by(AiModelConfig.is_default.desc(), AiModelConfig.updated_at.desc())
            )
        if entity is None:
            raise RendererConfigError("未找到可用的 AI 渲染模型配置")
        return entity, build_ai_renderer_from_model(entity)

    def _read_storage_bytes(self, object_path: str) -> bytes:
        download = self.storage.open_object(object_path)
        try:
            return download.body.read()
        finally:
            close_fn = getattr(download.body, "close", None)
            if callable(close_fn):
                close_fn()

    def _load_input_images(
        self, job: db_models.RenderJob, style_ref_mode: str
    ) -> tuple[list[AiRenderControlMap], bool]:
        maps: list[AiRenderControlMap] = []
        is_refinement = bool(job.parent_job_id)

        if is_refinement:
            parent = self.db_session.scalar(
                select(db_models.RenderJob)
                .options(
                    selectinload(db_models.RenderJob.scenes).selectinload(
                        db_models.RenderScene.assets
                    )
                )
                .where(db_models.RenderJob.id == job.parent_job_id)
            )
            if parent is None or not parent.scenes or not parent.scenes[0].assets:
                raise AiRenderError("父任务效果图缺失，无法执行微调")
            parent_asset = parent.scenes[0].assets[0]
            obj_path = parent_asset.object_path or parent_asset.image_url
            raw_bytes = self._read_storage_bytes(obj_path)
            mime = parent_asset.mime_type or "image/jpeg"
            maps.append(
                AiRenderControlMap(
                    name="parent_result",
                    url=self.storage.signed_url(obj_path, 600),
                    content_type=mime,
                    size_bytes=len(raw_bytes),
                    role="parent_result",
                    object_path=obj_path,
                    inline_bytes=raw_bytes,
                )
            )
        else:
            if not job.base_image_object_path:
                raise AiRenderError("缺少 3D 透视底图对象路径")
            raw_bytes = self._read_storage_bytes(job.base_image_object_path)
            maps.append(
                AiRenderControlMap(
                    name="base.jpg",
                    url=self.storage.signed_url(job.base_image_object_path, 600),
                    content_type="image/jpeg",
                    size_bytes=len(raw_bytes),
                    role="base_image",
                    object_path=job.base_image_object_path,
                    inline_bytes=raw_bytes,
                )
            )

        # 可选风格参考图（优先取已发布风格参考资产或封面，仅在存在时作为图 2 附带）
        style_ref_path: str | None = None
        if job.style_template is not None:
            for ref in job.style_template.style_reference_assets or []:
                if getattr(ref, "object_path", None):
                    style_ref_path = ref.object_path
                    break
            if not style_ref_path and job.style_template.active_cover_asset is not None:
                style_ref_path = job.style_template.active_cover_asset.object_path
        if style_ref_path and not style_ref_path.startswith(("http://", "https://")):
            try:
                ref_bytes = self._read_storage_bytes(style_ref_path)
                ref_mime = "image/png" if style_ref_path.lower().endswith(".png") else "image/jpeg"
                maps.append(
                    AiRenderControlMap(
                        name="style_ref",
                        url=self.storage.signed_url(style_ref_path, 600),
                        content_type=ref_mime,
                        size_bytes=len(ref_bytes),
                        role="style_ref",
                        object_path=style_ref_path,
                        inline_bytes=ref_bytes,
                    )
                )
            except Exception:
                if style_ref_mode == "required":
                    raise AiRenderError("风格参考图读取失败") from None
        elif style_ref_mode == "required" and not style_ref_path:
            raise AiRenderError("当前配置要求必须提供风格参考图")

        return maps, is_refinement

    def _record_prepared(self, attempt_id: str, meta: dict) -> None:
        self.db_session.execute(
            update(db_models.RenderAttempt)
            .where(db_models.RenderAttempt.id == attempt_id)
            .values(model_params_json=meta.get("parameters"))
        )
        self.db_session.commit()

    def _record_provider_id(self, attempt_id: str, provider_request_id: str) -> None:
        self.db_session.execute(
            update(db_models.RenderAttempt)
            .where(db_models.RenderAttempt.id == attempt_id)
            .values(provider_request_id=provider_request_id)
        )
        self.db_session.commit()

    def _fail_and_refund(
        self,
        *,
        job: db_models.RenderJob,
        scene: db_models.RenderScene,
        attempt_id: str | None,
        failure_code: str,
        failure_origin: str,
        failure_summary: str,
        duration_ms: int | None = None,
    ) -> None:
        now = datetime.now(UTC)
        cas = self.db_session.execute(
            update(db_models.RenderJob)
            .where(
                db_models.RenderJob.id == job.id,
                db_models.RenderJob.status == RenderJobStatus.RENDERING.value,
            )
            .values(
                status=RenderJobStatus.FAILED.value,
                failure_code=failure_code,
                failure_origin=failure_origin,
                failure_summary=failure_summary,
                updated_at=now,
            )
        )
        if cas.rowcount != 1:
            self.db_session.rollback()
            return

        self.db_session.execute(
            update(db_models.RenderScene)
            .where(db_models.RenderScene.id == scene.id)
            .values(
                status=RenderSceneStatus.FAILED.value,
                failure_code=failure_code,
                failure_origin=failure_origin,
                failure_reason=failure_summary,
                updated_at=now,
            )
        )
        if attempt_id:
            self.db_session.execute(
                update(db_models.RenderAttempt)
                .where(db_models.RenderAttempt.id == attempt_id)
                .values(
                    status="FAILED",
                    error_code=failure_code,
                    finished_at=now,
                    duration_ms=duration_ms,
                )
            )

        cfg = get_effective_config(self.db_session, tenant_id=job.tenant_id)
        QuotaService(self.db_session, daily_limit=cfg.daily_free_quota).refund_in_transaction(
            job.user_id,
            job.id,
            reason=f"{failure_origin}_failure_auto_refund",
        )
        self.db_session.commit()

    def _safe_delete_object(self, object_path: str) -> None:
        delete_fn = getattr(self.storage, "delete_object", None)
        if callable(delete_fn):
            try:
                delete_fn(object_path)
            except Exception:
                pass
