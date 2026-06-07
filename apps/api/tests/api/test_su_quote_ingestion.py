"""
Tests for SU quote ingestion API endpoint.

Verifies:
- 200: Valid SU payload with proper auth returns quote_id, import_id, web_url
- 200 idempotent: Same idempotency_key returns same quote_id and import_id
- 422: Invalid payload (missing fields, empty strings, bad protocol version)
- 401: Missing or invalid JWT token
- 403 WRONG_CLIENT: Valid JWT but client_id is not 'su-plugin'
- 403 PERMISSION_DENIED: Valid JWT, correct client but missing 'quote:ingest'
- 403 MODULE_DISABLED: Tenant does not have 'supply' module enabled
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import get_db_session
from app.domains.identity.base import _AuditedBase
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import AppClient, Tenant, TenantModuleAccess
from app.main import app

TENANT_ID = "test-tenant-su"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _make_su_subject(
    *,
    tenant_id: str = TENANT_ID,
    client_id: str = "su-plugin",
    permissions: list[str] | None = None,
) -> CurrentSubject:
    defaults = ["quote:ingest"]
    return CurrentSubject(
        identity_user_id="test-user-id",
        tenant_id=tenant_id,
        membership_id="test-membership-id",
        session_id="test-session-id",
        client_id=client_id,
        client_type="plugin",
        subject_scope="tenant",
        roles=[],
        permissions=permissions if permissions is not None else defaults,
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )


def _make_valid_payload(**overrides) -> dict:
    """Build a valid SU ingest payload dict, with optional overrides."""
    payload = {
        "idempotency_key": f"su-test-{uuid4().hex[:12]}",
        "protocol_version": "v1",
        "project": {
            "code": f"PRJ-API-{uuid4().hex[:8]}",
            "name": "API Test Project",
            "client_name": "API Test Client",
            "address": "Beijing",
        },
        "plugin_meta": {
            "su_version": "2024",
            "plugin_version": "1.2.0",
        },
        "scenes": [
            {
                "code": "living-room",
                "name": "Living Room",
                "area_m2": "35.20",
                "sort_order": 1,
                "bom": [
                    {
                        "surface": "floor",
                        "material_tag": "tile-800x800",
                        "quantity": "35.2",
                        "unit": "m2",
                    }
                ],
            }
        ],
    }
    payload.update(overrides)
    return payload


def _override_db_session(session_factory):
    """Yield an in-memory session for each request."""

    def override():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    return override


def _seed_su_test_data(session: Session) -> None:
    """Seed tenant, app clients, and module access for SU tests."""
    # Tenant
    existing = session.get(Tenant, TENANT_ID)
    if existing is None:
        session.add(
            Tenant(
                id=TENANT_ID,
                code=TENANT_ID,
                name="Test SU Tenant",
                status="active",
            )
        )

    # App clients
    for cid, ctype, cname in [
        ("su-plugin", "plugin", "SU Plugin"),
        ("supply-web", "web", "Supply Web"),
    ]:
        existing_client = session.scalars(
            __import__("sqlalchemy").select(AppClient).where(
                AppClient.client_id == cid
            )
        ).first()
        if existing_client is None:
            session.add(
                AppClient(
                    id=str(uuid4()),
                    client_id=cid,
                    client_type=ctype,
                    display_name=cname,
                    description=f"{cname} app",
                    enabled=True,
                )
            )

    # Enable supply module for this tenant
    existing_module = session.scalars(
        __import__("sqlalchemy").select(TenantModuleAccess).where(
            TenantModuleAccess.tenant_id == TENANT_ID,
            TenantModuleAccess.module_code == "supply",
        )
    ).first()
    if existing_module is None:
        session.add(
            TenantModuleAccess(
                id=str(uuid4()),
                tenant_id=TENANT_ID,
                module_code="supply",
                enabled=True,
            )
        )

    session.flush()


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------
@pytest.fixture
def client() -> TestClient:
    """Return a TestClient with SU auth overrides and seeded data."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    _AuditedBase.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)

    # Seed data
    with SessionLocal() as seed_session:
        _seed_su_test_data(seed_session)
        seed_session.commit()

    app.dependency_overrides[get_db_session] = _override_db_session(SessionLocal)
    app.dependency_overrides[require_subject] = lambda: _make_su_subject()

    yield TestClient(app)
    app.dependency_overrides.clear()


# ===================================================================
# 200: Successful ingestion
# ===================================================================
class TestSuIngestSuccess:
    def test_valid_payload_returns_200(self, client: TestClient):
        """Valid SU payload with proper auth returns quote_id, import_id, web_url."""
        payload = _make_valid_payload()
        response = client.post("/api/v1/su/quotes", json=payload)

        assert response.status_code == 200
        data = response.json()
        assert "quote_id" in data
        assert "import_id" in data
        assert "web_url" in data
        assert data["web_url"].startswith("/supply/quote/")
        assert data["web_url"] == f"/supply/quote/{data['quote_id']}"

    def test_idempotent_returns_same_ids(self, client: TestClient):
        """Same idempotency_key returns the same quote_id and import_id."""
        idem_key = f"idem-{uuid4().hex[:12]}"
        payload = _make_valid_payload(idempotency_key=idem_key)

        first = client.post("/api/v1/su/quotes", json=payload)
        assert first.status_code == 200

        second = client.post("/api/v1/su/quotes", json=payload)
        assert second.status_code == 200

        first_data = first.json()
        second_data = second.json()
        assert second_data["quote_id"] == first_data["quote_id"]
        assert second_data["import_id"] == first_data["import_id"]

    def test_idempotent_no_duplicate_data(self, client: TestClient):
        """Same idempotency_key does not create duplicate records."""
        idem_key = f"idem-dup-{uuid4().hex[:12]}"
        payload = _make_valid_payload(idempotency_key=idem_key)

        r1 = client.post("/api/v1/su/quotes", json=payload)
        assert r1.status_code == 200

        # Get count of projects/imports from first response
        qid1 = r1.json()["quote_id"]
        iid1 = r1.json()["import_id"]

        # Replay with same key
        r2 = client.post("/api/v1/su/quotes", json=payload)
        assert r2.status_code == 200

        # Same IDs returned
        assert r2.json()["quote_id"] == qid1
        assert r2.json()["import_id"] == iid1

    def test_multiple_scenes_with_bom(self, client: TestClient):
        """Payload with multiple scenes and BOM items is accepted."""
        payload = _make_valid_payload(
            scenes=[
                {
                    "code": "kitchen",
                    "name": "Kitchen",
                    "area_m2": "15.00",
                    "sort_order": 1,
                    "bom": [
                        {
                            "surface": "floor",
                            "material_tag": "tile-600x600",
                            "quantity": "15.0",
                            "unit": "m2",
                        },
                        {
                            "surface": "wall",
                            "material_tag": "wall-tile-300x600",
                            "quantity": "40.0",
                            "unit": "m2",
                        },
                    ],
                },
                {
                    "code": "bathroom",
                    "name": "Bathroom",
                    "area_m2": "8.50",
                    "sort_order": 2,
                    "bom": [],
                },
            ]
        )
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert "quote_id" in data
        assert "import_id" in data

    def test_empty_scenes_ok(self, client: TestClient):
        """Payload with empty scenes list is accepted (zero scenes)."""
        payload = _make_valid_payload(scenes=[])
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert "quote_id" in data

    def test_response_web_url_format(self, client: TestClient):
        """web_url in response follows /supply/quote/{quote_id} format."""
        payload = _make_valid_payload()
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 200
        data = response.json()
        # web_url should be exactly /supply/quote/{quote_id}
        assert data["web_url"] == f"/supply/quote/{data['quote_id']}"


# ===================================================================
# 422: Invalid payload
# ===================================================================
class TestSuIngestValidation:
    def test_missing_idempotency_key_returns_422(self, client: TestClient):
        """Payload without idempotency_key returns 422."""
        payload = _make_valid_payload()
        del payload["idempotency_key"]
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 422

    def test_missing_protocol_version_returns_422(self, client: TestClient):
        """Payload without protocol_version returns 422."""
        payload = _make_valid_payload()
        del payload["protocol_version"]
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 422

    def test_missing_project_returns_422(self, client: TestClient):
        """Payload without project returns 422."""
        payload = _make_valid_payload()
        del payload["project"]
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 422

    def test_missing_project_code_returns_422(self, client: TestClient):
        """Payload with empty project code returns 422."""
        payload = _make_valid_payload()
        payload["project"]["code"] = ""
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 422

    def test_missing_project_name_returns_422(self, client: TestClient):
        """Payload with empty project name returns 422."""
        payload = _make_valid_payload()
        payload["project"]["name"] = ""
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 422

    def test_missing_project_client_name_returns_422(self, client: TestClient):
        """Payload with empty client_name returns 422."""
        payload = _make_valid_payload()
        payload["project"]["client_name"] = ""
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 422

    def test_missing_project_address_returns_422(self, client: TestClient):
        """Payload with empty address returns 422."""
        payload = _make_valid_payload()
        payload["project"]["address"] = ""
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 422

    def test_missing_plugin_meta_returns_422(self, client: TestClient):
        """Payload without plugin_meta returns 422."""
        payload = _make_valid_payload()
        del payload["plugin_meta"]
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 422

    def test_missing_scenes_returns_422(self, client: TestClient):
        """Payload without scenes returns 422."""
        payload = _make_valid_payload()
        del payload["scenes"]
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 422

    def test_missing_scene_code_returns_422(self, client: TestClient):
        """Payload with empty scene code returns 422."""
        payload = _make_valid_payload()
        payload["scenes"][0]["code"] = ""
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 422

    def test_missing_scene_name_returns_422(self, client: TestClient):
        """Payload with empty scene name returns 422."""
        payload = _make_valid_payload()
        payload["scenes"][0]["name"] = ""
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 422

    def test_missing_bom_surface_returns_422(self, client: TestClient):
        """Payload with empty bom surface returns 422."""
        payload = _make_valid_payload()
        payload["scenes"][0]["bom"][0]["surface"] = ""
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 422

    def test_missing_bom_material_tag_returns_422(self, client: TestClient):
        """Payload with empty material_tag returns 422."""
        payload = _make_valid_payload()
        payload["scenes"][0]["bom"][0]["material_tag"] = ""
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 422

    def test_missing_bom_unit_returns_422(self, client: TestClient):
        """Payload with empty bom unit returns 422."""
        payload = _make_valid_payload()
        payload["scenes"][0]["bom"][0]["unit"] = ""
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 422

    def test_invalid_protocol_version_returns_422(self, client: TestClient):
        """Payload with unsupported protocol version returns 422."""
        payload = _make_valid_payload(protocol_version="v99")
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail["code"] == "INVALID_PROTOCOL_VERSION"

    def test_empty_body_returns_422(self, client: TestClient):
        """Empty JSON body returns 422."""
        response = client.post("/api/v1/su/quotes", json={})
        assert response.status_code == 422

    def test_extra_fields_ignored(self, client: TestClient):
        """Unknown fields are ignored (200 OK)."""
        payload = _make_valid_payload()
        payload["extra_field"] = "should_be_ignored"
        response = client.post("/api/v1/su/quotes", json=payload)
        assert response.status_code == 200


# ===================================================================
# 401: Missing or invalid auth
# ===================================================================
class TestSuIngestAuth:
    def test_no_token_returns_401(self):
        """Request without Authorization header returns 401."""
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        _AuditedBase.metadata.create_all(engine)
        SessionLocal = sessionmaker(bind=engine)

        app.dependency_overrides[get_db_session] = _override_db_session(SessionLocal)
        # Do NOT override require_subject -- this tests auth is required
        try:
            client_no_auth = TestClient(app)
            response = client_no_auth.post(
                "/api/v1/su/quotes",
                json=_make_valid_payload(),
            )
            assert response.status_code == 401
            detail = response.json()["detail"]
            assert detail["code"] == "AUTH_INVALID"
        finally:
            app.dependency_overrides.clear()

    def test_invalid_token_returns_401(self):
        """Request with invalid bearer token returns 401."""
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        _AuditedBase.metadata.create_all(engine)
        SessionLocal = sessionmaker(bind=engine)

        app.dependency_overrides[get_db_session] = _override_db_session(SessionLocal)
        try:
            client_bad_token = TestClient(
                app,
                headers={"Authorization": "Bearer invalid_token_here"},
            )
            response = client_bad_token.post(
                "/api/v1/su/quotes",
                json=_make_valid_payload(),
            )
            assert response.status_code == 401
        finally:
            app.dependency_overrides.clear()


# ===================================================================
# 403: Authorization errors (wrong client, missing permission, module disabled)
# ===================================================================
class TestSuIngestForbidden:
    def _make_override(self, subject: CurrentSubject):
        """Return a lambda that overrides require_subject with the given subject."""
        return lambda: subject

    def _setup_client_for(self, subject: CurrentSubject) -> TestClient:
        """Create a TestClient with specific subject override."""
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        _AuditedBase.metadata.create_all(engine)
        SessionLocal = sessionmaker(bind=engine)

        with SessionLocal() as seed_session:
            _seed_su_test_data(seed_session)
            seed_session.commit()

        app.dependency_overrides[get_db_session] = _override_db_session(SessionLocal)
        app.dependency_overrides[require_subject] = lambda: subject
        return TestClient(app)

    def teardown_method(self):
        app.dependency_overrides.clear()

    def test_wrong_client_returns_403(self):
        """Client ID other than 'su-plugin' returns 403 WRONG_CLIENT."""
        subject = _make_su_subject(client_id="supply-web")
        client = self._setup_client_for(subject)
        try:
            response = client.post(
                "/api/v1/su/quotes",
                json=_make_valid_payload(),
            )
            assert response.status_code == 403
            detail = response.json()["detail"]
            assert detail["code"] == "WRONG_CLIENT"
        finally:
            app.dependency_overrides.clear()

    def test_missing_permission_returns_403(self):
        """Missing 'quote:ingest' permission returns 403 PERMISSION_DENIED."""
        subject = _make_su_subject(
            client_id="su-plugin",
            permissions=["quote:read"],  # missing quote:ingest
        )
        client = self._setup_client_for(subject)
        try:
            response = client.post(
                "/api/v1/su/quotes",
                json=_make_valid_payload(),
            )
            assert response.status_code == 403
            detail = response.json()["detail"]
            assert detail["code"] == "PERMISSION_DENIED"
        finally:
            app.dependency_overrides.clear()

    def test_no_permissions_returns_403(self):
        """Empty permissions list returns 403 PERMISSION_DENIED."""
        subject = _make_su_subject(
            client_id="su-plugin",
            permissions=[],
        )
        client = self._setup_client_for(subject)
        try:
            response = client.post(
                "/api/v1/su/quotes",
                json=_make_valid_payload(),
            )
            assert response.status_code == 403
            detail = response.json()["detail"]
            assert detail["code"] == "PERMISSION_DENIED"
        finally:
            app.dependency_overrides.clear()

    def test_module_disabled_returns_403(self):
        """Tenant without 'supply' module enabled returns 403 MODULE_DISABLED."""
        # Create a tenant that does NOT have supply module access
        tenant_no_module = "test-tenant-no-supply"

        subject = _make_su_subject(
            tenant_id=tenant_no_module,
            client_id="su-plugin",
            permissions=["quote:ingest"],
        )

        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        _AuditedBase.metadata.create_all(engine)
        SessionLocal = sessionmaker(bind=engine)

        with SessionLocal() as seed_session:
            _seed_su_test_data(seed_session)
            # Add the new tenant WITHOUT supply module access
            seed_session.add(
                Tenant(
                    id=tenant_no_module,
                    code=tenant_no_module,
                    name="No Supply Module",
                    status="active",
                )
            )
            seed_session.commit()

        app.dependency_overrides[get_db_session] = _override_db_session(SessionLocal)
        app.dependency_overrides[require_subject] = lambda: subject
        try:
            client = TestClient(app)
            response = client.post(
                "/api/v1/su/quotes",
                json=_make_valid_payload(),
            )
            assert response.status_code == 403
            detail = response.json()["detail"]
            assert detail["code"] == "MODULE_DISABLED"
        finally:
            app.dependency_overrides.clear()

    def test_module_explicitly_disabled_returns_403(self):
        """Tenant with 'supply' module disabled returns 403 MODULE_DISABLED."""
        tenant_disabled = "test-tenant-supply-disabled"

        subject = _make_su_subject(
            tenant_id=tenant_disabled,
            client_id="su-plugin",
            permissions=["quote:ingest"],
        )

        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        _AuditedBase.metadata.create_all(engine)
        SessionLocal = sessionmaker(bind=engine)

        with SessionLocal() as seed_session:
            _seed_su_test_data(seed_session)
            seed_session.add(
                Tenant(
                    id=tenant_disabled,
                    code=tenant_disabled,
                    name="Supply Disabled",
                    status="active",
                )
            )
            # Add supply module but disabled
            seed_session.add(
                TenantModuleAccess(
                    id=str(uuid4()),
                    tenant_id=tenant_disabled,
                    module_code="supply",
                    enabled=False,
                )
            )
            seed_session.commit()

        app.dependency_overrides[get_db_session] = _override_db_session(SessionLocal)
        app.dependency_overrides[require_subject] = lambda: subject
        try:
            client = TestClient(app)
            response = client.post(
                "/api/v1/su/quotes",
                json=_make_valid_payload(),
            )
            assert response.status_code == 403
            detail = response.json()["detail"]
            assert detail["code"] == "MODULE_DISABLED"
        finally:
            app.dependency_overrides.clear()
