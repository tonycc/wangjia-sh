import socket
from collections.abc import Callable, Generator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db_session
from app.domains.ai_models.models import AiModelConfig
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import TenantModuleAccess
from app.integrations.ai_render.base import AiRenderResult
from app.integrations.ai_render.factory import RendererConfigError
from app.main import app


def _subject(tenant_id: str) -> CurrentSubject:
    return CurrentSubject(
        identity_user_id=f"user-{tenant_id}",
        tenant_id=tenant_id,
        membership_id=f"membership-{tenant_id}",
        session_id=f"session-{tenant_id}",
        client_id="admin-web",
        client_type="web",
        subject_scope="tenant",
        roles=[],
        permissions=["admin:read", "admin:config:write"],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )


def _payload(**changes: object) -> dict[str, object]:
    body: dict[str, object] = {
        "name": "Wanxiang Primary",
        "provider_preset": "wanxiang",
        "protocol": "ali_multimodal",
        "endpoint_mode": "base_url",
        "endpoint": "https://api.example.com/v1",
        "model_id": "wan2.7-image-pro",
        "api_key": "plain-api-key",
        "parameters": {
            "image_size": "1024x1024",
            "quality": "low",
            "output_format": "jpeg",
            "timeout_seconds": 120,
        },
    }
    body.update(changes)
    return body


@dataclass
class AiModelRouteContext:
    client: TestClient
    session_factory: Callable[[], Session]
    current_subject: dict[str, CurrentSubject]


@pytest.fixture
def ctx() -> Generator[AiModelRouteContext, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_factory() as seed_session:
        for tenant_id in ("tenant-1", "tenant-2"):
            seed_session.add(
                TenantModuleAccess(
                    id=f"mod-render-{tenant_id}",
                    tenant_id=tenant_id,
                    module_code="render",
                    enabled=True,
                )
            )
        seed_session.commit()

    current_subject = {"value": _subject("tenant-1")}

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

    def override_subject() -> CurrentSubject:
        return current_subject["value"]

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[require_subject] = override_subject
    try:
        yield AiModelRouteContext(
            client=TestClient(app),
            session_factory=session_factory,
            current_subject=current_subject,
        )
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )

def test_list_presets_uses_confirmed_display_names(ctx: AiModelRouteContext) -> None:
    response = ctx.client.get("/api/v1/admin/ai-model-presets")

    assert response.status_code == 200
    names = {item["name"] for item in response.json()}
    assert names == {
        "通义万相",
        "百炼 Token Plan",
        "OpenAI Images",
        "Google Gemini",
        "自定义配置",
    }


def test_create_rejects_deleted_liblib_protocol(ctx: AiModelRouteContext) -> None:
    # 阶段 D 起 liblib_ultra 已从协议枚举删除:schema 层即拒(Literal 不含),不再可达
    body = _payload(provider_preset="custom", protocol="liblib_ultra")
    response = ctx.client.post("/api/v1/admin/ai-models", json=body)
    assert response.status_code == 422


def test_create_and_test_connection_for_openai_and_gemini_protocols(
    ctx: AiModelRouteContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_requests: list[tuple[str, dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append((str(request.url), dict(request.headers)))
        if "generativelanguage" in str(request.url):
            return httpx.Response(
                200,
                json={"models": [{"name": "models/gemini-2.5-flash-image"}]},
            )
        return httpx.Response(200, json={"data": [{"id": "gpt-image-1"}]})

    original_client = httpx.Client
    monkeypatch.setattr(
        "app.domains.ai_models.service.httpx.Client",
        lambda **kwargs: original_client(transport=httpx.MockTransport(handler)),
    )

    openai_resp = ctx.client.post(
        "/api/v1/admin/ai-models",
        json=_payload(
            name="OpenAI Primary",
            provider_preset="openai",
            protocol="openai_images",
            endpoint="https://api.openai.com",
            model_id="gpt-image-1",
            api_key="openai-secret-key",
        ),
    )
    assert openai_resp.status_code == 201
    openai_id = openai_resp.json()["id"]

    gemini_resp = ctx.client.post(
        "/api/v1/admin/ai-models",
        json=_payload(
            name="Gemini Primary",
            provider_preset="gemini",
            protocol="gemini_image",
            endpoint="https://generativelanguage.googleapis.com",
            model_id="gemini-2.5-flash-image",
            api_key="gemini-secret-key",
        ),
    )
    assert gemini_resp.status_code == 201
    gemini_id = gemini_resp.json()["id"]

    assert (
        ctx.client.post(f"/api/v1/admin/ai-models/{openai_id}/test-connection").json()["success"]
        is True
    )
    assert (
        ctx.client.post(f"/api/v1/admin/ai-models/{gemini_id}/test-connection").json()["success"]
        is True
    )

    assert seen_requests[0][0] == "https://api.openai.com/v1/models"
    assert seen_requests[0][1]["authorization"] == "Bearer openai-secret-key"
    assert seen_requests[1][0] == "https://generativelanguage.googleapis.com/v1beta/models"
    assert seen_requests[1][1]["x-goog-api-key"] == "gemini-secret-key"


def test_discover_models_supports_inline_key_saved_key_and_tenant_isolation(
    ctx: AiModelRouteContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "generativelanguage" in str(request.url):
            if request.headers.get("x-goog-api-key") == "bad-key":
                return httpx.Response(401, json={"error": "unauthorized"})
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": "models/gemini-2.5-flash-image"},
                        {"name": "models/gemini-2.0-flash"},
                    ]
                },
            )
        return httpx.Response(
            200,
            json={"data": [{"id": "wan2.7-image-pro"}, {"id": "qwen-image-2.0-pro"}]},
        )

    original_client = httpx.Client
    monkeypatch.setattr(
        "app.domains.ai_models.service.httpx.Client",
        lambda **kwargs: original_client(transport=httpx.MockTransport(handler)),
    )

    # 1. 新建态：直接传 api_key 拉取 Gemini 模型列表（自动去除 models/ 前缀并排序）
    discover_resp = ctx.client.post(
        "/api/v1/admin/ai-models/discover",
        json={
            "protocol": "gemini_image",
            "endpoint_mode": "base_url",
            "endpoint": "https://generativelanguage.googleapis.com",
            "api_key": "gemini-key",
        },
    )
    assert discover_resp.status_code == 200
    assert discover_resp.json()["models"] == ["gemini-2.0-flash", "gemini-2.5-flash-image"]

    # 2. 编辑态：不传 api_key，通过 saved_model_id 复用已保存密钥
    created = ctx.client.post("/api/v1/admin/ai-models", json=_payload()).json()
    saved_discover = ctx.client.post(
        "/api/v1/admin/ai-models/discover",
        json={
            "protocol": "ali_multimodal",
            "endpoint_mode": "base_url",
            "endpoint": "https://dashscope.aliyuncs.com",
            "saved_model_id": created["id"],
        },
    )
    assert saved_discover.status_code == 200
    assert saved_discover.json()["models"] == ["qwen-image-2.0-pro", "wan2.7-image-pro"]

    # 3. 密钥被拒绝返回 422 与明确提示
    bad_key_resp = ctx.client.post(
        "/api/v1/admin/ai-models/discover",
        json={
            "protocol": "gemini_image",
            "endpoint_mode": "base_url",
            "endpoint": "https://generativelanguage.googleapis.com",
            "api_key": "bad-key",
        },
    )
    assert bad_key_resp.status_code == 422
    assert "密钥被拒绝" in bad_key_resp.json()["detail"]

    # 4. 跨租户传入其他租户的 saved_model_id 返回 404
    ctx.current_subject["value"] = _subject("tenant-2")
    cross_tenant_resp = ctx.client.post(
        "/api/v1/admin/ai-models/discover",
        json={
            "protocol": "ali_multimodal",
            "endpoint_mode": "base_url",
            "endpoint": "https://dashscope.aliyuncs.com",
            "saved_model_id": created["id"],
        },
    )
    assert cross_tenant_resp.status_code == 404


def test_create_list_get_update_model_without_returning_secret(
    ctx: AiModelRouteContext,
) -> None:
    create_response = ctx.client.post("/api/v1/admin/ai-models", json=_payload())

    assert create_response.status_code == 201
    created = create_response.json()
    model_id = created["id"]
    assert created["api_key_configured"] is True
    assert created["api_key_masked"]
    assert "plain-api-key" not in create_response.text
    assert "api_key" not in created

    list_response = ctx.client.get("/api/v1/admin/ai-models")
    assert list_response.status_code == 200
    assert [item["id"] for item in list_response.json()] == [model_id]
    assert "plain-api-key" not in list_response.text

    get_response = ctx.client.get(f"/api/v1/admin/ai-models/{model_id}")
    assert get_response.status_code == 200
    assert get_response.json()["id"] == model_id
    assert "plain-api-key" not in get_response.text

    patch_response = ctx.client.patch(
        f"/api/v1/admin/ai-models/{model_id}",
        json={"name": "Wanxiang Backup", "api_key": "rotated-api-key"},
    )
    assert patch_response.status_code == 200
    assert patch_response.json()["name"] == "Wanxiang Backup"
    assert "rotated-api-key" not in patch_response.text

    with ctx.session_factory() as session:
        entity = session.get(AiModelConfig, model_id)
        assert entity is not None
        assert entity.api_key_ciphertext
        assert entity.api_key_ciphertext not in create_response.text
        assert entity.api_key_ciphertext not in get_response.text
        assert entity.api_key_ciphertext not in patch_response.text


def test_other_tenant_cannot_read_or_modify_model(ctx: AiModelRouteContext) -> None:
    create_response = ctx.client.post("/api/v1/admin/ai-models", json=_payload())
    assert create_response.status_code == 201
    model_id = create_response.json()["id"]

    ctx.current_subject["value"] = _subject("tenant-2")

    assert ctx.client.get(f"/api/v1/admin/ai-models/{model_id}").status_code == 404
    assert (
        ctx.client.patch(
            f"/api/v1/admin/ai-models/{model_id}",
            json={"name": "Should not work"},
        ).status_code
        == 404
    )
    assert ctx.client.delete(f"/api/v1/admin/ai-models/{model_id}").status_code == 404


def test_connection_test_marks_model_passed(
    ctx: AiModelRouteContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_response = ctx.client.post("/api/v1/admin/ai-models", json=_payload())
    assert create_response.status_code == 201
    model_id = create_response.json()["id"]

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"id": "wan2.7-image-pro"}]})

    original_client = httpx.Client
    monkeypatch.setattr(
        "app.domains.ai_models.service.httpx.Client",
        lambda **kwargs: original_client(transport=httpx.MockTransport(handler)),
    )

    response = ctx.client.post(f"/api/v1/admin/ai-models/{model_id}/test-connection")

    assert response.status_code == 200
    assert response.json()["success"] is True

    with ctx.session_factory() as session:
        entity = session.get(AiModelConfig, model_id)
        assert entity is not None
        assert entity.verification_status == "passed"
        assert entity.last_tested_at is not None

def test_connection_test_failure_marks_model_failed(
    ctx: AiModelRouteContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_response = ctx.client.post("/api/v1/admin/ai-models", json=_payload())
    assert create_response.status_code == 201
    model_id = create_response.json()["id"]

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "bad key"})

    original_client = httpx.Client
    monkeypatch.setattr(
        "app.domains.ai_models.service.httpx.Client",
        lambda **kwargs: original_client(transport=httpx.MockTransport(handler)),
    )

    response = ctx.client.post(f"/api/v1/admin/ai-models/{model_id}/test-connection")

    assert response.status_code == 200
    assert response.json()["success"] is False

    with ctx.session_factory() as session:
        entity = session.get(AiModelConfig, model_id)
        assert entity is not None
        assert entity.verification_status == "failed"
        assert entity.last_tested_at is not None


def test_generation_test_uses_real_protocol_adapter_mock(
    ctx: AiModelRouteContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_response = ctx.client.post(
        "/api/v1/admin/ai-models",
        json=_payload(
            provider_preset="wanxiang",
            protocol="ali_multimodal",
            endpoint="https://dashscope.aliyuncs.com",
            model_id="wan2.7-image-pro",
            parameters={"image_size": "2K", "timeout_seconds": 300},
        ),
    )
    assert create_response.status_code == 201
    model_id = create_response.json()["id"]
    calls = {"count": 0}

    class FakeRenderer:
        def render_scene(self, _request) -> AiRenderResult:
            calls["count"] += 1
            return AiRenderResult(
                image_url="ali://test",
                image_bytes=b"img",
                mime_type="image/png",
                width=1024,
                height=1024,
                provider_request_id="req-1",
            )

        def close(self) -> None:
            return None

    monkeypatch.setattr(
        "app.domains.ai_models.service.build_ai_renderer_from_model",
        lambda entity: FakeRenderer(),
    )

    response = ctx.client.post(f"/api/v1/admin/ai-models/{model_id}/test-generation")

    assert response.status_code == 200
    assert response.json()["success"] is True
    assert calls["count"] == 1


def test_generation_test_missing_secret_returns_failure_not_500(
    ctx: AiModelRouteContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """缺密钥模型测试生成应返回 success=false(200),而非 RendererConfigError
    一路传播到 router 变 500(第八轮审核 P1)。"""
    create_response = ctx.client.post("/api/v1/admin/ai-models", json=_payload())
    assert create_response.status_code == 201
    model_id = create_response.json()["id"]

    def missing_secret(entity):
        raise RendererConfigError(f"AI 模型密钥缺失: {entity.id}")

    monkeypatch.setattr(
        "app.domains.ai_models.service.build_ai_renderer_from_model", missing_secret
    )

    response = ctx.client.post(f"/api/v1/admin/ai-models/{model_id}/test-generation")

    assert response.status_code == 200
    assert response.json()["success"] is False


def test_generation_test_invalid_numeric_param_returns_failure_not_422(
    ctx: AiModelRouteContext,
) -> None:
    """已落库的非法数字参数(timeout_seconds="invalid")测试生成应返回
    200 + success=false 并记录 failed,而非被路由转成 422(第八轮审核 P2)。
    _build_probe_entity 的 float 转换已包装为 RendererConfigError 被接口捕获。"""
    create_response = ctx.client.post(
        "/api/v1/admin/ai-models",
        json=_payload(parameters={"timeout_seconds": "invalid"}),
    )
    assert create_response.status_code == 201
    model_id = create_response.json()["id"]

    response = ctx.client.post(f"/api/v1/admin/ai-models/{model_id}/test-generation")

    assert response.status_code == 200
    assert response.json()["success"] is False


def test_set_default_requires_passed_status(ctx: AiModelRouteContext) -> None:
    create_response = ctx.client.post("/api/v1/admin/ai-models", json=_payload())
    assert create_response.status_code == 201
    model_id = create_response.json()["id"]

    response = ctx.client.post(f"/api/v1/admin/ai-models/{model_id}/set-default")

    assert response.status_code == 409


def test_delete_default_returns_409(ctx: AiModelRouteContext) -> None:
    create_response = ctx.client.post("/api/v1/admin/ai-models", json=_payload())
    assert create_response.status_code == 201
    model_id = create_response.json()["id"]

    with ctx.session_factory() as session:
        entity = session.get(AiModelConfig, model_id)
        assert entity is not None
        entity.verification_status = "passed"
        entity.is_default = True
        session.commit()

    response = ctx.client.delete(f"/api/v1/admin/ai-models/{model_id}")

    assert response.status_code == 409


def test_legacy_ai_provider_routes_are_removed(ctx: AiModelRouteContext) -> None:
    assert ctx.client.get("/api/v1/admin/config/ai-providers").status_code == 404
    assert (
        ctx.client.patch(
            "/api/v1/admin/config/ai-providers",
            json={"ai_render_provider": "wanxiang"},
        ).status_code
        == 404
    )
    assert ctx.client.post("/api/v1/admin/config/ai-providers/test").status_code == 404
    assert (
        ctx.client.post("/api/v1/admin/config/ai-providers/test-generation").status_code
        == 404
    )
