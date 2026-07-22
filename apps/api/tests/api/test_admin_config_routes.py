from collections.abc import Callable, Generator
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.runtime_config import get_effective_config
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import TenantModuleAccess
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

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[require_subject] = _make_admin_subject
    try:
        yield AdminConfigRouteContext(
            client=TestClient(app),
            session_factory=session_factory,
        )
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_legacy_ai_provider_routes_return_404(ctx: AdminConfigRouteContext) -> None:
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


def test_wechat_config_get_patch_and_masking(ctx: AdminConfigRouteContext) -> None:
    base = ctx.client.get("/api/v1/admin/config/wechat").json()
    assert base["app_secret_configured"] is False
    assert base["customized_fields"] == []

    response = ctx.client.patch(
        "/api/v1/admin/config/wechat",
        json={"wechat_app_id": "wx-123", "wechat_app_secret": "sec-xyz"},
    )
    assert response.status_code == 200

    body = ctx.client.get("/api/v1/admin/config/wechat").json()
    assert body["wechat_app_id"] == "wx-123"
    assert body["app_secret_configured"] is True
    assert "sec-xyz" not in str(body)

    with ctx.session_factory() as session:
        cfg = get_effective_config(session, DEFAULT_TENANT_ID)
    assert cfg.wechat_app_id == "wx-123"
    assert cfg.wechat_app_secret == "sec-xyz"


def test_quota_config_reports_customized_fields(ctx: AdminConfigRouteContext) -> None:
    base = ctx.client.get("/api/v1/admin/config/quota").json()
    assert base["customized_fields"] == []

    ctx.client.patch("/api/v1/admin/config/quota", json={"daily_free_quota": 5})

    body = ctx.client.get("/api/v1/admin/config/quota").json()
    assert body["customized_fields"] == ["daily_free_quota"]


def test_kujiale_config_accepts_valid_mode(ctx: AdminConfigRouteContext) -> None:
    response = ctx.client.patch(
        "/api/v1/admin/config/kujiale",
        json={"kujiale_mode": "real"},
    )
    assert response.status_code == 200
    assert response.json()["kujiale_mode"] == "real"


def test_kujiale_config_rejects_unknown_mode(ctx: AdminConfigRouteContext) -> None:
    response = ctx.client.patch(
        "/api/v1/admin/config/kujiale",
        json={"kujiale_mode": "sandbox"},
    )
    assert response.status_code == 422


def test_rendering_config_control_map_style_patch_and_validation(
    ctx: AdminConfigRouteContext,
) -> None:
    base = ctx.client.get("/api/v1/admin/config/rendering").json()
    assert base["render_control_map_style"] == "lineart"  # 默认线框
    assert base["render_pipeline"] == "ai"

    ok = ctx.client.patch(
        "/api/v1/admin/config/rendering",
        json={"render_control_map_style": "semantic"},
    )
    assert ok.status_code == 200
    assert ok.json()["render_control_map_style"] == "semantic"

    with ctx.session_factory() as session:
        cfg = get_effective_config(session, DEFAULT_TENANT_ID)
    assert cfg.render_control_map_style == "semantic"

    bad = ctx.client.patch(
        "/api/v1/admin/config/rendering",
        json={"render_control_map_style": "cartoon"},
    )
    assert bad.status_code == 422


def test_rendering_config_rejects_pbr_when_deployment_capability_is_off(
    ctx: AdminConfigRouteContext,
) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(
        pbr_base_pipeline_enabled=False
    )
    try:
        response = ctx.client.patch(
            "/api/v1/admin/config/rendering",
            json={"render_pipeline": "pbr"},
        )
    finally:
        app.dependency_overrides.pop(get_settings, None)

    assert response.status_code == 422
    assert "未启用 PBR" in response.json()["detail"]


def test_rendering_config_switches_new_job_route_when_deployment_capability_is_on(
    ctx: AdminConfigRouteContext,
) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(
        pbr_base_pipeline_enabled=True
    )
    try:
        response = ctx.client.patch(
            "/api/v1/admin/config/rendering",
            json={"render_pipeline": "pbr"},
        )
        assert response.status_code == 200
        assert response.json()["render_pipeline"] == "pbr"
        assert "render_pipeline" in response.json()["customized_fields"]

        with ctx.session_factory() as session:
            cfg = get_effective_config(session, DEFAULT_TENANT_ID)
        assert cfg.render_pipeline == "pbr"
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_update_feature_flags_config_returns_updated_values(
    ctx: AdminConfigRouteContext,
) -> None:
    """回归：update 直调 get 时必须传 _module，否则会 500。"""
    base = ctx.client.get("/api/v1/admin/config/feature-flags")
    assert base.status_code == 200
    assert base.json()["scene_compiler_preview_shadow_enabled"] is False
    assert base.json()["shadow_dual_pipeline_enabled"] is False

    # 先读入 runtime cache，再 PATCH；路由必须主动失效而非等待 TTL。
    with ctx.session_factory() as session:
        cached = get_effective_config(session, DEFAULT_TENANT_ID)
    assert cached.shadow_dual_pipeline_enabled is False

    ok = ctx.client.patch(
        "/api/v1/admin/config/feature-flags",
        json={
            "scene_compiler_preview_shadow_enabled": True,
            "shadow_dual_pipeline_enabled": True,
        },
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["scene_compiler_preview_shadow_enabled"] is True
    assert body["shadow_dual_pipeline_enabled"] is True
    assert "scene_compiler_preview_shadow_enabled" in body["customized_fields"]
    assert "shadow_dual_pipeline_enabled" in body["customized_fields"]

    with ctx.session_factory() as session:
        cfg = get_effective_config(session, DEFAULT_TENANT_ID)
    assert cfg.scene_compiler_preview_shadow_enabled is True
    assert cfg.shadow_dual_pipeline_enabled is True

    # tenant override 只能影响当前 subject 的 tenant，另一个 tenant 回退 env 默认关闭。
    with ctx.session_factory() as session:
        other = get_effective_config(session, "tenant-other")
    assert other.shadow_dual_pipeline_enabled is False


def test_shadow_flag_requires_config_write_permission(
    ctx: AdminConfigRouteContext,
) -> None:
    app.dependency_overrides[require_subject] = lambda: replace(
        _make_admin_subject(), permissions=["admin:read"]
    )
    try:
        response = ctx.client.patch(
            "/api/v1/admin/config/feature-flags",
            json={"shadow_dual_pipeline_enabled": True},
        )
    finally:
        app.dependency_overrides[require_subject] = _make_admin_subject

    assert response.status_code == 403
