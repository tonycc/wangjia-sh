"""SHADOW-001 insert-only 影子评测审计服务。

职责（步骤 2 范围）：
- 创建评测 run：config 必须完全冻结（租户/样本窗/版本集合），活动 run 唯一性由
  partial unique index 在数据库层保证；
- 幂等创建配对 case：创建时从权威 ``RenderScene``/``SceneSpecSnapshot`` 推导并校验
  tenant、scene↔snapshot 绑定与 content_hash（同源与租户隔离，§2.1）；
- 两臂审计指标（success/duration/cost）一律从权威 ``RenderAttempt``/``RenderAsset``
  推导，绝不接受调用方提供的可伪造值（#3）；
- 状态迁移与证据写入以 ``SELECT ... FOR UPDATE`` 行锁覆盖，封存后 insert-only；
- ``SEALED`` 只能经 ``seal_run`` 进入；封存要求可复算 report、结构化盲评证据与
  决策一致性，GO 还要求足量 COMPLETE case（#2/#6）。

本服务只写影子表，绝不触碰正式 AI 主链、配额、selected 资产、任务状态和通知。
eligibility 发现、PBR 影子调度、终态归集与 canonical report 见后续步骤。
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from string import hexdigits
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.storage import Storage
from app.db import models as db_models
from app.domains.rendering.pbr_quality import PbrQualityReportV1
from app.domains.shadow.aggregation import (
    build_canonical_report,
    compute_run_decision,
    load_run_cases,
    report_object_path_for,
)
from app.domains.shadow.schemas import (
    AI_LEGACY_ASSET_VARIANTS,
    AI_LEGACY_ATTEMPT_TYPES,
    CASE_TERMINAL_STATUSES,
    PBR_BASE_VARIANT,
    PBR_QUALITY_ATTEMPT_TYPE,
    PBR_RENDER_ATTEMPT_TYPE,
    ShadowCaseStatus,
    ShadowEvaluationConfigV1,
    ShadowRunStatus,
    ShadowTerminalReason,
    can_transition_case,
    can_transition_run,
    case_idempotency_key,
    shadow_config_hash,
)
from app.integrations.scene_renderer.canonical import sha256_hex

# 活动 run：未封存、未取消。封存/取消后可用新 config（新 hash）新建 run。
_ACTIVE_RUN_STATUSES: tuple[str, ...] = (
    ShadowRunStatus.DRAFT.value,
    ShadowRunStatus.SAMPLE_FROZEN.value,
    ShadowRunStatus.EVALUATING.value,
)

_CASE_TERMINAL_VALUES: tuple[str, ...] = tuple(s.value for s in CASE_TERMINAL_STATUSES)

# attempt 成功终态：只有 SUCCEEDED 记为成功；FAILED/INTERRUPTED 记为失败。
_ATTEMPT_SUCCEEDED = "SUCCEEDED"
_ATTEMPT_TERMINAL_STATUSES = frozenset({"SUCCEEDED", "FAILED", "INTERRUPTED"})

_BLIND_EVAL_KEYS = frozenset(
    {"rubric_version", "randomization_seed", "sealed", "scorers"}
)
_BLIND_EVAL_SCORER_KEYS = frozenset({"scorer_id", "ai_score", "pbr_score"})


class ShadowRunActiveExistsError(Exception):
    """同一 tenant + config_hash 已存在活动 run。"""


class ShadowRunSealedError(Exception):
    """run 已封存（insert-only），或 run 不在可操作状态。"""


class ShadowCaseTransitionError(Exception):
    """非法 case 状态迁移，或终态迁移缺少必需证据/原因。"""


class ShadowRunTransitionError(Exception):
    """非法 run 状态迁移（含试图绕过 seal_run 直接置 SEALED）。"""


class ShadowRunNotReadyError(Exception):
    """run 封存前置不满足（空 run、非终态 case、盲评/报告/决策不一致或样本不足）。"""


class ShadowInputValidationError(Exception):
    """同源/租户/证据归属/配置冻结校验失败。"""


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _as_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        return None
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not d.is_finite() or d < 0:
        return None
    return d


def _is_sha256_hex(value: str | None) -> bool:
    return bool(
        isinstance(value, str)
        and len(value) == 64
        and all(char in hexdigits for char in value)
    )


def _compute_ai_cost(
    usage_json: dict | None, unit_price_snapshot_json: dict | None
) -> Decimal | None:
    """从正式 attempt 的 usage 与单价快照推导 AI 成本（冻结公式）。

    无法从权威数据可靠计算时返回 None（unknown），绝不接受调用方值（#3/#7）。
    支持两种约定形状：供应商直接回显 ``usage.cost``；或 ``usage.units ×
    price.price_per_unit``。真实供应商形状对齐见后续步骤。
    """
    if not isinstance(usage_json, dict) or not isinstance(unit_price_snapshot_json, dict):
        return None
    direct = _as_decimal(usage_json.get("cost"))
    if direct is not None:
        return direct
    units = _as_decimal(usage_json.get("units"))
    unit_price = _as_decimal(unit_price_snapshot_json.get("price_per_unit"))
    if units is not None and unit_price is not None:
        return units * unit_price
    return None


class ShadowEvaluationService:
    def __init__(self, db: Session, storage: Storage | None = None) -> None:
        self.db = db
        # 封存时写入内容寻址 canonical report；仅 seal_run 强制要求（#1）。
        self.storage = storage

    # ------------------------------------------------------------------
    # Row locking（#5：覆盖插入/更新/封存的原子边界）
    # ------------------------------------------------------------------

    def _lock_run(self, run_id: str) -> db_models.ShadowEvaluationRun | None:
        """以 FOR UPDATE 锁定 run 行并强制刷新，避免 identity-map 旧状态。"""
        return self.db.scalars(
            select(db_models.ShadowEvaluationRun)
            .where(db_models.ShadowEvaluationRun.id == run_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).first()

    def _lock_case(self, case_id: str) -> db_models.ShadowEvaluationCase | None:
        return self.db.scalars(
            select(db_models.ShadowEvaluationCase)
            .where(db_models.ShadowEvaluationCase.id == case_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).first()

    # ------------------------------------------------------------------
    # Run
    # ------------------------------------------------------------------

    def create_run(
        self,
        *,
        tenant_id: str,
        config: ShadowEvaluationConfigV1,
        created_by: str | None = None,
    ) -> db_models.ShadowEvaluationRun:
        # config 必须完全冻结，且 run 的 tenant 在冻结租户集合内（#7）。
        try:
            config.assert_frozen()
        except ValueError as exc:
            raise ShadowInputValidationError(f"config not frozen: {exc}") from None
        if tenant_id not in config.eligibility.tenant_ids:
            raise ShadowInputValidationError(
                f"tenant {tenant_id} not in frozen config tenant_ids"
            )

        config_hash = shadow_config_hash(config)
        # 先查后插只为清晰错误；并发安全由 partial unique index 保证（#6）。
        existing = self.db.scalars(
            select(db_models.ShadowEvaluationRun).where(
                db_models.ShadowEvaluationRun.tenant_id == tenant_id,
                db_models.ShadowEvaluationRun.config_hash == config_hash,
                db_models.ShadowEvaluationRun.status.in_(_ACTIVE_RUN_STATUSES),
            )
        ).first()
        if existing is not None:
            raise ShadowRunActiveExistsError(
                f"active run {existing.id} exists for config_hash {config_hash}"
            )

        # 样本截止时间只来自 config（在 hash 内），不再接受 config 外单独传入（#7）。
        window_end = self._parse_window_end(config.eligibility.sample_window_end)
        run = db_models.ShadowEvaluationRun(
            id=str(uuid4()),
            tenant_id=tenant_id,
            status=ShadowRunStatus.DRAFT.value,
            config_json=config.model_dump(mode="json"),
            config_hash=config_hash,
            created_by=created_by,
            sample_window_end_at=window_end,
        )
        self.db.add(run)
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            raise ShadowRunActiveExistsError(
                f"concurrent active run exists for config_hash {config_hash}"
            ) from None
        self.db.refresh(run)
        return run

    @staticmethod
    def _parse_window_end(value: str | None) -> datetime | None:
        # 调用前 config.assert_frozen() 已保证窗口为合法时区感知 ISO 8601（#5），
        # 此处直接解析；非法值会显式抛出而非静默置 None。
        if not value:
            return None
        return datetime.fromisoformat(value)

    def transition_run(
        self, run: db_models.ShadowEvaluationRun, to_status: ShadowRunStatus
    ) -> db_models.ShadowEvaluationRun:
        # SEALED 只能经 seal_run 进入，禁止绕过封存门槛（#2）。
        if to_status is ShadowRunStatus.SEALED:
            raise ShadowRunTransitionError(
                "cannot transition to SEALED directly; use seal_run()"
            )
        locked = self._lock_run(run.id)
        if locked is None:
            raise ShadowRunTransitionError(f"run {run.id} not found")
        from_status = ShadowRunStatus(locked.status)
        if not can_transition_run(from_status, to_status):
            raise ShadowRunTransitionError(
                f"cannot transition run {run.id} from {locked.status} to {to_status.value}"
            )
        if from_status == to_status:
            return locked  # 幂等自环 no-op
        now = _utcnow()
        if locked.started_at is None and to_status is not ShadowRunStatus.DRAFT:
            locked.started_at = now
        locked.status = to_status.value
        self.db.commit()
        self.db.refresh(locked)
        return locked

    def seal_run(
        self,
        run: db_models.ShadowEvaluationRun,
    ) -> db_models.ShadowEvaluationRun:
        """封存 run 并从 case 原始证据**推导**最终结论（#2/#3/#6）。

        决策、reason 码与 canonical report hash 全部由 ``aggregate_run_metrics`` +
        ``classify_decision`` + ``build_canonical_report`` 从证据复算，调用方不得
        传入（杜绝足量样本配任意 hash 封存为 GO）。封存前置：仅 EVALUATING、隔离
        已验证、非空、全部 case 终态、COMPLETE case 含结构化双臂盲评。SEALED 在
        行锁下原子写入，重复封存被拒绝，决策/报告/时间不可覆盖。
        """
        locked = self._lock_run(run.id)
        if locked is None:
            raise ShadowRunNotReadyError(f"run {run.id} not found")
        if locked.status == ShadowRunStatus.SEALED.value:
            raise ShadowRunSealedError(f"run {run.id} already sealed; cannot re-seal")
        # 仅 EVALUATING → SEALED（#2）：DRAFT/SAMPLE_FROZEN/CANCELLED 不得直接封存。
        if locked.status != ShadowRunStatus.EVALUATING.value:
            raise ShadowRunTransitionError(
                f"run {run.id} must be EVALUATING to seal (status={locked.status})"
            )
        # 隔离与固定夹具回归必须是可审计原始证据（#5）：不仅 verified/通过率，
        # 还要求内容寻址证据 hash 非空（证据本体由编排/CI 步骤产出）。
        if not locked.isolation_verified:
            raise ShadowRunNotReadyError(
                f"run {run.id}: isolation not verified; cannot certify a conclusion"
            )
        if not _is_sha256_hex(locked.isolation_evidence_hash):
            raise ShadowRunNotReadyError(
                f"run {run.id}: isolation evidence hash must be a SHA-256 hex digest"
            )
        if locked.fixture_regression_pass_rate is None:
            raise ShadowRunNotReadyError(
                f"run {run.id}: fixture regression pass rate missing"
            )
        if not _is_sha256_hex(locked.fixture_regression_report_hash):
            raise ShadowRunNotReadyError(
                f"run {run.id}: fixture report hash must be a SHA-256 hex digest"
            )

        config = ShadowEvaluationConfigV1.model_validate(locked.config_json)
        cases = load_run_cases(self.db, locked)
        if not cases:
            raise ShadowRunNotReadyError(f"run {run.id} has no cases")

        nonterminal = [
            c for c in cases if c.status not in _CASE_TERMINAL_VALUES
        ]
        if nonterminal:
            raise ShadowRunNotReadyError(
                f"run {run.id} has {len(nonterminal)} non-terminal case(s)"
            )

        # 盲评结构化校验（#5）：rubric/seed/封存 + 评分人唯一、双臂配对、量程。
        for case in cases:
            if case.status == ShadowCaseStatus.COMPLETE.value:
                self._validate_blind_eval(case.blind_eval_score_json, config)

        # 从证据复算指标与决策（#3），并生成内容寻址 canonical report。
        metrics, decision, reasons = compute_run_decision(self.db, locked, config)
        report, canonical_bytes, report_hash = build_canonical_report(
            run=locked,
            config=config,
            metrics=metrics,
            decision=decision,
            reasons=reasons,
            cases=cases,
        )
        report_object_path = report_object_path_for(locked.config_hash, report_hash)

        # 先原子写入 canonical report 到对象存储并读回校验 hash，再封存（#1）。
        # 存储失败不得 SEALED，保证 report_object_path 必指向可审计对象。
        self._write_and_verify_report(report_object_path, canonical_bytes, report_hash)

        locked.decision = decision.value
        locked.decision_reasons_json = list(reasons)
        locked.report_hash = report_hash
        locked.report_object_path = report_object_path
        locked.summary_json = {
            "metrics": metrics.model_dump(mode="json"),
            "counts": report["counts"],
        }
        locked.status = ShadowRunStatus.SEALED.value
        locked.sealed_at = _utcnow()
        self.db.commit()
        self.db.refresh(locked)
        return locked

    def _write_and_verify_report(
        self, object_path: str, canonical_bytes: bytes, expected_hash: str
    ) -> None:
        """写入 canonical report 并读回校验内容寻址 hash；失败即抛错（不封存）。"""
        if self.storage is None:
            raise ShadowRunNotReadyError(
                "no storage configured; cannot persist canonical report"
            )
        body: Any | None = None
        try:
            self.storage.put_bytes(object_path, "application/json", canonical_bytes)
            downloaded = self.storage.open_object(object_path)
            body = downloaded.body
            if isinstance(body, str):
                written = body.encode("utf-8")
            elif hasattr(body, "read"):
                read = body.read()
                written = read if isinstance(read, bytes) else bytes(read)
            elif hasattr(body, "iter_chunks"):
                written = b"".join(body.iter_chunks())
            elif isinstance(body, (bytes, bytearray)):
                written = bytes(body)
            else:
                written = bytes(body)
            if (
                downloaded.content_length is not None
                and downloaded.content_length != len(written)
            ):
                raise ValueError(
                    f"advertised {downloaded.content_length} bytes, read {len(written)}"
                )
        except Exception as exc:
            raise ShadowRunNotReadyError(
                f"failed to persist canonical report to {object_path}: {exc}"
            ) from exc
        finally:
            close = getattr(body, "close", None)
            if callable(close):
                close()
        if sha256_hex(written) != expected_hash:
            raise ShadowRunNotReadyError(
                f"written report hash mismatch at {object_path}"
            )

    def _validate_blind_eval(
        self, score_json: Any, config: ShadowEvaluationConfigV1
    ) -> None:
        """结构化盲评校验（#5）：可审计的双人盲评原始证据。

        要求：rubric 版本、randomization_seed 与冻结 config 一致；评分已封存
        （sealed=True）；scorers 为 >= min_scorers 的**不同** scorer_id，每个
        scorer 对两臂配对打分且在量程内。仅两个相同数字（无评分人标识）不满足。
        """
        blind = config.blind_eval
        if not isinstance(score_json, dict):
            raise ShadowRunNotReadyError("blind-eval score is not a dict")
        unknown_fields = set(score_json) - _BLIND_EVAL_KEYS
        if unknown_fields:
            raise ShadowRunNotReadyError(
                f"blind-eval contains unsupported fields: {sorted(unknown_fields)}"
            )
        if score_json.get("rubric_version") != blind.rubric_version:
            raise ShadowRunNotReadyError(
                f"blind-eval rubric_version mismatch (got {score_json.get('rubric_version')})"
            )
        if score_json.get("randomization_seed") != blind.randomization_seed:
            raise ShadowRunNotReadyError(
                f"blind-eval randomization_seed mismatch "
                f"(got {score_json.get('randomization_seed')})"
            )
        if score_json.get("sealed") is not True:
            raise ShadowRunNotReadyError("blind-eval scores not sealed")
        scorers = score_json.get("scorers")
        if not isinstance(scorers, list) or len(scorers) < blind.min_scorers:
            raise ShadowRunNotReadyError(
                f"blind-eval requires >= {blind.min_scorers} scorers"
            )
        scorer_ids: set = set()
        for scorer in scorers:
            if not isinstance(scorer, dict):
                raise ShadowRunNotReadyError("blind-eval scorer is not a dict")
            unknown_scorer_fields = set(scorer) - _BLIND_EVAL_SCORER_KEYS
            if unknown_scorer_fields:
                raise ShadowRunNotReadyError(
                    "blind-eval scorer contains unsupported fields: "
                    f"{sorted(unknown_scorer_fields)}"
                )
            scorer_id = scorer.get("scorer_id")
            if not isinstance(scorer_id, str) or not scorer_id:
                raise ShadowRunNotReadyError("blind-eval scorer_id missing")
            if scorer_id in scorer_ids:
                raise ShadowRunNotReadyError(
                    f"blind-eval duplicate scorer_id {scorer_id}"
                )
            scorer_ids.add(scorer_id)
            for arm in ("ai_score", "pbr_score"):
                score = scorer.get(arm)
                if isinstance(score, bool) or not isinstance(score, (int, float)):
                    raise ShadowRunNotReadyError(
                        f"blind-eval {arm} is not numeric for {scorer_id}"
                    )
                if not (blind.scale_min <= score <= blind.scale_max):
                    raise ShadowRunNotReadyError(
                        f"blind-eval {arm} {score} outside "
                        f"[{blind.scale_min}, {blind.scale_max}] for {scorer_id}"
                    )

    # ------------------------------------------------------------------
    # Case
    # ------------------------------------------------------------------

    def get_or_create_case(
        self,
        *,
        run: db_models.ShadowEvaluationRun,
        render_scene_id: str,
    ) -> tuple[db_models.ShadowEvaluationCase, bool]:
        """幂等创建同源配对 case。已存在返回 (existing, False)，否则 (new, True)。

        在 run 行锁下复核状态：仅 DRAFT 允许新建 case（#5 冻结竞态）。同源与
        租户隔离（#3）：关键字段从权威 scene/snapshot 推导并校验。
        """
        locked_run = self._lock_run(run.id)
        if locked_run is None:
            raise ShadowInputValidationError(f"run {run.id} not found")
        if locked_run.status != ShadowRunStatus.DRAFT.value:
            raise ShadowRunSealedError(
                f"run {run.id} is not in DRAFT (status={locked_run.status}); no new cases"
            )

        scene = self.db.get(db_models.RenderScene, render_scene_id)
        if scene is None:
            raise ShadowInputValidationError(
                f"render_scene {render_scene_id} not found"
            )
        if not scene.scene_spec_snapshot_id:
            raise ShadowInputValidationError(
                f"render_scene {render_scene_id} has no scene_spec_snapshot binding"
            )
        job = self.db.get(db_models.RenderJob, scene.render_job_id)
        if job is None or job.tenant_id != locked_run.tenant_id:
            raise ShadowInputValidationError(
                f"render_scene {render_scene_id} tenant mismatch with run {run.id}"
            )
        snapshot = self.db.get(
            db_models.SceneSpecSnapshot, scene.scene_spec_snapshot_id
        )
        if snapshot is None:
            raise ShadowInputValidationError(
                f"scene_spec_snapshot {scene.scene_spec_snapshot_id} not found"
            )
        if snapshot.tenant_id != locked_run.tenant_id:
            raise ShadowInputValidationError(
                f"scene_spec_snapshot {snapshot.id} tenant mismatch with run {run.id}"
            )

        snapshot_hash = snapshot.content_hash
        idem = case_idempotency_key(run.id, render_scene_id, snapshot_hash)
        existing = self._find_case_by_idem(idem)
        if existing is not None:
            return existing, False

        case = db_models.ShadowEvaluationCase(
            id=str(uuid4()),
            run_id=run.id,
            tenant_id=locked_run.tenant_id,
            render_job_id=scene.render_job_id,
            render_scene_id=render_scene_id,
            scene_spec_snapshot_id=snapshot.id,
            snapshot_hash=snapshot_hash,
            idempotency_key=idem,
            status=ShadowCaseStatus.DISCOVERED.value,
            room_type=scene.room_type,
        )
        self.db.add(case)
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            raced = self._find_case_by_idem(idem)
            if raced is not None:
                return raced, False
            raise
        self.db.refresh(case)
        return case, True

    def _find_case_by_idem(
        self, idempotency_key: str
    ) -> db_models.ShadowEvaluationCase | None:
        return self.db.scalars(
            select(db_models.ShadowEvaluationCase).where(
                db_models.ShadowEvaluationCase.idempotency_key == idempotency_key
            )
        ).first()

    def transition_case(
        self,
        case: db_models.ShadowEvaluationCase,
        to_status: ShadowCaseStatus,
        *,
        ineligible_reason: str | None = None,
        terminal_reason: str | None = None,
    ) -> db_models.ShadowEvaluationCase:
        # 先锁定并刷新 run/case，再依据新鲜状态判定（#6：不得用调用方旧对象提前
        # 返回，否则会绕过封存检查并返回过期状态）。
        locked_run = self._lock_run(case.run_id)
        if locked_run is not None and locked_run.status == ShadowRunStatus.SEALED.value:
            raise ShadowRunSealedError(
                f"run {locked_run.id} is sealed; case {case.id} is frozen"
            )
        fresh_case = self._lock_case(case.id)
        if fresh_case is None:
            raise ShadowCaseTransitionError(f"case {case.id} not found")
        from_status = ShadowCaseStatus(fresh_case.status)
        if from_status == to_status:
            return fresh_case  # 幂等自环 no-op（新鲜状态下），不重写终态时间
        if not can_transition_case(from_status, to_status):
            raise ShadowCaseTransitionError(
                f"cannot transition case {case.id} from {fresh_case.status} to {to_status.value}"
            )

        # 终态迁移的证据/原因完整性校验（#5）。
        if to_status is ShadowCaseStatus.INELIGIBLE and not ineligible_reason:
            raise ShadowCaseTransitionError(
                f"case {case.id}: INELIGIBLE requires ineligible_reason"
            )
        if to_status in (
            ShadowCaseStatus.FAILED_SHADOW,
            ShadowCaseStatus.CANCELLED,
        ) and not terminal_reason:
            raise ShadowCaseTransitionError(
                f"case {case.id}: {to_status.value} requires terminal_reason"
            )
        if to_status is ShadowCaseStatus.COMPLETE:
            if fresh_case.ai_success is None or fresh_case.pbr_success is None:
                raise ShadowCaseTransitionError(
                    f"case {case.id}: COMPLETE requires both arms terminal "
                    f"(ai_success={fresh_case.ai_success}, pbr_success={fresh_case.pbr_success})"
                )

        if ineligible_reason is not None:
            fresh_case.ineligible_reason = ineligible_reason
        if terminal_reason is not None:
            fresh_case.terminal_reason = terminal_reason

        now = _utcnow()
        if to_status is ShadowCaseStatus.PBR_QUEUED and fresh_case.queued_at is None:
            fresh_case.queued_at = now
        if to_status in CASE_TERMINAL_STATUSES:
            fresh_case.terminal_at = now
            if fresh_case.queued_at is not None:
                queued = fresh_case.queued_at
                if queued.tzinfo is None:
                    queued = queued.replace(tzinfo=UTC)
                fresh_case.case_duration_ms = int(
                    (now - queued).total_seconds() * 1000
                )

        fresh_case.status = to_status.value
        self.db.commit()
        self.db.refresh(fresh_case)
        return fresh_case

    # ------------------------------------------------------------------
    # Evidence（#3：从权威 attempt/asset 推导，不接受调用方指标）
    # ------------------------------------------------------------------

    def record_ai_evidence(
        self,
        case: db_models.ShadowEvaluationCase,
        *,
        attempt_id: str,
        evidence: dict | None = None,
    ) -> db_models.ShadowEvaluationCase:
        """登记旧 AI 正式臂证据。success/duration/cost/asset 全部从权威 attempt
        推导（#3/#4）：success 要求 attempt SUCCEEDED **且** 产生可读正式资产
        （attempt.asset_id 存在且为 ai_enhanced/preview）；duration=attempt.
        duration_ms；cost=usage×单价快照（不可靠则 unknown）；asset 严格取
        attempt.asset_id，禁止调用方另选同场景资产（不得挑选最佳结果）。
        """
        fresh_case, _locked_run = self._mutable_locked_case(case)
        attempt = self._validate_attempt(
            attempt_id, fresh_case.render_scene_id, AI_LEGACY_ATTEMPT_TYPES, "AI"
        )
        self._require_terminal(attempt, "AI")

        fresh_case.ai_attempt_id = attempt.id
        fresh_case.ai_duration_ms = attempt.duration_ms

        # 成功口径（§4.3）：attempt SUCCEEDED 且存在可读正式候选/selected 资产。
        readable_asset = False
        if attempt.status == _ATTEMPT_SUCCEEDED and attempt.asset_id:
            self._validate_asset(
                attempt.asset_id,
                fresh_case.render_scene_id,
                AI_LEGACY_ASSET_VARIANTS,
                "AI",
            )
            fresh_case.ai_asset_id = attempt.asset_id
            readable_asset = True
        fresh_case.ai_success = readable_asset

        cost = _compute_ai_cost(attempt.usage_json, attempt.unit_price_snapshot_json)
        fresh_case.ai_cost = cost
        fresh_case.ai_cost_unknown = cost is None
        if evidence is not None:
            fresh_case.ai_evidence_json = evidence
        self.db.commit()
        self.db.refresh(fresh_case)
        return fresh_case

    def record_pbr_evidence(
        self,
        case: db_models.ShadowEvaluationCase,
        *,
        render_attempt_id: str,
        quality_attempt_id: str,
        asset_id: str,
        quality_report: PbrQualityReportV1,
        evidence: dict | None = None,
    ) -> db_models.ShadowEvaluationCase:
        """登记新 PBR 影子臂证据（#3/#4）。

        成功口径（§4.3）：render 与 quality attempt 均 SUCCEEDED、存在可读
        ``pbr_base`` candidate、且质量报告结论为 PASS——四者缺一即 pbr_success=False。
        质量报告 hash 从其 ``content_hash()`` 推导，并要求与 ``quality_attempt.
        output_manifest_hash`` 一致（报告绑定到该 attempt，不可替换）；结构
        hard-pass 取报告 result。duration=render.duration_ms，gpu_seconds=duration/
        1000，cost=gpu_seconds×冻结单价（缺时长则 unknown）。
        """
        fresh_case, locked_run = self._mutable_locked_case(case)
        render_attempt = self._validate_attempt(
            render_attempt_id,
            fresh_case.render_scene_id,
            frozenset({PBR_RENDER_ATTEMPT_TYPE}),
            "PBR render",
        )
        self._require_terminal(render_attempt, "PBR render")
        quality_attempt = self._validate_attempt(
            quality_attempt_id,
            fresh_case.render_scene_id,
            frozenset({PBR_QUALITY_ATTEMPT_TYPE}),
            "PBR quality",
        )
        self._require_terminal(quality_attempt, "PBR quality")
        self._validate_asset(
            asset_id,
            fresh_case.render_scene_id,
            frozenset({PBR_BASE_VARIANT}),
            "PBR",
            require_candidate=True,
        )

        # 闭合 PBR 同源链（#2）：render/quality/asset/report 必须指向同一
        # snapshot/package/renderer/asset，禁止从同场景不同重试中挑选拼接。
        if render_attempt.asset_id != asset_id:
            raise ShadowInputValidationError(
                f"render attempt asset {render_attempt.asset_id} != asset {asset_id}"
            )
        if quality_attempt.asset_id != asset_id:
            raise ShadowInputValidationError(
                f"quality attempt asset {quality_attempt.asset_id} != asset {asset_id}"
            )
        if not render_attempt.input_hash or not render_attempt.renderer_config_hash:
            raise ShadowInputValidationError(
                "render attempt missing package input_hash or renderer_config_hash"
            )
        if not render_attempt.output_manifest_hash:
            raise ShadowInputValidationError("render attempt missing bundle manifest hash")
        if not quality_attempt.input_hash or not quality_attempt.renderer_config_hash:
            raise ShadowInputValidationError(
                "quality attempt missing bundle input_hash or quality_config_hash"
            )
        # 质量报告身份必须与 case 及 attempt 完全一致。
        report_hash = quality_report.content_hash()
        if quality_report.scene_spec_snapshot_id != fresh_case.scene_spec_snapshot_id:
            raise ShadowInputValidationError(
                "quality report snapshot_id != case scene_spec_snapshot_id"
            )
        if quality_report.scene_spec_content_hash != fresh_case.snapshot_hash:
            raise ShadowInputValidationError(
                "quality report snapshot content_hash != case snapshot_hash"
            )
        if quality_report.package_content_hash != render_attempt.input_hash:
            raise ShadowInputValidationError(
                "quality report package hash != render attempt input_hash"
            )
        if quality_report.renderer_config_hash != render_attempt.renderer_config_hash:
            raise ShadowInputValidationError(
                "quality report renderer hash != render attempt renderer_config_hash"
            )
        if quality_report.bundle_manifest_hash != render_attempt.output_manifest_hash:
            raise ShadowInputValidationError(
                "quality report bundle manifest hash != render attempt output_manifest_hash"
            )
        if quality_attempt.input_hash != quality_report.bundle_manifest_hash:
            raise ShadowInputValidationError(
                "quality attempt input_hash != quality report bundle manifest hash"
            )
        if quality_attempt.renderer_config_hash != quality_report.quality_config_hash:
            raise ShadowInputValidationError(
                "quality attempt config hash != quality report quality_config_hash"
            )
        if quality_attempt.output_manifest_hash != report_hash:
            raise ShadowInputValidationError(
                f"quality report hash {report_hash} does not match quality attempt "
                f"output_manifest_hash {quality_attempt.output_manifest_hash}"
            )
        structure_passed = quality_report.result == "PASS"

        pbr_success = (
            render_attempt.status == _ATTEMPT_SUCCEEDED
            and quality_attempt.status == _ATTEMPT_SUCCEEDED
            and structure_passed
        )

        fresh_case.pbr_render_attempt_id = render_attempt.id
        fresh_case.pbr_quality_attempt_id = quality_attempt.id
        fresh_case.pbr_asset_id = asset_id
        fresh_case.pbr_quality_report_hash = report_hash
        fresh_case.pbr_structure_passed = structure_passed
        fresh_case.pbr_success = pbr_success
        fresh_case.pbr_duration_ms = render_attempt.duration_ms

        gpu_seconds: Decimal | None = None
        if render_attempt.duration_ms is not None:
            gpu_seconds = (Decimal(render_attempt.duration_ms) / Decimal(1000)).quantize(
                Decimal("0.001")
            )
        fresh_case.pbr_gpu_seconds = gpu_seconds

        config = ShadowEvaluationConfigV1.model_validate(locked_run.config_json)
        unit_price = Decimal(str(config.pricing.pbr_unit_price_per_gpu_second))
        cost = (gpu_seconds * unit_price) if gpu_seconds is not None else None
        fresh_case.pbr_cost = cost
        fresh_case.pbr_cost_unknown = cost is None

        if evidence is not None:
            fresh_case.pbr_evidence_json = evidence
        self.db.commit()
        self.db.refresh(fresh_case)
        return fresh_case

    def record_pbr_failure_evidence(
        self,
        case: db_models.ShadowEvaluationCase,
        *,
        terminal_reason: str,
        render_attempt_id: str | None = None,
        quality_attempt_id: str | None = None,
        quality_report: PbrQualityReportV1 | None = None,
        evidence: dict | None = None,
    ) -> db_models.ShadowEvaluationCase:
        """登记未产生 candidate 的 PBR 失败证据。

        PBR pre-gate、renderer 或存储失败时不会有 ``pbr_base`` candidate，不能借用
        成功路径的 ``record_pbr_evidence``。该方法仍要求至少一条权威终态 attempt，
        并把成本/时延从 attempt 推导；不能由调用者伪造失败结果或指标。
        """
        fresh_case, locked_run = self._mutable_locked_case(case)
        try:
            normalized_reason = ShadowTerminalReason(terminal_reason).value
        except ValueError as exc:
            raise ShadowInputValidationError(
                f"invalid PBR terminal reason: {terminal_reason}"
            ) from exc
        if not render_attempt_id and not quality_attempt_id:
            raise ShadowInputValidationError(
                "PBR failure evidence requires a render or quality attempt"
            )

        render_attempt: db_models.RenderAttempt | None = None
        quality_attempt: db_models.RenderAttempt | None = None
        if render_attempt_id:
            render_attempt = self._validate_attempt(
                render_attempt_id,
                fresh_case.render_scene_id,
                frozenset({PBR_RENDER_ATTEMPT_TYPE}),
                "PBR render",
            )
            self._require_terminal(render_attempt, "PBR render")
        if quality_attempt_id:
            quality_attempt = self._validate_attempt(
                quality_attempt_id,
                fresh_case.render_scene_id,
                frozenset({PBR_QUALITY_ATTEMPT_TYPE}),
                "PBR quality",
            )
            self._require_terminal(quality_attempt, "PBR quality")

        if (
            render_attempt is not None
            and render_attempt.status == _ATTEMPT_SUCCEEDED
            and quality_attempt is not None
            and quality_attempt.status == _ATTEMPT_SUCCEEDED
        ):
            raise ShadowInputValidationError(
                "successful PBR attempts must use record_pbr_evidence"
            )

        structure_passed: bool | None = None
        if quality_report is not None:
            if quality_attempt is None:
                raise ShadowInputValidationError(
                    "quality report requires a quality attempt"
                )
            report_hash = quality_report.content_hash()
            if quality_attempt.output_manifest_hash != report_hash:
                raise ShadowInputValidationError(
                    "quality report hash does not match quality attempt"
                )
            if quality_report.scene_spec_snapshot_id != fresh_case.scene_spec_snapshot_id:
                raise ShadowInputValidationError(
                    "quality report snapshot_id != case scene_spec_snapshot_id"
                )
            if quality_report.scene_spec_content_hash != fresh_case.snapshot_hash:
                raise ShadowInputValidationError(
                    "quality report snapshot hash != case snapshot_hash"
                )
            fresh_case.pbr_quality_report_hash = report_hash
            structure_passed = quality_report.result == "PASS"

        duration_source = render_attempt or quality_attempt
        duration_ms = duration_source.duration_ms if duration_source is not None else None
        gpu_seconds = (
            (Decimal(duration_ms) / Decimal(1000)).quantize(Decimal("0.001"))
            if duration_ms is not None
            else None
        )
        config = ShadowEvaluationConfigV1.model_validate(locked_run.config_json)
        unit_price = Decimal(str(config.pricing.pbr_unit_price_per_gpu_second))
        cost = gpu_seconds * unit_price if gpu_seconds is not None else None

        fresh_case.pbr_render_attempt_id = (
            render_attempt.id if render_attempt is not None else None
        )
        fresh_case.pbr_quality_attempt_id = (
            quality_attempt.id if quality_attempt is not None else None
        )
        fresh_case.pbr_success = False
        fresh_case.pbr_structure_passed = structure_passed
        fresh_case.pbr_duration_ms = duration_ms
        fresh_case.pbr_gpu_seconds = gpu_seconds
        fresh_case.pbr_cost = cost
        fresh_case.pbr_cost_unknown = cost is None
        fresh_case.pbr_evidence_json = {
            "terminal_reason": normalized_reason,
            **(evidence or {}),
        }
        self.db.commit()
        self.db.refresh(fresh_case)
        return fresh_case

    # ------------------------------------------------------------------
    # Validation helpers
    # ------------------------------------------------------------------

    def _mutable_locked_case(
        self, case: db_models.ShadowEvaluationCase
    ) -> tuple[db_models.ShadowEvaluationCase, db_models.ShadowEvaluationRun]:
        """行锁下取得新鲜 case 与 run，并校验 case 可变（未封存、未终态）。"""
        locked_run = self._lock_run(case.run_id)
        if locked_run is None:
            raise ShadowInputValidationError(f"run {case.run_id} not found")
        if locked_run.status == ShadowRunStatus.SEALED.value:
            raise ShadowRunSealedError(
                f"run {locked_run.id} is sealed; case {case.id} evidence is frozen"
            )
        fresh_case = self._lock_case(case.id)
        if fresh_case is None:
            raise ShadowInputValidationError(f"case {case.id} not found")
        if ShadowCaseStatus(fresh_case.status) in CASE_TERMINAL_STATUSES:
            raise ShadowCaseTransitionError(
                f"case {case.id} is terminal ({fresh_case.status}); evidence is frozen"
            )
        return fresh_case, locked_run

    def _require_terminal(self, attempt: db_models.RenderAttempt, arm: str) -> None:
        if attempt.status not in _ATTEMPT_TERMINAL_STATUSES:
            raise ShadowInputValidationError(
                f"{arm} attempt {attempt.id} is not terminal "
                f"(status={attempt.status}, allowed={sorted(_ATTEMPT_TERMINAL_STATUSES)})"
            )

    def _validate_attempt(
        self,
        attempt_id: str,
        render_scene_id: str,
        allowed_types: frozenset[str],
        arm: str,
    ) -> db_models.RenderAttempt:
        attempt = self.db.get(db_models.RenderAttempt, attempt_id)
        if attempt is None:
            raise ShadowInputValidationError(f"{arm} attempt {attempt_id} not found")
        if attempt.render_scene_id != render_scene_id:
            raise ShadowInputValidationError(
                f"{arm} attempt {attempt_id} belongs to scene "
                f"{attempt.render_scene_id}, not {render_scene_id}"
            )
        if attempt.attempt_type not in allowed_types:
            raise ShadowInputValidationError(
                f"{arm} attempt {attempt_id} has type {attempt.attempt_type}, "
                f"expected one of {sorted(allowed_types)}"
            )
        return attempt

    def _validate_asset(
        self,
        asset_id: str,
        render_scene_id: str,
        allowed_variants: frozenset[str],
        arm: str,
        *,
        require_candidate: bool = False,
    ) -> None:
        asset = self.db.get(db_models.RenderAsset, asset_id)
        if asset is None:
            raise ShadowInputValidationError(f"{arm} asset {asset_id} not found")
        if asset.render_scene_id != render_scene_id:
            raise ShadowInputValidationError(
                f"{arm} asset {asset_id} belongs to scene "
                f"{asset.render_scene_id}, not {render_scene_id}"
            )
        if asset.variant not in allowed_variants:
            raise ShadowInputValidationError(
                f"{arm} asset {asset_id} has variant {asset.variant}, "
                f"expected one of {sorted(allowed_variants)}"
            )
        if require_candidate and asset.status != "candidate":
            raise ShadowInputValidationError(
                f"PBR asset {asset_id} must be candidate, got {asset.status}"
            )
