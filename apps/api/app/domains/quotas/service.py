from datetime import UTC, date, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import models as db_models
from app.domains.quotas.schemas import QuotaSummary
from app.domains.users.service import UserNotFoundError

QUOTA_DEDUCT_REASON = "render_job_create"


class QuotaExceededError(Exception):
    pass


class QuotaService:
    def __init__(self, db_session: Session, daily_limit: int) -> None:
        self.db_session = db_session
        self.daily_limit = daily_limit

    def get_today_quota(self, user_id: str) -> QuotaSummary:
        self._ensure_user_exists(user_id)
        return self._build_summary(user_id=user_id, quota_date=self._today())

    def deduct_for_render_job(self, user_id: str, render_job_id: str) -> QuotaSummary:
        self._ensure_user_exists(user_id)
        quota_date = self._today()

        existing_entry = self.db_session.scalar(
            select(db_models.DailyQuotaLedger).where(
                db_models.DailyQuotaLedger.user_id == user_id,
                db_models.DailyQuotaLedger.quota_date == quota_date,
                db_models.DailyQuotaLedger.render_job_id == render_job_id,
                db_models.DailyQuotaLedger.delta < 0,
            )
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
            )
        )
        self.db_session.commit()
        return self._build_summary(user_id=user_id, quota_date=quota_date)

    def _ensure_user_exists(self, user_id: str) -> None:
        if self.db_session.get(db_models.User, user_id) is None:
            raise UserNotFoundError(user_id)

    def _build_summary(self, user_id: str, quota_date: date) -> QuotaSummary:
        entries = self.db_session.scalars(
            select(db_models.DailyQuotaLedger).where(
                db_models.DailyQuotaLedger.user_id == user_id,
                db_models.DailyQuotaLedger.quota_date == quota_date,
                db_models.DailyQuotaLedger.delta < 0,
            )
        ).all()
        used = abs(sum(entry.delta for entry in entries))
        remaining = max(self.daily_limit - used, 0)
        return QuotaSummary(
            daily_limit=self.daily_limit,
            used=used,
            remaining=remaining,
        )

    def _today(self) -> date:
        return datetime.now(UTC).date()
