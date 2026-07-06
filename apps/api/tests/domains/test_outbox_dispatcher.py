from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.domains.outbox.dispatcher import (
    HANDLERS,
    dispatch_pending,
    register,
)
from app.domains.outbox.models import OutboxEvent
from app.domains.outbox.service import OutboxService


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


@pytest.fixture(autouse=True)
def _clean_handlers():
    saved = dict(HANDLERS)
    HANDLERS.clear()
    yield
    HANDLERS.clear()
    HANDLERS.update(saved)


def _write_event(db_session: Session, event_type: str = "test.event") -> OutboxEvent:
    svc = OutboxService(db_session)
    event = svc.write_event(
        tenant_id="t1",
        event_type=event_type,
        aggregate_id="agg-1",
        payload={"key": "value"},
    )
    db_session.commit()
    return event


def test_dispatch_publishes_registered_event(db_session: Session) -> None:
    dispatched_payloads: list[dict] = []
    register("test.event", lambda p: dispatched_payloads.append(p))
    _write_event(db_session)
    now = datetime.now()  # noqa: DTZ005

    count = dispatch_pending(db_session, now)

    assert count == 1
    assert dispatched_payloads == [{"key": "value"}]
    event = db_session.scalar(select(OutboxEvent))
    assert event is not None
    assert event.status == "published"
    assert event.published_at is not None


def test_dispatch_skips_unregistered_event_type(db_session: Session) -> None:
    register("other.type", lambda p: None)
    _write_event(db_session, event_type="unregistered.type")
    now = datetime.now()  # noqa: DTZ005

    count = dispatch_pending(db_session, now)

    assert count == 0
    event = db_session.scalar(select(OutboxEvent))
    assert event is not None
    assert event.status == "pending"


def test_dispatch_retries_with_backoff_on_failure(db_session: Session) -> None:
    def failing_handler(p: dict) -> None:
        raise RuntimeError("boom")

    register("test.event", failing_handler)
    _write_event(db_session)
    now = datetime.now()  # noqa: DTZ005

    count = dispatch_pending(db_session, now)

    assert count == 0
    event = db_session.scalar(select(OutboxEvent))
    assert event is not None
    assert event.status == "pending"
    assert event.attempt_count == 1
    assert event.last_error is not None
    assert "boom" in event.last_error
    assert event.next_attempt_at is not None
    assert event.next_attempt_at > now


def test_dispatch_marks_failed_after_max_attempts(db_session: Session) -> None:
    def failing_handler(p: dict) -> None:
        raise RuntimeError("permanent failure")

    register("test.event", failing_handler)
    event = _write_event(db_session)
    event.attempt_count = 9
    db_session.commit()
    now = datetime.now()  # noqa: DTZ005

    dispatch_pending(db_session, now, max_attempts=10)

    db_session.refresh(event)
    assert event.status == "failed"
    assert event.failed_at is not None
    assert event.attempt_count == 10


def test_dispatch_skips_locked_event(db_session: Session) -> None:
    dispatched: list[dict] = []
    register("test.event", lambda p: dispatched.append(p))
    event = _write_event(db_session)
    now = datetime.now()  # noqa: DTZ005
    event.locked_at = now
    db_session.commit()

    count = dispatch_pending(db_session, now)

    assert count == 0
    assert dispatched == []


def test_dispatch_reclaims_stale_lock(db_session: Session) -> None:
    dispatched: list[dict] = []
    register("test.event", lambda p: dispatched.append(p))
    event = _write_event(db_session)
    now = datetime.now()  # noqa: DTZ005
    event.locked_at = now - timedelta(seconds=600)
    db_session.commit()

    count = dispatch_pending(db_session, now)

    assert count == 1
    assert len(dispatched) == 1
