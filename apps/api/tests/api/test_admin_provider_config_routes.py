import json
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
from app.domains.admin.auth import hash_password
from app.main import app

AI_KEY_INITIAL = "alpha-ai-token"
AI_KEY_RESET = "beta-ai-token"
AI_KEY_TEMPORARY = "gamma-ai-token"
KUJIALE_APP_KEY = "delta-kujiale-token"
KUJIALE_SECRET_INITIAL = "epsilon-kujiale-token"
KUJIALE_SECRET_RESET = "zeta-kujiale-token"


@dataclass
class AdminProviderConfigRouteContext:
    client: TestClient
    session_factory: Callable[[], Session]


@pytest.fixture
def context() -> Generator[AdminProviderConfigRouteContext, None, None]:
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
        kujiale_mode="mock",
        ai_renderer_mode="mock",
        openai_api_key=None,
        openai_base_url="https://compatible-provider.test/v1",
        openai_image_model="gpt-image-2",
        openai_image_size="1024x1024",
        openai_image_quality="low",
        openai_image_output_format="jpeg",
        openai_request_timeout_seconds=90.0,
    )
    try:
        yield AdminProviderConfigRouteContext(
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


def test_get_provider_configs_returns_defaults_without_secret_fields(
    context: AdminProviderConfigRouteContext,
) -> None:
    headers = admin_login_headers(context.client)

    ai_response = context.client.get(
        "/api/v1/admin/config/ai-providers",
        headers=headers,
    )
    kujiale_response = context.client.get(
        "/api/v1/admin/config/kujiale",
        headers=headers,
    )

    assert ai_response.status_code == 200
    assert ai_response.json() == {
        "ai_renderer_mode": "mock",
        "openai_base_url": "https://compatible-provider.test/v1",
        "openai_image_model": "gpt-image-2",
        "openai_image_size": "1024x1024",
        "openai_image_quality": "low",
        "openai_image_output_format": "jpeg",
        "openai_request_timeout_seconds": 90.0,
        "api_key_configured": False,
    }
    assert "api_key" not in ai_response.json()
    assert kujiale_response.status_code == 200
    assert kujiale_response.json() == {
        "kujiale_mode": "mock",
        "app_key_configured": False,
        "app_secret_configured": False,
    }
    assert "app_key" not in kujiale_response.json()
    assert "app_secret" not in kujiale_response.json()


def test_patch_ai_provider_config_preserves_fields_resets_key_and_sanitizes_audit(
    context: AdminProviderConfigRouteContext,
) -> None:
    headers = admin_login_headers(context.client)

    first_response = context.client.patch(
        "/api/v1/admin/config/ai-providers",
        headers=headers,
        json={
            "ai_renderer_mode": "openai",
            "openai_base_url": "https://token-plan.test/v1",
            "openai_image_model": "qwen-image-2.0-pro",
            "openai_image_size": "1536x1024",
            "openai_image_quality": "medium",
            "openai_image_output_format": "png",
            "openai_request_timeout_seconds": 60.0,
            "api_key": AI_KEY_INITIAL,
        },
    )
    second_response = context.client.patch(
        "/api/v1/admin/config/ai-providers",
        headers=headers,
        json={"openai_image_quality": "high", "api_key": f" {AI_KEY_RESET} "},
    )

    assert first_response.status_code == 200
    assert "api_key" not in first_response.json()
    assert second_response.status_code == 200
    assert second_response.json() == {
        "ai_renderer_mode": "openai",
        "openai_base_url": "https://token-plan.test/v1",
        "openai_image_model": "qwen-image-2.0-pro",
        "openai_image_size": "1536x1024",
        "openai_image_quality": "high",
        "openai_image_output_format": "png",
        "openai_request_timeout_seconds": 60.0,
        "api_key_configured": True,
    }
    with context.session_factory() as session:
        saved_config = session.scalar(
            select(db_models.AdminConfig).where(
                db_models.AdminConfig.key == "ai_providers"
            )
        )
        audit_events = session.scalars(
            select(db_models.AdminAuditEvent)
            .where(db_models.AdminAuditEvent.target_id == "ai_providers")
            .order_by(db_models.AdminAuditEvent.created_at)
        ).all()

    assert saved_config is not None
    assert saved_config.value_json["api_key"] == AI_KEY_RESET
    assert saved_config.updated_by_admin_user_id == "admin-local"
    assert len(audit_events) == 2
    assert audit_events[-1].action == "provider_config.update"
    assert audit_events[-1].target_type == "provider_config"
    assert audit_events[-1].target_id == "ai_providers"
    assert "api_key" not in audit_events[-1].metadata_json["changed_fields"]
    assert "api_key_configured" in audit_events[-1].metadata_json["changed_fields"]
    assert audit_events[-1].metadata_json["api_key_configured"] is True
    assert_no_secret_values(audit_events[-1].metadata_json)


def test_patch_ai_provider_config_can_clear_key(
    context: AdminProviderConfigRouteContext,
) -> None:
    headers = admin_login_headers(context.client)
    context.client.patch(
        "/api/v1/admin/config/ai-providers",
        headers=headers,
        json={"api_key": AI_KEY_TEMPORARY},
    )

    response = context.client.patch(
        "/api/v1/admin/config/ai-providers",
        headers=headers,
        json={"api_key": ""},
    )

    assert response.status_code == 200
    assert response.json()["api_key_configured"] is False
    with context.session_factory() as session:
        saved_config = session.scalar(
            select(db_models.AdminConfig).where(
                db_models.AdminConfig.key == "ai_providers"
            )
        )
    assert saved_config is not None
    assert saved_config.value_json["api_key"] is None


def test_production_rejects_mock_ai_provider_config_update(
    context: AdminProviderConfigRouteContext,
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
        "/api/v1/admin/config/ai-providers",
        headers=headers,
        json={"ai_renderer_mode": "mock"},
    )

    assert response.status_code == 400
    assert "production" in response.json()["detail"].lower()


def test_ai_provider_connection_test_uses_local_state_and_writes_sanitized_audit(
    context: AdminProviderConfigRouteContext,
) -> None:
    headers = admin_login_headers(context.client)

    mock_response = context.client.post(
        "/api/v1/admin/config/ai-providers/test",
        headers=headers,
    )
    context.client.patch(
        "/api/v1/admin/config/ai-providers",
        headers=headers,
        json={"ai_renderer_mode": "openai"},
    )
    openai_response = context.client.post(
        "/api/v1/admin/config/ai-providers/test",
        headers=headers,
    )

    assert mock_response.status_code == 200
    assert mock_response.json()["success"] is True
    assert mock_response.json()["provider"] == "ai_providers"
    assert openai_response.status_code == 200
    assert openai_response.json()["success"] is False
    assert "api key" in openai_response.json()["message"].lower()
    with context.session_factory() as session:
        audit_event = session.scalars(
            select(db_models.AdminAuditEvent)
            .where(db_models.AdminAuditEvent.action == "provider_config.test")
            .where(db_models.AdminAuditEvent.target_id == "ai_providers")
            .order_by(db_models.AdminAuditEvent.created_at)
        ).all()[-1]

    assert audit_event.target_type == "provider_config"
    assert audit_event.metadata_json["success"] is False
    assert audit_event.metadata_json["mode"] == "openai"
    assert_no_secret_values(audit_event.metadata_json)


def test_patch_kujiale_config_preserves_fields_resets_secret_and_sanitizes_audit(
    context: AdminProviderConfigRouteContext,
) -> None:
    headers = admin_login_headers(context.client)

    first_response = context.client.patch(
        "/api/v1/admin/config/kujiale",
        headers=headers,
        json={
            "kujiale_mode": "real",
            "app_key": f" {KUJIALE_APP_KEY} ",
            "app_secret": KUJIALE_SECRET_INITIAL,
        },
    )
    second_response = context.client.patch(
        "/api/v1/admin/config/kujiale",
        headers=headers,
        json={"app_secret": f" {KUJIALE_SECRET_RESET} "},
    )

    assert first_response.status_code == 200
    assert "app_secret" not in first_response.json()
    assert second_response.status_code == 200
    assert second_response.json() == {
        "kujiale_mode": "real",
        "app_key_configured": True,
        "app_secret_configured": True,
    }
    with context.session_factory() as session:
        saved_config = session.scalar(
            select(db_models.AdminConfig).where(db_models.AdminConfig.key == "kujiale")
        )
        audit_events = session.scalars(
            select(db_models.AdminAuditEvent)
            .where(db_models.AdminAuditEvent.target_id == "kujiale")
            .order_by(db_models.AdminAuditEvent.created_at)
        ).all()

    assert saved_config is not None
    assert saved_config.value_json["app_key"] == KUJIALE_APP_KEY
    assert saved_config.value_json["app_secret"] == KUJIALE_SECRET_RESET
    first_audit_event = audit_events[0]
    audit_event = audit_events[-1]
    assert "app_key" not in first_audit_event.metadata_json["changed_fields"]
    assert "app_key_configured" in first_audit_event.metadata_json["changed_fields"]
    assert audit_event.action == "provider_config.update"
    assert audit_event.target_type == "provider_config"
    assert "app_secret" not in audit_event.metadata_json["changed_fields"]
    assert "app_secret_configured" in audit_event.metadata_json["changed_fields"]
    assert audit_event.metadata_json["app_key_configured"] is True
    assert audit_event.metadata_json["app_secret_configured"] is True
    assert_no_secret_values(audit_event.metadata_json)


def test_production_rejects_mock_kujiale_config_update(
    context: AdminProviderConfigRouteContext,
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
        "/api/v1/admin/config/kujiale",
        headers=headers,
        json={"kujiale_mode": "mock"},
    )

    assert response.status_code == 400
    assert "production" in response.json()["detail"].lower()


def test_kujiale_connection_test_uses_local_state_and_writes_sanitized_audit(
    context: AdminProviderConfigRouteContext,
) -> None:
    headers = admin_login_headers(context.client)

    mock_response = context.client.post(
        "/api/v1/admin/config/kujiale/test",
        headers=headers,
    )
    context.client.patch(
        "/api/v1/admin/config/kujiale",
        headers=headers,
        json={"kujiale_mode": "real", "app_key": KUJIALE_APP_KEY},
    )
    real_response = context.client.post(
        "/api/v1/admin/config/kujiale/test",
        headers=headers,
    )

    assert mock_response.status_code == 200
    assert mock_response.json() == {
        "provider": "kujiale",
        "success": True,
        "message": "mock mode connection is ready",
    }
    assert real_response.status_code == 200
    assert real_response.json()["success"] is False
    assert "app secret" in real_response.json()["message"].lower()
    with context.session_factory() as session:
        audit_event = session.scalars(
            select(db_models.AdminAuditEvent)
            .where(db_models.AdminAuditEvent.action == "provider_config.test")
            .where(db_models.AdminAuditEvent.target_id == "kujiale")
            .order_by(db_models.AdminAuditEvent.created_at)
        ).all()[-1]

    assert audit_event.target_type == "provider_config"
    assert audit_event.metadata_json["success"] is False
    assert audit_event.metadata_json["mode"] == "real"
    assert audit_event.metadata_json["app_key_configured"] is True
    assert audit_event.metadata_json["app_secret_configured"] is False
    assert_no_secret_values(audit_event.metadata_json)


def test_read_only_admin_can_get_but_cannot_update_or_test_provider_config(
    context: AdminProviderConfigRouteContext,
) -> None:
    create_admin(
        context.session_factory,
        admin_id="admin-read-only",
        username="readonly",
        role="read-only",
    )
    headers = admin_login_headers(context.client, "readonly", "local-admin-password")

    get_response = context.client.get(
        "/api/v1/admin/config/ai-providers",
        headers=headers,
    )
    patch_response = context.client.patch(
        "/api/v1/admin/config/ai-providers",
        headers=headers,
        json={"ai_renderer_mode": "openai"},
    )
    test_response = context.client.post(
        "/api/v1/admin/config/ai-providers/test",
        headers=headers,
    )

    assert get_response.status_code == 200
    assert patch_response.status_code == 403
    assert test_response.status_code == 403


def test_config_admin_can_update_and_test_provider_config(
    context: AdminProviderConfigRouteContext,
) -> None:
    create_admin(
        context.session_factory,
        admin_id="admin-config",
        username="config-admin",
        role="config-admin",
    )
    headers = admin_login_headers(context.client, "config-admin", "local-admin-password")

    patch_response = context.client.patch(
        "/api/v1/admin/config/kujiale",
        headers=headers,
        json={"kujiale_mode": "mock"},
    )
    test_response = context.client.post(
        "/api/v1/admin/config/kujiale/test",
        headers=headers,
    )

    assert patch_response.status_code == 200
    assert test_response.status_code == 200
    assert test_response.json()["success"] is True


def assert_no_secret_values(metadata: dict) -> None:
    serialized = json.dumps(metadata, ensure_ascii=False)
    assert AI_KEY_INITIAL not in serialized
    assert AI_KEY_RESET not in serialized
    assert AI_KEY_TEMPORARY not in serialized
    assert KUJIALE_APP_KEY not in serialized
    assert KUJIALE_SECRET_INITIAL not in serialized
    assert KUJIALE_SECRET_RESET not in serialized
