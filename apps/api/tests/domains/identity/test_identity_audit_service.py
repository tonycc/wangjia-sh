import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.domains.identity.audit_schemas import SubjectScope
from app.domains.identity.audit_service import IdentityAuditService
from app.domains.identity.base import _AuditedBase
from app.domains.identity.models import IdentityAuditEvent, IdentityUser


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    _AuditedBase.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    with session_factory() as session:
        yield session


def _create_user(db_session: Session) -> IdentityUser:
    user = IdentityUser(id="u-audit-1", email="audit@b.com", password_hash="h")
    db_session.add(user)
    db_session.commit()
    return user


class TestSubjectScope:
    def test_has_four_values(self):
        values = set(SubjectScope)
        assert values == {"platform", "tenant", "anonymous", "consumer"}


class TestAuditService:
    def test_writes_platform_audit_event(self, db_session: Session):
        _create_user(db_session)
        service = IdentityAuditService(db_session)
        event = service.record_event(
            subject_scope=SubjectScope.PLATFORM,
            identity_user_id="u-audit-1",
            client_id="platform-admin-web",
            client_type="web",
            action="login",
            result="success",
            trace_id="trace-1",
        )
        assert event.id is not None
        assert event.subject_scope == "platform"
        assert event.identity_user_id == "u-audit-1"

    def test_writes_tenant_audit_event(self, db_session: Session):
        _create_user(db_session)
        service = IdentityAuditService(db_session)
        event = service.record_event(
            subject_scope=SubjectScope.TENANT,
            identity_user_id="u-audit-1",
            client_id="supply-web",
            client_type="web",
            tenant_id="t-some",
            membership_id="m-some",
            action="role.update",
            result="success",
            trace_id="trace-2",
            payload_diff={"added": ["material:read"]},
        )
        assert event.subject_scope == "tenant"
        assert event.tenant_id == "t-some"
        assert event.membership_id == "m-some"
        assert event.payload_diff == {"added": ["material:read"]}

    def test_writes_anonymous_audit_event(self, db_session: Session):
        service = IdentityAuditService(db_session)
        event = service.record_event(
            subject_scope=SubjectScope.ANONYMOUS,
            identity_user_id=None,
            client_id="platform-admin-web",
            client_type="web",
            action="login.attempt",
            result="failure",
            error_code="AUTH_INVALID",
            trace_id="trace-3",
        )
        assert event.subject_scope == "anonymous"
        assert event.identity_user_id is None
        assert event.result == "failure"

    def test_rejects_consumer_audit_write(self, db_session: Session):
        service = IdentityAuditService(db_session)
        with pytest.raises(NotImplementedError, match="Consumer audit"):
            service.record_event(
                subject_scope=SubjectScope.CONSUMER,
                identity_user_id="u-cons",
                client_id="wechat-mini-app",
                client_type="wechat",
                action="render.create",
                result="success",
                trace_id="trace-4",
            )

    def test_event_persisted_in_db(self, db_session: Session):
        _create_user(db_session)
        service = IdentityAuditService(db_session)
        service.record_event(
            subject_scope=SubjectScope.PLATFORM,
            identity_user_id="u-audit-1",
            client_id="platform-admin-web",
            client_type="web",
            action="test",
            result="success",
            trace_id="trace-5",
        )
        db_session.commit()
        fetched = db_session.scalars(
            select(IdentityAuditEvent).where(
                IdentityAuditEvent.trace_id == "trace-5"
            )
        ).all()
        assert len(fetched) == 1
        assert fetched[0].action == "test"
        assert fetched[0].result == "success"
