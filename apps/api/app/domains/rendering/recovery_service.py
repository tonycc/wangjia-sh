"""阶段 C 恢复决策的 insert-only 持久化服务。"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import models as db_models
from app.domains.rendering.recovery_contracts import RecoveryDecisionV1


class RecoveryDecisionError(RuntimeError):
    """恢复决策不满足审计归属或幂等不变量。"""


class RecoveryDecisionService:
    """只提供创建/查询；决策事实禁止 update。"""

    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def save(
        self,
        decision: RecoveryDecisionV1,
        *,
        policy_hash: str,
        tenant_id: str,
        render_scene_id: str,
        source_asset_id: str,
        report_ids: Iterable[str],
        provenance_json: dict,
    ) -> db_models.RenderRecoveryDecision:
        report_ids = tuple(report_ids)
        existing = self._find(
            tenant_id, render_scene_id, decision.mode, policy_hash, decision.decision_hash
        )
        if existing is not None:
            return existing
        self._verify_ownership(tenant_id, render_scene_id, source_asset_id, report_ids)
        row = db_models.RenderRecoveryDecision(
            id=str(uuid4()), tenant_id=tenant_id, render_scene_id=render_scene_id,
            source_asset_id=source_asset_id, mode=decision.mode,
            policy_version=decision.policy_version, policy_hash=policy_hash,
            decision_hash=decision.decision_hash, action=decision.action,
            reason_code=decision.reason_code, decision_json=decision.canonical_document(),
            provenance_json=dict(provenance_json),
        )
        self.db_session.add(row)
        self.db_session.flush()
        for report_id in sorted(set(report_ids)):
            self.db_session.add(db_models.RenderRecoveryDecisionReport(
                id=str(uuid4()), render_recovery_decision_id=row.id,
                render_quality_report_id=report_id,
            ))
        try:
            self.db_session.flush()
        except IntegrityError:
            self.db_session.rollback()
            existing = self._find(
                tenant_id, render_scene_id, decision.mode, policy_hash, decision.decision_hash
            )
            if existing is None:
                raise
            return existing
        return row

    def _find(self, tenant_id: str, scene_id: str, mode: str, policy_hash: str, decision_hash: str):
        return self.db_session.scalar(select(db_models.RenderRecoveryDecision).where(
            db_models.RenderRecoveryDecision.tenant_id == tenant_id,
            db_models.RenderRecoveryDecision.render_scene_id == scene_id,
            db_models.RenderRecoveryDecision.mode == mode,
            db_models.RenderRecoveryDecision.policy_hash == policy_hash,
            db_models.RenderRecoveryDecision.decision_hash == decision_hash,
        ))

    def _verify_ownership(
        self, tenant_id: str, scene_id: str, asset_id: str, report_ids: tuple[str, ...]
    ) -> None:
        asset = self.db_session.get(db_models.RenderAsset, asset_id)
        scene = self.db_session.get(db_models.RenderScene, scene_id)
        if (
            asset is None
            or scene is None
            or asset.render_scene_id != scene_id
            or scene.render_job.tenant_id != tenant_id
        ):
            raise RecoveryDecisionError("恢复决策的 tenant/scene/source asset 归属链无效")
        if report_ids:
            reports = list(self.db_session.scalars(select(db_models.RenderQualityReport).where(
                db_models.RenderQualityReport.id.in_(report_ids),
                db_models.RenderQualityReport.tenant_id == tenant_id,
                db_models.RenderQualityReport.render_scene_id == scene_id,
                db_models.RenderQualityReport.render_asset_id == asset_id,
            )))
            if len(reports) != len(set(report_ids)):
                raise RecoveryDecisionError("恢复决策引用了不属于源候选的质量报告")
