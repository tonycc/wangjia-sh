"""ROLLOUT-001：PBR 作为正式结果链时的场景状态与 AI 回退编排。"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import update
from sqlalchemy.orm import Session, selectinload

from app.core.logging import log_event
from app.db import models as db_models
from app.domains.rendering.pbr_pipeline import PbrRenderPipelineError
from app.domains.rendering.routing import is_recoverable_pbr_failure
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from app.domains.rendering.state_machine import ensure_render_job_transition_allowed

PbrSceneRunner = Callable[[str, str], db_models.RenderAsset | None]


class PbrPrimaryRenderPipeline:
    """执行冻结为 PBR 的 job；返回是否有场景需要交给旧 AI 回退。

    PBR 成功资产从 candidate 原子提升为 selected。可恢复失败只释放当前 scene
    claim 并恢复为 PENDING，随后由已有 AI ``RenderPipeline`` 消费；不可恢复的
    一致性错误直接保留为 FAILED，绝不掩盖成另一条结果链。
    """

    def __init__(
        self,
        *,
        db_session: Session,
        run_pbr_scene: PbrSceneRunner,
        scene_lease_seconds: int,
    ) -> None:
        self.db_session = db_session
        self.run_pbr_scene = run_pbr_scene
        self.scene_lease_seconds = scene_lease_seconds

    def run(self, job_id: str) -> bool:
        job = self.db_session.get(
            db_models.RenderJob,
            job_id,
            options=(selectinload(db_models.RenderJob.scenes),),
        )
        if job is None:
            raise ValueError(f"render job {job_id} not found")
        if RenderJobStatus(job.status) in {
            RenderJobStatus.SUCCEEDED,
            RenderJobStatus.FAILED,
            RenderJobStatus.EXPIRED,
        }:
            return False

        self._advance_to_rendering(job)
        self.db_session.commit()
        requires_ai_fallback = False

        for scene in sorted(job.scenes, key=lambda item: item.room_type):
            if scene.status == RenderSceneStatus.SUCCEEDED.value:
                continue
            token = str(uuid4())
            if not self._claim_scene(scene, token):
                continue
            try:
                asset = self.run_pbr_scene(scene.id, token)
                if asset is None:
                    raise PbrRenderPipelineError("pbr_pipeline_disabled", "PBR disabled")
                self._promote_pbr_asset(scene, token, asset)
            except PbrRenderPipelineError as error:
                if is_recoverable_pbr_failure(error.code):
                    if self._release_for_ai_fallback(scene, token):
                        requires_ai_fallback = True
                        log_event(
                            "rollout.pbr.fallback_to_ai",
                            render_job_id=job.id,
                            render_scene_id=scene.id,
                            error_code=error.code,
                        )
                    continue
                self._finalize_failed(scene, token, error.code, str(error))
                continue

        if requires_ai_fallback:
            # 保持 job=RENDERING；既有 AI pipeline 只认领恢复为 PENDING 的场景，并负责汇总。
            return True
        self._summarize_job(job)
        self.db_session.commit()
        return False

    def _advance_to_rendering(self, job: db_models.RenderJob) -> None:
        transitions = {
            RenderJobStatus.CREATED: RenderJobStatus.PLAN_RESOLVED,
            RenderJobStatus.PLAN_RESOLVED: RenderJobStatus.STRUCTURE_READY,
            RenderJobStatus.STRUCTURE_READY: RenderJobStatus.QUEUED,
            RenderJobStatus.QUEUED: RenderJobStatus.RENDERING,
        }
        current = RenderJobStatus(job.status)
        while current in transitions:
            target = transitions[current]
            ensure_render_job_transition_allowed(current, target)
            job.status = target.value
            current = target

    def _claim_scene(self, scene: db_models.RenderScene, token: str) -> bool:
        now = datetime.now(UTC)
        result = self.db_session.execute(
            update(db_models.RenderScene)
            .where(
                db_models.RenderScene.id == scene.id,
                db_models.RenderScene.status == RenderSceneStatus.PENDING.value,
            )
            .values(
                status=RenderSceneStatus.RENDERING.value,
                claim_token=token,
                claimed_at=now,
                heartbeat_at=now,
                lease_expires_at=now + timedelta(seconds=self.scene_lease_seconds),
            )
        )
        if result.rowcount != 1:
            self.db_session.rollback()
            return False
        scene.render_job.updated_at = now
        self.db_session.commit()
        return True

    def _promote_pbr_asset(
        self,
        scene: db_models.RenderScene,
        token: str,
        asset: db_models.RenderAsset,
    ) -> None:
        scene_result = self.db_session.execute(
            update(db_models.RenderScene)
            .where(
                db_models.RenderScene.id == scene.id,
                db_models.RenderScene.claim_token == token,
                db_models.RenderScene.status == RenderSceneStatus.RENDERING.value,
            )
            .values(
                status=RenderSceneStatus.SUCCEEDED.value,
                selected_asset_id=asset.id,
                failure_reason=None,
                failure_code=None,
                failure_origin=None,
                claim_token=None,
                claimed_at=None,
                heartbeat_at=None,
                lease_expires_at=None,
            )
        )
        if scene_result.rowcount != 1:
            self.db_session.rollback()
            log_event("rollout.pbr.promote_fenced_out", render_scene_id=scene.id)
            return
        asset_result = self.db_session.execute(
            update(db_models.RenderAsset)
            .where(
                db_models.RenderAsset.id == asset.id,
                db_models.RenderAsset.render_scene_id == scene.id,
                db_models.RenderAsset.status == "candidate",
                db_models.RenderAsset.variant == "pbr_base",
            )
            .values(status="selected")
        )
        if asset_result.rowcount != 1:
            self.db_session.rollback()
            raise PbrRenderPipelineError(
                "pbr_asset_not_promotable", f"asset {asset.id} is not a PBR candidate"
            )
        self.db_session.commit()

    def _release_for_ai_fallback(self, scene: db_models.RenderScene, token: str) -> bool:
        result = self.db_session.execute(
            update(db_models.RenderScene)
            .where(
                db_models.RenderScene.id == scene.id,
                db_models.RenderScene.claim_token == token,
                db_models.RenderScene.status == RenderSceneStatus.RENDERING.value,
            )
            .values(
                status=RenderSceneStatus.PENDING.value,
                claim_token=None,
                claimed_at=None,
                heartbeat_at=None,
                lease_expires_at=None,
            )
        )
        if result.rowcount != 1:
            self.db_session.rollback()
            return False
        self.db_session.commit()
        return True

    def _finalize_failed(
        self,
        scene: db_models.RenderScene,
        token: str,
        code: str,
        reason: str,
    ) -> None:
        result = self.db_session.execute(
            update(db_models.RenderScene)
            .where(
                db_models.RenderScene.id == scene.id,
                db_models.RenderScene.claim_token == token,
            )
            .values(
                status=RenderSceneStatus.FAILED.value,
                failure_reason=reason,
                failure_code=code,
                failure_origin="system",
                claim_token=None,
                claimed_at=None,
                heartbeat_at=None,
                lease_expires_at=None,
            )
        )
        if result.rowcount == 0:
            self.db_session.rollback()
            return
        self.db_session.commit()

    def _summarize_job(self, job: db_models.RenderJob) -> None:
        self.db_session.refresh(job)
        if job.status == RenderJobStatus.EXPIRED.value:
            return
        scenes = list(job.scenes)
        success_count = sum(
            scene.status == RenderSceneStatus.SUCCEEDED.value for scene in scenes
        )
        failed_count = sum(scene.status == RenderSceneStatus.FAILED.value for scene in scenes)
        current = RenderJobStatus(job.status)
        if failed_count == 0:
            target = RenderJobStatus.SUCCEEDED
            summary = None
        elif success_count == 0:
            target = RenderJobStatus.FAILED
            summary = f"{failed_count} 个场景渲染失败"
        else:
            target = RenderJobStatus.PARTIAL_READY
            summary = f"{failed_count} 个场景渲染失败"
        if current != target:
            ensure_render_job_transition_allowed(current, target)
            job.status = target.value
        job.failure_summary = summary
