from collections.abc import Callable, Generator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db import models as db_models
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.admin.audit import AdminAuditService
from app.domains.admin.auth import hash_password
from app.domains.rendering.schemas import RenderSceneStatus
from app.main import app
from tests.api.test_lead_routes import create_render_job, submit_lead
from tests.api.test_scene_retry_routes import mark_first_scene_failed


@dataclass
class AdminAuthRouteContext:
    client: TestClient
    session_factory: Callable[[], Session]


@pytest.fixture
def context() -> Generator[AdminAuthRouteContext, None, None]:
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
        finally:
            session.close()

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_settings] = lambda: Settings(
        admin_api_token=None,
        admin_local_username="local-admin",
        admin_local_password="local-admin-password",
    )
    try:
        yield AdminAuthRouteContext(
            client=TestClient(app),
            session_factory=session_factory,
        )
    finally:
        app.dependency_overrides.clear()


def admin_login_headers(
    client: TestClient,
    username: str = "local-admin",
    password: str = "local-admin-password",
) -> dict[str, str]:
    response = client.post(
        "/api/v1/admin/auth/login",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['session_token']}"}


def mock_user_login(client: TestClient, openid: str = "mock-openid-admin-auth") -> dict:
    response = client.post(
        "/api/v1/auth/mock-wechat-login",
        json={"openid": openid},
    )
    assert response.status_code == 200
    return response.json()


def test_admin_login_returns_session_and_current_admin(
    context: AdminAuthRouteContext,
) -> None:
    login_response = context.client.post(
        "/api/v1/admin/auth/login",
        json={"username": "local-admin", "password": "local-admin-password"},
    )

    assert login_response.status_code == 200
    login_payload = login_response.json()
    assert login_payload["admin"]["username"] == "local-admin"
    assert login_payload["admin"]["role"] == "super-admin"
    assert login_payload["admin"]["tenant_id"] == "system_default"
    assert login_payload["session_token"]

    me_response = context.client.get(
        "/api/v1/admin/auth/me",
        headers={"Authorization": f"Bearer {login_payload['session_token']}"},
    )

    assert me_response.status_code == 200
    assert me_response.json() == login_payload["admin"]


def test_admin_login_rejects_invalid_password(context: AdminAuthRouteContext) -> None:
    response = context.client.post(
        "/api/v1/admin/auth/login",
        json={"username": "local-admin", "password": "wrong-password"},
    )

    assert response.status_code == 401


def test_admin_login_requires_explicit_local_password(context: AdminAuthRouteContext) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(
        admin_api_token=None,
        admin_local_username="local-admin",
        admin_local_password=None,
    )

    response = context.client.post(
        "/api/v1/admin/auth/login",
        json={"username": "local-admin", "password": "local-admin-password"},
    )

    assert response.status_code == 401


def test_read_only_admin_can_access_read_routes_but_not_high_risk_routes(
    context: AdminAuthRouteContext,
) -> None:
    with context.session_factory() as session:
        admin = db_models.AdminUser(
            id="admin-read-only",
            tenant_id="system_default",
            username="readonly",
            password_hash=hash_password("local-admin-password"),
            display_name="只读管理员",
            role="read-only",
            active=True,
        )
        session.add(admin)
        session.commit()

    headers = admin_login_headers(context.client, "readonly", "local-admin-password")
    user_session = mock_user_login(context.client)
    job = create_render_job(context.client, user_session)
    lead = submit_lead(context.client, user_session, job["id"])
    failed_scene_id, _ = mark_first_scene_failed(context.session_factory, job["id"])

    read_response = context.client.get("/api/v1/admin/leads", headers=headers)
    lead_update_response = context.client.patch(
        f"/api/v1/admin/leads/{lead['id']}",
        headers=headers,
        json={"status": "contacted"},
    )
    retry_response = context.client.post(
        f"/api/v1/admin/render-scenes/{failed_scene_id}/retry",
        headers=headers,
    )
    style_response = context.client.patch(
        "/api/v1/admin/style-templates/style-modern-minimal",
        headers=headers,
        json={"name": "现代简约更新"},
    )

    assert read_response.status_code == 200
    assert lead_update_response.status_code == 403
    assert retry_response.status_code == 403
    assert style_response.status_code == 403


def test_role_authorized_high_risk_routes_write_audit_events(
    context: AdminAuthRouteContext,
) -> None:
    user_session = mock_user_login(context.client)
    job = create_render_job(context.client, user_session)
    lead = submit_lead(context.client, user_session, job["id"])
    failed_scene_id, _ = mark_first_scene_failed(context.session_factory, job["id"])
    headers = admin_login_headers(context.client)

    lead_update_response = context.client.patch(
        f"/api/v1/admin/leads/{lead['id']}",
        headers=headers,
        json={"status": "contacted", "follow_up_note": "已联系"},
    )
    retry_response = context.client.post(
        f"/api/v1/admin/render-scenes/{failed_scene_id}/retry",
        headers=headers,
    )
    style_response = context.client.patch(
        "/api/v1/admin/style-templates/style-warm-wood",
        headers=headers,
        json={"enabled": False},
    )

    assert lead_update_response.status_code == 200
    assert retry_response.status_code == 200
    assert style_response.status_code == 200

    with context.session_factory() as session:
        events = session.scalars(
            select(db_models.AdminAuditEvent).order_by(db_models.AdminAuditEvent.created_at)
        ).all()

    assert [(event.action, event.target_type) for event in events] == [
        ("lead.update", "lead"),
        ("render_scene.retry", "render_scene"),
        ("style_template.update", "style_template"),
    ]
    assert [event.tenant_id for event in events] == ["system_default"] * 3


def test_fallback_audit_placeholder_does_not_block_local_admin_login(
    context: AdminAuthRouteContext,
) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(
        admin_api_token="local-admin-token",
        admin_local_username="local-admin",
        admin_local_password="local-admin-password",
    )
    user_session = mock_user_login(context.client, "mock-openid-admin-auth-fallback")
    job = create_render_job(context.client, user_session)
    lead = submit_lead(context.client, user_session, job["id"])

    update_response = context.client.patch(
        f"/api/v1/admin/leads/{lead['id']}",
        headers={"Authorization": "Bearer local-admin-token"},
        json={"status": "contacted"},
    )
    login_response = context.client.post(
        "/api/v1/admin/auth/login",
        json={"username": "local-admin", "password": "local-admin-password"},
    )

    assert update_response.status_code == 200
    assert login_response.status_code == 200


def test_audit_failure_rolls_back_high_risk_route_changes(
    context: AdminAuthRouteContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_session = mock_user_login(context.client, "mock-openid-admin-auth-audit-failure")
    job = create_render_job(context.client, user_session)
    lead = submit_lead(context.client, user_session, job["id"])
    failed_scene_id, _ = mark_first_scene_failed(context.session_factory, job["id"])
    headers = admin_login_headers(context.client)

    def fail_record_event(*_args, **_kwargs):
        raise RuntimeError("audit failed")

    monkeypatch.setattr(AdminAuditService, "record_event", fail_record_event)

    with pytest.raises(RuntimeError, match="audit failed"):
        context.client.patch(
            f"/api/v1/admin/leads/{lead['id']}",
            headers=headers,
            json={"status": "contacted", "follow_up_note": "已联系"},
        )
    with pytest.raises(RuntimeError, match="audit failed"):
        context.client.post(
            f"/api/v1/admin/render-scenes/{failed_scene_id}/retry",
            headers=headers,
        )
    with pytest.raises(RuntimeError, match="audit failed"):
        context.client.patch(
            "/api/v1/admin/style-templates/style-warm-wood",
            headers=headers,
            json={"enabled": False},
        )

    with context.session_factory() as session:
        saved_lead = session.get(db_models.ConsultLead, lead["id"])
        followups = session.scalars(
            select(db_models.ConsultLeadFollowUp).where(
                db_models.ConsultLeadFollowUp.lead_id == lead["id"]
            )
        ).all()
        scene = session.get(db_models.RenderScene, failed_scene_id)
        template = session.get(db_models.StyleTemplate, "style-warm-wood")

    assert saved_lead is not None
    assert saved_lead.status == "new"
    assert followups == []
    assert scene is not None
    assert scene.status == RenderSceneStatus.FAILED.value
    assert scene.retry_count == 0
    assert template is not None
    assert template.enabled is True
