"""
Route tests for member session endpoints with cross-tenant isolation.

Verifies: path tenant_id must match subject tenant_id (404 otherwise).
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import AppClient, Tenant
from app.main import app

TENANT_A = "tenant-a-sessions"
TENANT_B = "tenant-b-sessions"


def _make_subject(
    *,
    tenant_id: str = TENANT_A,
    permissions: list[str] | None = None,
) -> CurrentSubject:
    if permissions is None:
        permissions = ["tenant:member:manage"]
    return CurrentSubject(
        identity_user_id="test-user-sessions",
        tenant_id=tenant_id,
        membership_id="test-membership-sessions",
        session_id="test-session-sessions",
        client_id="supply-web",
        client_type="web",
        subject_scope="tenant",
        roles=[],
        permissions=permissions,
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )


@pytest.fixture
def client() -> TestClient:
    """Return a TestClient with overridden auth, seeded with two tenants."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    _AuditedBase.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as s:
        for tid in [TENANT_A, TENANT_B]:
            if s.get(Tenant, tid) is None:
                s.add(Tenant(id=tid, code=tid, name=f"Tenant {tid}", status="active"))
        if not s.get(AppClient, "supply-web"):
            s.add(AppClient(
                id=str(uuid4()), client_id="supply-web", client_type="web",
                display_name="Supply Web", description="", enabled=True,
            ))
        s.commit()

    def _override_session():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db_session] = _override_session
    app.dependency_overrides[require_subject] = lambda: _make_subject()

    yield TestClient(app)
    app.dependency_overrides.clear()


class TestMemberSessionsCrossTenant:
    def test_list_returns_404_for_other_tenant(self, client: TestClient):
        """Path tenant_id != subject tenant_id → 404."""
        resp = client.get(
            f"/api/v1/identity/tenants/{TENANT_B}/sessions?member_id=test",
        )
        assert resp.status_code == 404

    def test_revoke_returns_404_for_other_tenant(self, client: TestClient):
        """Path tenant_id != subject tenant_id on revoke → 404."""
        resp = client.delete(
            f"/api/v1/identity/tenants/{TENANT_B}/sessions/test-session-id",
        )
        assert resp.status_code == 404

    def test_list_returns_200_for_same_tenant(self, client: TestClient):
        """Path tenant_id == subject tenant_id → allowed (may 200 or empty)."""
        resp = client.get(
            f"/api/v1/identity/tenants/{TENANT_A}/sessions?member_id=test",
        )
        # No sessions seeded, so expect 200 with empty list
        assert resp.status_code == 200
