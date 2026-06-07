"""
Test OutboxEvent model: table existence, defaults, and event creation.
"""

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session, sessionmaker

from app.domains.identity.base import _AuditedBase
from app.domains.outbox.models import OutboxEvent
from app.domains.outbox.service import OutboxService


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def engine():
    eng = create_engine("sqlite:///:memory:")
    _AuditedBase.metadata.create_all(eng)
    return eng


@pytest.fixture
def db_session(engine):
    SessionLocal = sessionmaker(bind=engine)
    with SessionLocal() as session:
        yield session


# ===================================================================
# Table existence
# ===================================================================
class TestOutboxTableExistence:
    def test_platform_outbox_table_exists(self, engine):
        inspector = inspect(engine)
        table_names = inspector.get_table_names()
        assert "platform_outbox" in table_names

    def test_outbox_schema_columns(self, engine):
        inspector = inspect(engine)
        cols = {c["name"]: c for c in inspector.get_columns("platform_outbox")}
        assert bool(cols["id"]["primary_key"]) is True
        assert "tenant_id" in cols
        assert "event_type" in cols
        assert "aggregate_id" in cols
        assert "payload" in cols
        assert "status" in cols
        assert "published_at" in cols
        assert "failed_at" in cols
        assert "locked_at" in cols
        assert "attempt_count" in cols
        assert "last_error" in cols
        assert "next_attempt_at" in cols
        # Inherited from _AuditedBase
        assert "created_at" in cols
        assert "updated_at" in cols
        assert "version" in cols


# ===================================================================
# Default values
# ===================================================================
class TestOutboxDefaults:
    def test_status_defaults_to_pending(self, db_session: Session):
        event = OutboxEvent(
            id=str(uuid4()),
            tenant_id="test-tenant",
            event_type="test.event",
            aggregate_id="agg-1",
            payload={"key": "value"},
        )
        db_session.add(event)
        db_session.flush()
        assert event.status == "pending"

    def test_attempt_count_defaults_to_zero(self, db_session: Session):
        event = OutboxEvent(
            id=str(uuid4()),
            tenant_id="test-tenant",
            event_type="test.event",
            aggregate_id="agg-1",
            payload={},
        )
        db_session.add(event)
        db_session.flush()
        assert event.attempt_count == 0

    def test_payload_defaults_to_empty_dict(self, db_session: Session):
        event = OutboxEvent(
            id=str(uuid4()),
            event_type="test.event",
            payload={},
        )
        db_session.add(event)
        db_session.flush()
        assert event.payload == {}

    def test_timestamps_null_by_default(self, db_session: Session):
        event = OutboxEvent(
            id=str(uuid4()),
            event_type="test.event",
            payload={},
        )
        db_session.add(event)
        db_session.flush()
        assert event.published_at is None
        assert event.failed_at is None
        assert event.locked_at is None
        assert event.next_attempt_at is None
        assert event.last_error is None

    def test_tenant_id_nullable(self, db_session: Session):
        event = OutboxEvent(
            id=str(uuid4()),
            event_type="test.event",
            payload={},
            tenant_id=None,
        )
        db_session.add(event)
        db_session.flush()
        assert event.tenant_id is None

    def test_aggregate_id_nullable(self, db_session: Session):
        event = OutboxEvent(
            id=str(uuid4()),
            event_type="test.event",
            payload={},
            aggregate_id=None,
        )
        db_session.add(event)
        db_session.flush()
        assert event.aggregate_id is None


# ===================================================================
# OutboxService
# ===================================================================
class TestOutboxService:
    def test_write_event_creates_pending_event(self, db_session: Session):
        service = OutboxService(db_session)
        event = service.write_event(
            tenant_id="test-tenant",
            event_type="material.price_list_published",
            aggregate_id="pl-123",
            payload={"price_list_id": "pl-123", "code": "PL-001"},
        )
        db_session.flush()

        assert event.id is not None
        assert event.tenant_id == "test-tenant"
        assert event.event_type == "material.price_list_published"
        assert event.aggregate_id == "pl-123"
        assert event.payload == {
            "price_list_id": "pl-123",
            "code": "PL-001",
        }
        assert event.status == "pending"
        assert event.attempt_count == 0

    def test_write_event_persists(self, db_session: Session):
        service = OutboxService(db_session)
        event = service.write_event(
            tenant_id="t-1",
            event_type="order.created",
            aggregate_id="ord-1",
            payload={"total": 100},
        )
        db_session.flush()

        # Retrieve from DB
        from sqlalchemy import select
        found = db_session.scalar(
            select(OutboxEvent).where(OutboxEvent.id == event.id)
        )
        assert found is not None
        assert found.event_type == "order.created"
        assert found.payload == {"total": 100}
