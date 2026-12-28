from datetime import UTC, date, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import models as db_models
from app.domains.quotas.schemas import QuotaSummary
from app.domains.users.service import UserNotFoundError

QUOTA_DEDUCT_REASON = "render_job_create"
QUOTA_REVERSAL_REASON = "render_job_reversal"


def build_user_quota_lock_statement(user_id: str):
    return select(db_models.User).where(db_models.User.id == user_id).with_for_update()


class QuotaExceededError(Exception):
    pass


class QuotaReversalError(Exception):
    pass


class QuotaService:
    def __init__(self, db_session: Session, daily_limit: int) -> None:
        self.db_session = db_session
        self.daily_limit = daily_limit

    def get_today_quota(self, user_id: str) -> QuotaSummary:
        self._ensure_user_exists(user_id)
        return self._build_summary(user_id=user_id, quota_date=self._today())

    def deduct_for_render_job(
        self,
        user_id: str,
        render_job_id: str,
        *,
        commit: bool = True,
    ) -> QuotaSummary:
        if self.db_session.scalar(build_user_quota_lock_statement(user_id)) is None:
            raise UserNotFoundError(user_id)
        quota_date = self._today()

        existing_entry = self._find_deduction_entry(
            user_id=user_id,
            quota_date=quota_date,
            render_job_id=render_job_id,
        )
        if existing_entry is not None:
            return self._build_summary(user_id=user_id, quota_date=quota_date)

        summary = self._build_summary(user_id=user_id, quota_date=quota_date)
        if summary.remaining <= 0:
            raise QuotaExceededError(user_id)

        self.db_session.add(
            db_models.DailyQuotaLedger(
                id=str(uuid4()),
                user_id=user_id,
                render_job_id=render_job_id,
                quota_date=quota_date,
                delta=-1,
                reason=QUOTA_DEDUCT_REASON,
                entry_type="debit",
                idempotency_key=f"debit:{render_job_id}",
            )
        )
        if commit:
            try:
                self.db_session.commit()
            except IntegrityError:
                self.db_session.rollback()
                existing_entry = self._find_deduction_entry(
                    user_id=user_id,
                    quota_date=quota_date,
                    render_job_id=render_job_id,
                )
                if existing_entry is not None:
                    return self._build_summary(user_id=user_id, quota_date=quota_date)
                raise
        else:
            self.db_session.flush()
        return self._build_summary(user_id=user_id, quota_date=quota_date)

    def reverse_for_render_job(
        self,
        user_id: str,
        render_job_id: str,
    ) -> QuotaSummary:
        job = self.db_session.get(db_models.RenderJob, render_job_id)
        if job is None or job.user_id != user_id:
            raise QuotaReversalError(f"job not found or not owned: {render_job_id}")

        from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus

        if job.status not in {RenderJobStatus.FAILED.value, RenderJobStatus.EXPIRED.value}:
            raise QuotaReversalError(
                f"job not in terminal failed state: {job.status}"
            )

        has_succeeded_scene = self.db_session.scalar(
            select(db_models.RenderScene.id).where(
                db_models.RenderScene.render_job_id == render_job_id,
                db_models.RenderScene.status == RenderSceneStatus.SUCCEEDED.value,
            )
        )
        if has_succeeded_scene is not None:
            raise QuotaReversalError("job has succeeded scenes, cannot reverse")

        # OPT3-2/S8 归因:仅系统/供应商原因才冲正;用户责任(failure_origin=user)不退款。
        # 读结构化字段,不解析 failure_reason 字符串。
        user_fault_scene = self.db_session.scalar(
            select(db_models.RenderScene.id).where(
                db_models.RenderScene.render_job_id == render_job_id,
                db_models.RenderScene.failure_origin == "user",
            )
        )
        if user_fault_scene is not None:
            raise QuotaReversalError("job failed by user origin, not reversible")

        debit_entry = self.db_session.scalar(
            select(db_models.DailyQuotaLedger).where(
                db_models.DailyQuotaLedger.render_job_id == render_job_id,
                db_models.DailyQuotaLedger.entry_type == "debit",
            )
        )
        if debit_entry is None:
            raise QuotaReversalError(f"no debit entry for job: {render_job_id}")

        reversal_date = self._today()
        self.db_session.add(
            db_models.DailyQuotaLedger(
                id=str(uuid4()),
                user_id=user_id,
                render_job_id=render_job_id,
                quota_date=reversal_date,
                delta=+1,
                reason=QUOTA_REVERSAL_REASON,
                entry_type="reversal",
                idempotency_key=f"reversal:{render_job_id}",
                reverses_entry_id=debit_entry.id,
            )
        )
        try:
            self.db_session.commit()
        except IntegrityError:
            self.db_session.rollback()
            return self._build_summary(user_id=user_id, quota_date=reversal_date)

        return self._build_summary(user_id=user_id, quota_date=reversal_date)

    def refund_in_transaction(
        self,
        user_id: str,
        render_job_id: str,
        *,
        reason: str = QUOTA_REVERSAL_REASON,
    ) -> bool:
        """在调用方事务内幂等退还单次任务额度（供超时或系统/供应商失败自动退额使用）。"""
        existing_reversal = self.db_session.scalar(
            select(db_models.DailyQuotaLedger.id).where(
                db_models.DailyQuotaLedger.idempotency_key == f"reversal:{render_job_id}"
            )
        )
        if existing_reversal is not None:
            return False

        debit_entry = self.db_session.scalar(
            select(db_models.DailyQuotaLedger).where(
                db_models.DailyQuotaLedger.render_job_id == render_job_id,
                db_models.DailyQuotaLedger.entry_type == "debit",
            )
        )
        if debit_entry is None:
            return False

        self.db_session.add(
            db_models.DailyQuotaLedger(
                id=str(uuid4()),
                user_id=user_id,
                render_job_id=render_job_id,
                quota_date=self._today(),
                delta=+1,
                reason=reason,
                entry_type="reversal",
                idempotency_key=f"reversal:{render_job_id}",
                reverses_entry_id=debit_entry.id,
            )
        )
        self.db_session.flush()
        return True

    def _ensure_user_exists(self, user_id: str) -> None:
        if self.db_session.get(db_models.User, user_id) is None:
            raise UserNotFoundError(user_id)

    def _find_deduction_entry(
        self,
        *,
        user_id: str,
        quota_date: date,
        render_job_id: str,
    ) -> db_models.DailyQuotaLedger | None:
        return self.db_session.scalar(
            select(db_models.DailyQuotaLedger).where(
                db_models.DailyQuotaLedger.user_id == user_id,
                db_models.DailyQuotaLedger.quota_date == quota_date,
                db_models.DailyQuotaLedger.render_job_id == render_job_id,
                db_models.DailyQuotaLedger.entry_type == "debit",
            )
        )

    def _build_summary(self, user_id: str, quota_date: date) -> QuotaSummary:
        entries = self.db_session.scalars(
            select(db_models.DailyQuotaLedger).where(
                db_models.DailyQuotaLedger.user_id == user_id,
                db_models.DailyQuotaLedger.quota_date == quota_date,
            )
        ).all()
        used = max(-sum(entry.delta for entry in entries), 0)
        remaining = max(self.daily_limit - used, 0)
        return QuotaSummary(
            daily_limit=self.daily_limit,
            used=used,
            remaining=remaining,
        )

    def _today(self) -> date:
        return datetime.now(UTC).date()
