import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.db import models as db_models
from app.db.base import Base
from app.domains.quotas.schemas import QuotaSummary
from app.domains.quotas.service import QuotaExceededError, QuotaService
from app.domains.users.service import UserNotFoundError


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def user(db_session: Session) -> db_models.User:
    user = db_models.User(id="user-001", openid="mock-openid-001")
    db_session.add(user)
    db_session.commit()
    return user


def test_settings_default_daily_free_quota_is_one() -> None:
    assert Settings().daily_free_quota == 1


def test_quota_summary_schema_contains_limit_usage_and_remaining() -> None:
    summary = QuotaSummary(daily_limit=1, used=0, remaining=1)

    assert summary.daily_limit == 1
    assert summary.used == 0
    assert summary.remaining == 1


def test_get_today_quota_returns_initial_remaining_quota(
    db_session: Session,
    user: db_models.User,
) -> None:
    service = QuotaService(db_session=db_session, daily_limit=1)

    summary = service.get_today_quota(user.id)

    assert summary.daily_limit == 1
    assert summary.used == 0
    assert summary.remaining == 1


def test_deduct_for_render_job_consumes_daily_quota(
    db_session: Session,
    user: db_models.User,
) -> None:
    service = QuotaService(db_session=db_session, daily_limit=1)

    summary = service.deduct_for_render_job(user.id, render_job_id="render-job-001")

    assert summary.daily_limit == 1
    assert summary.used == 1
    assert summary.remaining == 0


def test_deduct_for_render_job_rejects_when_quota_is_exceeded(
    db_session: Session,
    user: db_models.User,
) -> None:
    service = QuotaService(db_session=db_session, daily_limit=1)
    service.deduct_for_render_job(user.id, render_job_id="render-job-001")

    with pytest.raises(QuotaExceededError):
        service.deduct_for_render_job(user.id, render_job_id="render-job-002")


def test_deduct_for_render_job_is_idempotent_for_same_render_job(
    db_session: Session,
    user: db_models.User,
) -> None:
    service = QuotaService(db_session=db_session, daily_limit=1)

    first_summary = service.deduct_for_render_job(user.id, render_job_id="render-job-001")
    second_summary = service.deduct_for_render_job(user.id, render_job_id="render-job-001")
    ledger_count = db_session.scalar(
        select(func.count()).select_from(db_models.DailyQuotaLedger)
    )

    assert second_summary == first_summary
    assert ledger_count == 1


def test_quota_service_raises_not_found_for_unknown_user(db_session: Session) -> None:
    service = QuotaService(db_session=db_session, daily_limit=1)

    with pytest.raises(UserNotFoundError):
        service.get_today_quota("not-found")

    with pytest.raises(UserNotFoundError):
        service.deduct_for_render_job("not-found", render_job_id="render-job-001")
