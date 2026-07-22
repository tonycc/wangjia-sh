"""SHADOW-001 步骤 4：乱序两臂证据归集。

正式 AI 与影子 PBR 没有共同的完成时钟。本模块只从权威 attempt/asset/质量报告
读取证据，允许反复执行；case 仅在两臂均为终态后进入最终状态。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.storage import Storage
from app.db import models as db_models
from app.domains.rendering.pbr_pipeline import (
    PBR_ATTEMPT_TYPE,
    QUALITY_CHECK_ATTEMPT_TYPE,
)
from app.domains.rendering.pbr_quality import PbrQualityReportV1
from app.domains.shadow.schemas import (
    AI_LEGACY_ATTEMPT_TYPES,
    ShadowCaseStatus,
    ShadowTerminalReason,
)
from app.domains.shadow.service import (
    ShadowEvaluationService,
    ShadowInputValidationError,
)

_TERMINAL_ATTEMPT_STATUSES = frozenset({"SUCCEEDED", "FAILED", "INTERRUPTED"})


@dataclass(frozen=True)
class ReconciliationResult:
    case_id: str
    ai_recorded: bool
    pbr_recorded: bool
    status: str


class ShadowEvidenceReconciler:
    """从正式只读证据归集一个 shadow case；重复调用必须收敛。"""

    def __init__(self, db: Session, storage: Storage) -> None:
        self.db = db
        self.storage = storage
        self.service = ShadowEvaluationService(db)

    def reconcile_case(
        self,
        case_id: str,
        *,
        pbr_asset_id: str | None = None,
        pbr_failure_code: str | None = None,
    ) -> ReconciliationResult:
        case = self.db.get(db_models.ShadowEvaluationCase, case_id)
        if case is None:
            raise ShadowInputValidationError(f"shadow case {case_id} not found")
        if case.status in {
            ShadowCaseStatus.COMPLETE.value,
            ShadowCaseStatus.FAILED_SHADOW.value,
            ShadowCaseStatus.INELIGIBLE.value,
            ShadowCaseStatus.CANCELLED.value,
        }:
            return ReconciliationResult(case.id, False, False, case.status)

        ai_recorded = self._record_ai_if_ready(case)
        case = self._fresh(case.id)
        pbr_recorded = self._record_pbr_if_ready(
            case, pbr_asset_id=pbr_asset_id, pbr_failure_code=pbr_failure_code
        )
        case = self._fresh(case.id)
        self._finalize_if_both_terminal(case, pbr_failure_code=pbr_failure_code)
        case = self._fresh(case.id)
        return ReconciliationResult(case.id, ai_recorded, pbr_recorded, case.status)

    def _fresh(self, case_id: str) -> db_models.ShadowEvaluationCase:
        case = self.db.get(db_models.ShadowEvaluationCase, case_id)
        if case is None:
            raise ShadowInputValidationError(f"shadow case {case_id} not found")
        self.db.refresh(case)
        return case

    def _record_ai_if_ready(self, case: db_models.ShadowEvaluationCase) -> bool:
        if case.ai_success is not None:
            return False
        attempt = self._select_ai_attempt(case)
        if attempt is None:
            return False
        self.service.record_ai_evidence(
            case,
            attempt_id=attempt.id,
            evidence={"source": "reconciliation", "attempt_status": attempt.status},
        )
        return True

    def _select_ai_attempt(
        self, case: db_models.ShadowEvaluationCase
    ) -> db_models.RenderAttempt | None:
        scene = self.db.get(db_models.RenderScene, case.render_scene_id)
        if scene is None:
            raise ShadowInputValidationError(f"render scene {case.render_scene_id} missing")
        attempts = list(
            self.db.scalars(
                select(db_models.RenderAttempt).where(
                    db_models.RenderAttempt.render_scene_id == case.render_scene_id,
                    db_models.RenderAttempt.attempt_type.in_(AI_LEGACY_ATTEMPT_TYPES),
                    db_models.RenderAttempt.status.in_(_TERMINAL_ATTEMPT_STATUSES),
                )
            )
        )
        if not attempts:
            return None
        # selected asset 是正式链最终选择，优先由产出它的 attempt 作为旧臂；没有
        # selected 时按完成时间/attempt_no/id 取最后一个终态执行，而不是挑图评分。
        if scene.selected_asset_id:
            selected = [a for a in attempts if a.asset_id == scene.selected_asset_id]
            if selected:
                attempts = selected
        return max(
            attempts,
            key=lambda a: (
                a.finished_at or a.created_at,
                a.attempt_no,
                a.id,
            ),
        )

    def _record_pbr_if_ready(
        self,
        case: db_models.ShadowEvaluationCase,
        *,
        pbr_asset_id: str | None,
        pbr_failure_code: str | None,
    ) -> bool:
        if case.pbr_success is not None:
            return False
        asset_id = pbr_asset_id or self._select_success_pbr_asset_id(case)
        if asset_id is not None:
            render_attempt, quality_attempt = self._success_pbr_attempts(case, asset_id)
            if render_attempt is not None and quality_attempt is not None:
                report = self._load_quality_report(case, asset_id)
                self.service.record_pbr_evidence(
                    case,
                    render_attempt_id=render_attempt.id,
                    quality_attempt_id=quality_attempt.id,
                    asset_id=asset_id,
                    quality_report=report,
                    evidence={"source": "reconciliation", "asset_id": asset_id},
                )
                return True

        failure = self._latest_pbr_failure(case)
        if failure is None and pbr_failure_code is None:
            return False
        render_attempt, quality_attempt = failure or (None, None)
        if render_attempt is None and quality_attempt is None:
            # Worker reported failure before a write-ahead attempt was persisted. Keep the
            # case pending rather than fabricate a terminal result; compensation can retry.
            return False
        reason = self._reason_from_pbr_code(pbr_failure_code, quality_attempt)
        self.service.record_pbr_failure_evidence(
            case,
            terminal_reason=reason.value,
            render_attempt_id=render_attempt.id if render_attempt else None,
            quality_attempt_id=quality_attempt.id if quality_attempt else None,
            quality_report=(
                self._load_quality_report_for_attempt(case, quality_attempt)
                if quality_attempt is not None and quality_attempt.output_manifest_hash
                else None
            ),
            evidence={"source": "reconciliation", "failure_code": pbr_failure_code},
        )
        return True

    def _select_success_pbr_asset_id(self, case: db_models.ShadowEvaluationCase) -> str | None:
        attempts = self.db.scalars(
            select(db_models.RenderAttempt)
            .where(
                db_models.RenderAttempt.render_scene_id == case.render_scene_id,
                db_models.RenderAttempt.attempt_type == PBR_ATTEMPT_TYPE,
                db_models.RenderAttempt.status == "SUCCEEDED",
                db_models.RenderAttempt.asset_id.is_not(None),
            )
            .order_by(
                db_models.RenderAttempt.finished_at.desc(),
                db_models.RenderAttempt.attempt_no.desc(),
                db_models.RenderAttempt.id.desc(),
            )
        ).first()
        return attempts.asset_id if attempts is not None else None

    def _success_pbr_attempts(
        self, case: db_models.ShadowEvaluationCase, asset_id: str
    ) -> tuple[db_models.RenderAttempt | None, db_models.RenderAttempt | None]:
        render_attempt = self.db.scalars(
            select(db_models.RenderAttempt)
            .where(
                db_models.RenderAttempt.render_scene_id == case.render_scene_id,
                db_models.RenderAttempt.attempt_type == PBR_ATTEMPT_TYPE,
                db_models.RenderAttempt.asset_id == asset_id,
                db_models.RenderAttempt.status == "SUCCEEDED",
            )
            .order_by(db_models.RenderAttempt.finished_at.desc(), db_models.RenderAttempt.id.desc())
        ).first()
        quality_attempt = self.db.scalars(
            select(db_models.RenderAttempt)
            .where(
                db_models.RenderAttempt.render_scene_id == case.render_scene_id,
                db_models.RenderAttempt.attempt_type == QUALITY_CHECK_ATTEMPT_TYPE,
                db_models.RenderAttempt.asset_id == asset_id,
                db_models.RenderAttempt.status == "SUCCEEDED",
            )
            .order_by(db_models.RenderAttempt.finished_at.desc(), db_models.RenderAttempt.id.desc())
        ).first()
        return render_attempt, quality_attempt

    def _latest_pbr_failure(
        self, case: db_models.ShadowEvaluationCase
    ) -> tuple[db_models.RenderAttempt | None, db_models.RenderAttempt | None] | None:
        attempts = list(
            self.db.scalars(
                select(db_models.RenderAttempt).where(
                    db_models.RenderAttempt.render_scene_id == case.render_scene_id,
                    db_models.RenderAttempt.attempt_type.in_(
                        (PBR_ATTEMPT_TYPE, QUALITY_CHECK_ATTEMPT_TYPE)
                    ),
                    db_models.RenderAttempt.status.in_(("FAILED", "INTERRUPTED")),
                )
            )
        )
        if not attempts:
            return None
        latest = max(
            attempts,
            key=lambda a: (a.finished_at or a.created_at, a.attempt_no, a.id),
        )
        if latest.attempt_type == PBR_ATTEMPT_TYPE:
            return latest, None
        return None, latest

    def _load_quality_report(
        self, case: db_models.ShadowEvaluationCase, asset_id: str
    ) -> PbrQualityReportV1:
        asset = self.db.get(db_models.RenderAsset, asset_id)
        if asset is None or asset.render_scene_id != case.render_scene_id:
            raise ShadowInputValidationError(f"PBR asset {asset_id} missing or mismatched")
        path = (asset.provenance_manifest_json or {}).get("quality_report_object_path")
        if not isinstance(path, str) or not path:
            raise ShadowInputValidationError("PBR asset missing quality report object path")
        return self._read_quality_report(path)

    def _load_quality_report_for_attempt(
        self, case: db_models.ShadowEvaluationCase, attempt: db_models.RenderAttempt
    ) -> PbrQualityReportV1 | None:
        if not attempt.output_manifest_hash:
            return None
        assets = self.db.scalars(
            select(db_models.RenderAsset).where(
                db_models.RenderAsset.render_scene_id == case.render_scene_id
            )
        )
        for asset in assets:
            path = (asset.provenance_manifest_json or {}).get("quality_report_object_path")
            if isinstance(path, str) and path:
                report = self._read_quality_report(path)
                if report.content_hash() == attempt.output_manifest_hash:
                    return report
        return None

    def _read_quality_report(self, path: str) -> PbrQualityReportV1:
        download = self.storage.open_object(path)
        body: Any = download.body
        data = body.read() if hasattr(body, "read") else body
        if not isinstance(data, bytes):
            data = bytes(data)
        if download.content_length is not None and download.content_length != len(data):
            raise ShadowInputValidationError("quality report content length mismatch")
        return PbrQualityReportV1.model_validate_json(data)

    @staticmethod
    def _reason_from_pbr_code(
        code: str | None, quality_attempt: db_models.RenderAttempt | None
    ) -> ShadowTerminalReason:
        if code in {"pre_render_gate_failed", "quality_gate_failed"}:
            return ShadowTerminalReason.QUALITY_GATE_FAILED
        if code and code.startswith("storage_"):
            return ShadowTerminalReason.STORAGE_FAILED
        if quality_attempt is not None and quality_attempt.error_code:
            if "quality" in quality_attempt.error_code:
                return ShadowTerminalReason.QUALITY_GATE_FAILED
        return ShadowTerminalReason.PBR_RENDER_FAILED

    def _finalize_if_both_terminal(
        self, case: db_models.ShadowEvaluationCase, *, pbr_failure_code: str | None
    ) -> None:
        if case.ai_success is None or case.pbr_success is None:
            return
        if case.ai_success and case.pbr_success:
            self.service.transition_case(case, ShadowCaseStatus.COMPLETE)
            return
        if not case.pbr_success:
            stored_reason = (case.pbr_evidence_json or {}).get("terminal_reason")
            try:
                reason = ShadowTerminalReason(stored_reason)
            except (TypeError, ValueError):
                reason = self._reason_from_pbr_code(pbr_failure_code, None)
        else:
            reason = ShadowTerminalReason.AI_LEGACY_FAILED
        self.service.transition_case(
            case,
            ShadowCaseStatus.FAILED_SHADOW,
            terminal_reason=reason.value,
        )
