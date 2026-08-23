from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import TenantModuleAccess
from app.domains.styles.seed import seed_default_style_templates
from app.main import app


def _make_admin_subject() -> CurrentSubject:
    return CurrentSubject(
        identity_user_id="admin-user-id",
        tenant_id=DEFAULT_TENANT_ID,
        membership_id="admin-membership-id",
        session_id="admin-session-id",
        client_id="admin-web",
        client_type="web",
        subject_scope="tenant",
        roles=[],
        permissions=["admin:read", "admin:config:write"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_db_session() -> Generator[Session, None, None]:
        session = session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    with session_factory() as seed_session:
        seed_default_style_templates(seed_session)
        for code in ("render", "ops"):
            seed_session.add(
                TenantModuleAccess(
                    id=f"mod-{code}",
                    tenant_id=DEFAULT_TENANT_ID,
                    module_code=code,
                    enabled=True,
                )
            )
        seed_session.commit()

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[require_subject] = _make_admin_subject
    app.dependency_overrides[get_settings] = lambda: Settings(
        admin_local_username="local-admin",
        admin_local_password="local-admin-password"
    )
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_list_style_templates_returns_enabled_templates(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/style-templates")

    assert response.status_code == 200
    payload = response.json()
    assert [template["code"] for template in payload] == [
        "modern_minimal",
        "warm_wood",
        "light_luxury",
    ]
    assert payload[0]["id"] == "style-modern-minimal"
    assert payload[0]["name"] == "现代简约"


def test_public_list_excludes_prompt_config_and_disabled_templates(
    client: TestClient,
) -> None:
    patch = client.patch(
        "/api/v1/admin/style-templates/style-warm-wood",
        json={"enabled": False},
    )
    assert patch.status_code == 200

    response = client.get("/api/v1/style-templates")

    assert response.status_code == 200
    payload = response.json()
    assert [template["code"] for template in payload] == [
        "modern_minimal",
        "light_luxury",
    ]
    for template in payload:
        assert "prompt_config" not in template
        assert "enabled" not in template


def test_public_patch_endpoint_removed(client: TestClient) -> None:
    response = client.patch(
        "/api/v1/style-templates/style-modern-minimal",
        json={"name": "x"},
    )

    # 公开 PATCH 已删除：FastAPI 路由不存在时返回 404
    assert response.status_code == 404


