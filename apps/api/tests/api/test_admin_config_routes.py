from collections.abc import Callable, Generator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.runtime_config import get_effective_config
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import TenantModuleAccess
from app.integrations.ai_render.ali_multimodal import AliMultimodalRenderAdapter
from app.integrations.ai_render.base import AiRenderResult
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


@dataclass
class AdminConfigRouteContext:
    client: TestClient
    session_factory: Callable[[], Session]


@pytest.fixture
def ctx() -> Generator[AdminConfigRouteContext, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_factory() as seed_session:
        for code in ("supply", "render", "ops"):
            seed_session.add(TenantModuleAccess(
                id=f"mod-{code}", tenant_id=DEFAULT_TENANT_ID,
                module_code=code, enabled=True,
            ))
        seed_session.commit()

    def override_db_session() -> Generator[Session, None, None]:
        # 镜像真实 get_db_session：成功提交，失败回滚（PATCH 持久化依赖于此）
        session = session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[require_subject] = _make_admin_subject
    try:
        yield AdminConfigRouteContext(client=TestClient(app), session_factory=session_factory)
    finally:
        app.dependency_overrides.clear()


def test_get_ai_provider_config_returns_provider_default(
    ctx: AdminConfigRouteContext,
) -> None:
    response = ctx.client.get("/api/v1/admin/config/ai-providers")

    assert response.status_code == 200
    assert response.json()["ai_render_provider"] == "openai"


def test_update_ai_provider_config_changes_provider(
    ctx: AdminConfigRouteContext,
) -> None:
    response = ctx.client.patch(
        "/api/v1/admin/config/ai-providers",
        json={"ai_render_provider": "wanxiang"},
    )

    assert response.status_code == 200
    assert response.json()["ai_render_provider"] == "wanxiang"
    # 持久化：再次 GET 仍为 wanxiang
    reget = ctx.client.get("/api/v1/admin/config/ai-providers")
    assert reget.json()["ai_render_provider"] == "wanxiang"


def test_update_ai_provider_config_rejects_unknown_provider(
    ctx: AdminConfigRouteContext,
) -> None:
    response = ctx.client.patch(
        "/api/v1/admin/config/ai-providers",
        json={"ai_render_provider": "bogus"},
    )

    assert response.status_code == 422


def test_update_ai_provider_config_takes_effect_in_effective_config(
    ctx: AdminConfigRouteContext,
) -> None:
    ctx.client.patch(
        "/api/v1/admin/config/ai-providers",
        json={"ai_render_provider": "wanxiang", "api_key": "sk-admin-set"},
    )

    with ctx.session_factory() as session:
        cfg = get_effective_config(session, DEFAULT_TENANT_ID)

    assert cfg.ai_render_provider == "wanxiang"
    assert cfg.openai_api_key == "sk-admin-set"  # 存为 "api_key"，解析器经 stored_key 桥接


def test_update_ai_provider_config_masks_secret(
    ctx: AdminConfigRouteContext,
) -> None:
    ctx.client.patch(
        "/api/v1/admin/config/ai-providers",
        json={"api_key": "sk-secret-123"},
    )

    body = ctx.client.get("/api/v1/admin/config/ai-providers").json()
    assert body["api_key_configured"] is True
    assert "sk-secret-123" not in str(body)  # 密文不回显
    assert body["api_key_masked"] == "sk-s••••-123"  # 前4+后4,中间打码


def test_update_quota_config_takes_effect_in_effective_config(
    ctx: AdminConfigRouteContext,
) -> None:
    response = ctx.client.patch(
        "/api/v1/admin/config/quota",
        json={"daily_free_quota": 7},
    )
    assert response.status_code == 200
    assert response.json()["daily_free_quota"] == 7

    with ctx.session_factory() as session:
        cfg = get_effective_config(session, DEFAULT_TENANT_ID)
    assert cfg.daily_free_quota == 7


def test_update_ai_provider_config_stores_api_key_as_ciphertext(
    ctx: AdminConfigRouteContext,
) -> None:
    from app.core import secret_crypto
    from app.db import models as db_models

    ctx.client.patch(
        "/api/v1/admin/config/ai-providers",
        json={"api_key": "sk-plain-openai"},
    )
    with ctx.session_factory() as session:
        row = (
            session.query(db_models.AdminConfig)
            .filter_by(tenant_id=DEFAULT_TENANT_ID, key="ai_providers")
            .one()
        )
    stored = row.value_json["openai_api_key"]
    assert stored != "sk-plain-openai"
    assert secret_crypto.decrypt(stored) == "sk-plain-openai"


def test_ai_provider_config_exposes_wanxiang_and_sources(
    ctx: AdminConfigRouteContext,
) -> None:
    resp = ctx.client.get("/api/v1/admin/config/ai-providers").json()
    assert resp["wanxiang_endpoint"] == "https://dashscope.aliyuncs.com"  # 默认
    assert resp["wanxiang_api_key_configured"] is False
    assert "wanxiang_model" not in resp["customized_fields"]

    ctx.client.patch(
        "/api/v1/admin/config/ai-providers",
        json={"wanxiang_model": "wan2.6-t2i", "wanxiang_api_key": "sk-wx"},
    )
    resp2 = ctx.client.get("/api/v1/admin/config/ai-providers").json()
    assert resp2["wanxiang_model"] == "wan2.6-t2i"
    assert resp2["wanxiang_api_key_configured"] is True
    assert "sk-wx" not in str(resp2)
    assert "wanxiang_model" in resp2["customized_fields"]


def test_ai_provider_wanxiang_key_takes_effect(ctx: AdminConfigRouteContext) -> None:
    ctx.client.patch(
        "/api/v1/admin/config/ai-providers",
        json={"ai_render_provider": "wanxiang", "wanxiang_api_key": "sk-wx-eff"},
    )
    with ctx.session_factory() as session:
        cfg = get_effective_config(session, DEFAULT_TENANT_ID)
    assert cfg.ai_render_provider == "wanxiang"
    assert cfg.wanxiang_api_key == "sk-wx-eff"


def test_wanxiang_connection_probe_only_reports_basic_model_visibility(
    ctx: AdminConfigRouteContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx.client.patch(
        "/api/v1/admin/config/ai-providers",
        json={
            "ai_render_provider": "wanxiang",
            "wanxiang_api_key": "sk-wx-eff",
            "wanxiang_endpoint": "https://dashscope.aliyuncs.com",
            "wanxiang_model": "wan2.7-image-pro",
        },
    )
    monkeypatch.setattr(
        "app.domains.admin.router.httpx.get",
        lambda *args, **kwargs: httpx.Response(
            200,
            json={"data": [{"id": "wan2.7-image-pro"}]},
        ),
    )

    response = ctx.client.post("/api/v1/admin/config/ai-providers/test")

    assert response.status_code == 200
    assert response.json() == {
        "provider": "wanxiang",
        "success": True,
        "message": "基础连接成功，已识别 wan2.7-image-pro；未验证图片生成权限",
    }


def test_wanxiang_generation_probe_uses_real_render_adapter(
    ctx: AdminConfigRouteContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx.client.patch(
        "/api/v1/admin/config/ai-providers",
        json={
            "ai_render_provider": "wanxiang",
            "wanxiang_api_key": "sk-wx-eff",
            "wanxiang_endpoint": "https://dashscope.aliyuncs.com",
            "wanxiang_model": "wan2.7-image-pro",
        },
    )
    monkeypatch.setattr(
        AliMultimodalRenderAdapter,
        "render_scene",
        lambda self, request: AiRenderResult(
            image_url="wanxiang://images/test-request",
            image_bytes=b"image",
            mime_type="image/png",
            width=1024,
            height=1024,
            provider_request_id="test-request",
        ),
    )

    response = ctx.client.post("/api/v1/admin/config/ai-providers/test-generation")

    assert response.status_code == 200
    assert response.json() == {
        "provider": "wanxiang",
        "success": True,
        "message": "实际生成成功，wan2.7-image-pro 图片生成权限可用",
    }


def test_wanxiang_generation_probe_rejects_private_endpoint_without_500_or_leak(
    ctx: AdminConfigRouteContext,
) -> None:
    secret = "sk-private-endpoint-secret"
    endpoint = "https://127.0.0.1/private-generation"
    ctx.client.patch(
        "/api/v1/admin/config/ai-providers",
        json={
            "ai_render_provider": "wanxiang",
            "wanxiang_api_key": secret,
            "wanxiang_endpoint": endpoint,
            "wanxiang_model": "wan2.7-image-pro",
        },
    )

    response = ctx.client.post("/api/v1/admin/config/ai-providers/test-generation")

    assert response.status_code == 200
    assert response.json()["success"] is False
    assert secret not in response.text
    assert endpoint not in response.text


def test_wanxiang_generation_probe_closes_adapter_on_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import Settings
    from app.domains.admin import router as admin_router

    close_calls = 0

    class FailingAdapter:
        def __init__(self, **kwargs) -> None:
            pass

        def render_scene(self, request) -> None:
            raise RuntimeError("boom")

        def close(self) -> None:
            nonlocal close_calls
            close_calls += 1

    monkeypatch.setattr(admin_router, "AliMultimodalRenderAdapter", FailingAdapter)

    with pytest.raises(RuntimeError, match="boom"):
        admin_router._probe_wanxiang_generation(
            Settings(
                ai_render_provider="wanxiang",
                wanxiang_api_key="key",
                wanxiang_endpoint="https://dashscope.example",
            )
        )

    assert close_calls == 1


def test_wechat_config_get_patch_and_masking(ctx: AdminConfigRouteContext) -> None:
    base = ctx.client.get("/api/v1/admin/config/wechat").json()
    assert base["app_secret_configured"] is False
    assert base["customized_fields"] == []

    resp = ctx.client.patch(
        "/api/v1/admin/config/wechat",
        json={"wechat_app_id": "wx-123", "wechat_app_secret": "sec-xyz"},
    )
    assert resp.status_code == 200
    got = ctx.client.get("/api/v1/admin/config/wechat").json()
    assert got["wechat_app_id"] == "wx-123"
    assert got["app_secret_configured"] is True
    assert "sec-xyz" not in str(got)

    with ctx.session_factory() as session:
        cfg = get_effective_config(session, DEFAULT_TENANT_ID)
    assert cfg.wechat_app_id == "wx-123"
    assert cfg.wechat_app_secret == "sec-xyz"


def test_quota_config_reports_customized_fields(ctx: AdminConfigRouteContext) -> None:
    base = ctx.client.get("/api/v1/admin/config/quota").json()
    assert base["customized_fields"] == []
    ctx.client.patch("/api/v1/admin/config/quota", json={"daily_free_quota": 5})
    got = ctx.client.get("/api/v1/admin/config/quota").json()
    assert got["customized_fields"] == ["daily_free_quota"]


def test_reset_clears_configured_secret(ctx: AdminConfigRouteContext) -> None:
    ctx.client.patch(
        "/api/v1/admin/config/ai-providers", json={"wanxiang_api_key": "sk-to-clear"}
    )
    assert (
        ctx.client.get("/api/v1/admin/config/ai-providers").json()["wanxiang_api_key_configured"]
        is True
    )
    resp = ctx.client.post(
        "/api/v1/admin/config/ai-providers/reset", json={"fields": ["wanxiang_api_key"]}
    )
    assert resp.status_code == 200
    got = ctx.client.get("/api/v1/admin/config/ai-providers").json()
    assert got["wanxiang_api_key_configured"] is False  # 已清除
    with ctx.session_factory() as session:
        cfg = get_effective_config(session, DEFAULT_TENANT_ID)
    assert cfg.wanxiang_api_key is None


def test_reset_clears_openai_key(ctx: AdminConfigRouteContext) -> None:
    from app.db import models as db_models

    ctx.client.patch(
        "/api/v1/admin/config/ai-providers", json={"api_key": "sk-openai-clear"}
    )
    ctx.client.post(
        "/api/v1/admin/config/ai-providers/reset", json={"fields": ["openai_api_key"]}
    )
    with ctx.session_factory() as session:
        row = (
            session.query(db_models.AdminConfig)
            .filter_by(tenant_id=DEFAULT_TENANT_ID, key="ai_providers")
            .one_or_none()
        )
    stored = row.value_json if row else {}
    assert "openai_api_key" not in stored  # 已清除(DB 键名 == 字段名)
