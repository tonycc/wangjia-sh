from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import Tenant, TenantModuleAccess
from app.domains.quantity.models import QuantitySyncFailure
from app.main import app


def test_su_plugin_can_ingest_quantity_v2_payload():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(Tenant(id="tenant-quantity", code="tenant-quantity", name="T", status="active"))
        db.add(
            TenantModuleAccess(
                id=str(uuid4()), tenant_id="tenant-quantity", module_code="supply", enabled=True
            )
        )
        db.commit()

    def override_db():
        with Session() as db:
            yield db

    subject = CurrentSubject(
        identity_user_id="user-1",
        tenant_id="tenant-quantity",
        membership_id="m-1",
        session_id="s-1",
        client_id="su-plugin",
        client_type="plugin",
        subject_scope="tenant",
        roles=[],
        permissions=["quantity:ingest"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = lambda: subject
    try:
        response = TestClient(app).post(
            "/api/v1/su/quantities",
            json={
                "protocol_version": 2,
                "idempotency_key": "api-idem-1",
                "project": {"code": "XM-API-1", "name": "样板房"},
                "model_key": "model-api",
                "source_version": "v1",
                "components": [],
            },
        )
        assert response.status_code == 200
        assert response.json()["model_version_id"]
    finally:
        app.dependency_overrides.clear()


def test_invalid_protocol_is_recorded_for_retry():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(Tenant(id="tenant-failure", code="tenant-failure", name="T", status="active"))
        db.add(
            TenantModuleAccess(
                id=str(uuid4()), tenant_id="tenant-failure", module_code="supply", enabled=True
            )
        )
        db.commit()

    def override_db():
        with Session() as db:
            yield db

    subject = CurrentSubject(
        identity_user_id="u",
        tenant_id="tenant-failure",
        membership_id="m",
        session_id="s",
        client_id="su-plugin",
        client_type="plugin",
        subject_scope="tenant",
        roles=[],
        permissions=["quantity:ingest"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = lambda: subject
    try:
        response = TestClient(app).post(
            "/api/v1/su/quantities",
            json={
                "protocol_version": 1,
                "idempotency_key": "bad",
                "project": {"code": "XM-BAD", "name": "N"},
                "model_key": "m",
                "source_version": "v",
                "components": [],
            },
        )
        assert response.status_code == 422
        with Session() as db:
            assert db.query(QuantitySyncFailure).filter_by(project_code="XM-BAD").count() == 1
    finally:
        app.dependency_overrides.clear()


def test_retriable_failure_can_be_replayed():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    _AuditedBase.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(Tenant(id="tenant-retry", code="tenant-retry", name="T", status="active"))
        db.add(
            TenantModuleAccess(
                id=str(uuid4()), tenant_id="tenant-retry", module_code="supply", enabled=True
            )
        )
        failure = QuantitySyncFailure(
            id="retry-failure",
            tenant_id="tenant-retry",
            project_code="XM-R",
            error_code="TRANSIENT_SYNC_FAILURE",
            error_message="timeout",
            retriable=True,
            payload_json={
                "protocol_version": 2,
                "idempotency_key": "retry-idem",
                "project": {"code": "XM-R", "name": "N"},
                "model_key": "m",
                "source_version": "v",
                "components": [],
            },
        )
        db.add(failure)
        db.commit()

    def override_db():
        with Session() as db:
            yield db

    subject = CurrentSubject(
        identity_user_id="u",
        tenant_id="tenant-retry",
        membership_id="m",
        session_id="s",
        client_id="su-plugin",
        client_type="plugin",
        subject_scope="tenant",
        roles=[],
        permissions=["quantity:ingest"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = lambda: subject
    try:
        response = TestClient(app).post("/api/v1/su/quantities/failures/retry-failure/retry")
        assert response.status_code == 200
        with Session() as db:
            assert db.get(QuantitySyncFailure, "retry-failure").retriable is False
    finally:
        app.dependency_overrides.clear()
