from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.domains.admin.audit import AdminAuditService


def test_admin_audit_service_records_default_tenant_admin_target_and_metadata() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_factory() as session:
        session.add(
            db_models.AdminUser(
                id="admin-local",
                tenant_id=DEFAULT_TENANT_ID,
                username="local-admin",
                password_hash="hash",
                display_name="本地管理员",
                role="super-admin",
                active=True,
            )
        )
        session.flush()
        event = AdminAuditService(session).record_event(
            admin_user_id="admin-local",
            action="lead.update",
            target_type="lead",
            target_id="lead-001",
            metadata={"status": "contacted"},
        )
        event_id = event.id
        session.commit()

    with session_factory() as session:
        saved = session.scalar(select(db_models.AdminAuditEvent))

    assert saved is not None
    assert saved.id == event_id
    assert saved.tenant_id == DEFAULT_TENANT_ID
    assert saved.admin_user_id == "admin-local"
    assert saved.action == "lead.update"
    assert saved.target_type == "lead"
    assert saved.target_id == "lead-001"
    assert saved.metadata_json == {"status": "contacted"}


def test_admin_audit_service_rejects_missing_admin_user() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_factory() as session:
        try:
            AdminAuditService(session).record_event(
                admin_user_id="missing-admin",
                action="lead.update",
                target_type="lead",
                target_id="lead-001",
            )
        except ValueError as error:
            assert "Unknown admin user" in str(error)
        else:
            raise AssertionError("missing admin user should be rejected")
