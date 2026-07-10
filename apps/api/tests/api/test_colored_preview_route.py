import socket
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import secret_crypto
from app.core.security import create_session_token
from app.core.tenancy import TenantContext, get_default_tenant_context
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.ai_models.models import AiModelConfig
from app.main import app


def consumer_auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {create_session_token('colored-preview-user')}"}


@dataclass
class ColoredPreviewContext:
    session_factory: sessionmaker
    tenant_context: dict[str, TenantContext]


@pytest.fixture
def sqlite_session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    tenant_context = {
        "value": TenantContext(tenant_id="tenant-preview-default", tenant_name="Preview Tenant")
    }

    def override_db_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    def override_tenant_context() -> TenantContext:
        return tenant_context["value"]

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_default_tenant_context] = override_tenant_context
    try:
        yield ColoredPreviewContext(
            session_factory=session_factory,
            tenant_context=tenant_context,
        )
    finally:
        app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )


def seed_default_ai_model(
    context: ColoredPreviewContext,
    *,
    tenant_id: str,
    model_id: str,
) -> None:
    session = context.session_factory()
    session.add(
        AiModelConfig(
            id=model_id,
            tenant_id=tenant_id,
            name=f"Preview {tenant_id}",
            provider_preset="openai",
            protocol="openai_images",
            endpoint_mode="base_url",
            endpoint="https://api.example.com/v1",
            model_id="gpt-image-2",
            api_key_ciphertext=secret_crypto.encrypt("preview-key"),
            parameters_json={"quality": "low"},
            is_default=True,
            verification_status="passed",
        )
    )
    session.commit()
    session.close()


def test_colored_preview_route_returns_payload(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: ColoredPreviewContext,
) -> None:
    from app.domains.floorplans import router as fp_router

    seed_default_ai_model(
        sqlite_session_factory,
        tenant_id="tenant-preview-default",
        model_id="model-preview-default",
    )

    def _fake_generate(self, plan_id, style_name, style_prompt_config, room_name_overrides=None):
        return {
            "image_url": "http://assets.test/floorplans/p1/colored-preview.png",
            "canvas": {"width": 1280, "height": 1280},
            "overlay": {
                "rooms": [
                    {"id": "843", "name": "客厅", "area_text": "20.0㎡", "cx": 100, "cy": 200}
                ],
                "compass": {"cx": 10, "cy": 20},
            },
        }

    monkeypatch.setattr(fp_router.ColoredPreviewService, "generate", _fake_generate)
    monkeypatch.setattr(fp_router, "build_ai_renderer_from_model", lambda entity: object())

    client = TestClient(app)
    unauthorized = client.post(
        "/api/v1/floorplans/p1/colored-preview",
        json={"style_template_id": "missing-id", "room_name_overrides": []},
    )
    assert unauthorized.status_code == 401

    response = client.post(
        "/api/v1/floorplans/p1/colored-preview",
        json={
            "style_template_id": "missing-id",
            "room_name_overrides": [{"room_id": "843", "name": "次卧"}],
        },
        headers=consumer_auth_headers(),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["image_url"].endswith("colored-preview.png")
    assert body["canvas"]["width"] == 1280
    assert body["overlay"]["rooms"][0]["name"] == "客厅"


def test_colored_preview_uses_subject_tenant_default_ai_model(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: ColoredPreviewContext,
) -> None:
    from app.domains.floorplans import router as fp_router

    seed_default_ai_model(sqlite_session_factory, tenant_id="tenant-preview-a", model_id="model-a")
    seed_default_ai_model(sqlite_session_factory, tenant_id="tenant-preview-b", model_id="model-b")
    sqlite_session_factory.tenant_context["value"] = TenantContext(
        tenant_id="tenant-preview-b",
        tenant_name="Preview B",
    )
    captured: dict[str, str] = {}

    def fake_build_renderer(entity: AiModelConfig):
        captured["model_id"] = entity.id
        return object()

    def fake_generate(self, *args, **kwargs):
        return {
            "image_url": "http://assets.test/x.png",
            "canvas": {"width": 1, "height": 1},
            "overlay": {"rooms": [], "compass": {"cx": 0, "cy": 0}},
        }

    monkeypatch.setattr(fp_router, "build_ai_renderer_from_model", fake_build_renderer)
    monkeypatch.setattr(fp_router.ColoredPreviewService, "generate", fake_generate)

    client = TestClient(app)
    response = client.post(
        "/api/v1/floorplans/p1/colored-preview",
        json={"style_template_id": "missing-id", "room_name_overrides": []},
        headers=consumer_auth_headers(),
    )

    assert response.status_code == 200
    assert captured["model_id"] == "model-b"


def test_colored_preview_returns_503_without_default_ai_model(
    sqlite_session_factory: ColoredPreviewContext,
) -> None:
    sqlite_session_factory.tenant_context["value"] = TenantContext(
        tenant_id="tenant-preview-missing",
        tenant_name="Preview Missing",
    )

    client = TestClient(app)
    response = client.post(
        "/api/v1/floorplans/p1/colored-preview",
        json={"style_template_id": "missing-id", "room_name_overrides": []},
        headers=consumer_auth_headers(),
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "尚未配置支持 img2img 的 AI 模型(彩色布局图需要)"
