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
from app.main import app


@dataclass
class AdminConfigRouteContext:
    client: TestClient
    session_factory: Callable[[], Session]


@pytest.fixture
def context() -> Generator[AdminConfigRouteContext, None, None]:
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
        admin_api_token="fixed-admin-token",
        admin_local_username="local-admin",
        admin_local_password="local-admin-password",
        daily_free_quota=3,
        render_job_queue_backend="inline",
        ai_renderer_mode="mock",
        render_job_expire_after_minutes=45,
        render_job_expiry_check_interval_seconds=120,
        wechat_subscribe_message_enabled=True,
    )
    try:
        yield AdminConfigRouteContext(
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


def create_admin(
    session_factory: Callable[[], Session],
    *,
    admin_id: str,
    username: str,
    role: str,
) -> None:
    with session_factory() as session:
        session.add(
            db_models.AdminUser(
                id=admin_id,
                tenant_id="system_default",
                username=username,
                password_hash=hash_password("local-admin-password"),
                display_name=username,
                role=role,
                active=True,
            )
        )
        session.commit()


def test_get_admin_configs_returns_settings_defaults(context: AdminConfigRouteContext) -> None:
    headers = admin_login_headers(context.client)

    quota_response = context.client.get("/api/v1/admin/config/quota", headers=headers)
    rendering_response = context.client.get("/api/v1/admin/config/rendering", headers=headers)
    feature_flags_response = context.client.get(
        "/api/v1/admin/config/feature-flags",
        headers=headers,
    )

    assert quota_response.status_code == 200
    assert quota_response.json() == {"daily_free_quota": 3}
    assert rendering_response.status_code == 200
    assert rendering_response.json() == {
        "render_job_queue_backend": "inline",
        "ai_renderer_mode": "mock",
        "render_job_expire_after_minutes": 45,
        "render_job_expiry_check_interval_seconds": 120,
    }
    assert feature_flags_response.status_code == 200
    assert feature_flags_response.json() == {
        "consult_lead_enabled": True,
        "render_retry_enabled": True,
        "wechat_subscribe_message_enabled": True,
    }


def test_patch_quota_config_saves_value_and_writes_audit(
    context: AdminConfigRouteContext,
) -> None:
    headers = admin_login_headers(context.client)

    response = context.client.patch(
        "/api/v1/admin/config/quota",
        headers=headers,
        json={"daily_free_quota": 8},
    )

    assert response.status_code == 200
    assert response.json() == {"daily_free_quota": 8}
    with context.session_factory() as session:
        saved_config = session.scalar(
            select(db_models.AdminConfig).where(db_models.AdminConfig.key == "quota")
        )
        audit_event = session.scalar(select(db_models.AdminAuditEvent))

    assert saved_config is not None
    assert saved_config.tenant_id == "system_default"
    assert saved_config.value_json == {"daily_free_quota": 8}
    assert saved_config.updated_by_admin_user_id == "admin-local"
    assert audit_event is not None
    assert audit_event.action == "admin_config.update"
    assert audit_event.target_type == "admin_config"
    assert audit_event.target_id == "quota"
    assert audit_event.metadata_json == {"fields": {"daily_free_quota": 8}}


def test_patch_rendering_config_preserves_unspecified_fields(
    context: AdminConfigRouteContext,
) -> None:
    headers = admin_login_headers(context.client)

    first_response = context.client.patch(
        "/api/v1/admin/config/rendering",
        headers=headers,
        json={
            "render_job_queue_backend": "celery",
            "ai_renderer_mode": "openai",
            "render_job_expire_after_minutes": 90,
            "render_job_expiry_check_interval_seconds": 60,
        },
    )
    second_response = context.client.patch(
        "/api/v1/admin/config/rendering",
        headers=headers,
        json={"render_job_queue_backend": "noop"},
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert second_response.json() == {
        "render_job_queue_backend": "noop",
        "ai_renderer_mode": "openai",
        "render_job_expire_after_minutes": 90,
        "render_job_expiry_check_interval_seconds": 60,
    }


@pytest.mark.parametrize(
    "payload",
    [
        {"render_job_queue_backend": "noop"},
        {"render_job_queue_backend": "inline"},
        {"ai_renderer_mode": "mock"},
    ],
)
def test_production_rejects_local_only_rendering_config_updates(
    context: AdminConfigRouteContext,
    payload: dict[str, str],
) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(
        environment="production",
        admin_api_token=None,
        admin_local_username="local-admin",
        admin_local_password="local-admin-password",
        wechat_mock_mode=False,
        kujiale_mode="real",
        ai_renderer_mode="openai",
        render_job_queue_backend="celery",
        object_storage_backend="s3",
    )
    headers = admin_login_headers(context.client)

    response = context.client.patch(
        "/api/v1/admin/config/rendering",
        headers=headers,
        json=payload,
    )

    assert response.status_code == 400
    assert "production" in response.json()["detail"].lower()


def test_patch_feature_flags_config_saves_value(
    context: AdminConfigRouteContext,
) -> None:
    headers = admin_login_headers(context.client)

    response = context.client.patch(
        "/api/v1/admin/config/feature-flags",
        headers=headers,
        json={
            "consult_lead_enabled": False,
            "render_retry_enabled": False,
            "wechat_subscribe_message_enabled": False,
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "consult_lead_enabled": False,
        "render_retry_enabled": False,
        "wechat_subscribe_message_enabled": False,
    }
    with context.session_factory() as session:
        saved_config = session.scalar(
            select(db_models.AdminConfig).where(db_models.AdminConfig.key == "feature_flags")
        )
        audit_event = session.scalar(
            select(db_models.AdminAuditEvent).where(
                db_models.AdminAuditEvent.target_id == "feature_flags"
            )
        )

    assert saved_config is not None
    assert saved_config.value_json == {
        "consult_lead_enabled": False,
        "render_retry_enabled": False,
        "wechat_subscribe_message_enabled": False,
    }
    assert audit_event is not None
    assert audit_event.metadata_json == {
        "fields": {
            "consult_lead_enabled": False,
            "render_retry_enabled": False,
            "wechat_subscribe_message_enabled": False,
        }
    }


def test_read_only_admin_can_get_but_cannot_patch_config(
    context: AdminConfigRouteContext,
) -> None:
    create_admin(
        context.session_factory,
        admin_id="admin-read-only",
        username="readonly",
        role="read-only",
    )
    headers = admin_login_headers(context.client, "readonly", "local-admin-password")

    get_response = context.client.get("/api/v1/admin/config/quota", headers=headers)
    patch_response = context.client.patch(
        "/api/v1/admin/config/quota",
        headers=headers,
        json={"daily_free_quota": 9},
    )

    assert get_response.status_code == 200
    assert patch_response.status_code == 403


def test_config_admin_can_patch_config(context: AdminConfigRouteContext) -> None:
    create_admin(
        context.session_factory,
        admin_id="admin-config",
        username="config-admin",
        role="config-admin",
    )
    headers = admin_login_headers(context.client, "config-admin", "local-admin-password")

    response = context.client.patch(
        "/api/v1/admin/config/quota",
        headers=headers,
        json={"daily_free_quota": 5},
    )

    assert response.status_code == 200
    assert response.json() == {"daily_free_quota": 5}


def test_fixed_token_fallback_can_patch_config_with_placeholder_admin(
    context: AdminConfigRouteContext,
) -> None:
    response = context.client.patch(
        "/api/v1/admin/config/quota",
        headers={"Authorization": "Bearer fixed-admin-token"},
        json={"daily_free_quota": 6},
    )

    assert response.status_code == 200
    with context.session_factory() as session:
        saved_config = session.scalar(
            select(db_models.AdminConfig).where(db_models.AdminConfig.key == "quota")
        )
        placeholder = session.get(db_models.AdminUser, "local-admin")
        audit_event = session.scalar(select(db_models.AdminAuditEvent))

    assert saved_config is not None
    assert saved_config.updated_by_admin_user_id is None
    assert placeholder is not None
    assert placeholder.active is False
    assert audit_event is not None
    assert audit_event.admin_user_id == "local-admin"


def test_audit_failure_rolls_back_config_update(
    context: AdminConfigRouteContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = admin_login_headers(context.client)

    def fail_record_event(*_args, **_kwargs):
        raise RuntimeError("audit failed")

    monkeypatch.setattr(AdminAuditService, "record_event", fail_record_event)

    with pytest.raises(RuntimeError, match="audit failed"):
        context.client.patch(
            "/api/v1/admin/config/quota",
            headers=headers,
            json={"daily_free_quota": 11},
        )

    with context.session_factory() as session:
        saved_config = session.scalar(
            select(db_models.AdminConfig).where(db_models.AdminConfig.key == "quota")
        )

    assert saved_config is None
