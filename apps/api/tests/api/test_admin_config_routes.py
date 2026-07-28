from collections.abc import Callable, Generator
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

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


def test_rendering_config_quality_model_name_patch(
    ctx: AdminConfigRouteContext,
) -> None:
    base = ctx.client.get("/api/v1/admin/config/rendering").json()
    assert base["render_quality_model_name"] == ""

    response = ctx.client.patch(
        "/api/v1/admin/config/rendering",
        json={"render_quality_model_name": "quality-vlm"},
    )
    assert response.status_code == 200
    assert response.json()["render_quality_model_name"] == "quality-vlm"

    with ctx.session_factory() as session:
        assert get_effective_config(session, DEFAULT_TENANT_ID).render_quality_model_name == (
            "quality-vlm"
        )


def test_rendering_config_quality_gate_modes(
    ctx: AdminConfigRouteContext,
) -> None:
    base = ctx.client.get("/api/v1/admin/config/rendering").json()
    assert base["render_quality_q0_mode"] == "enforce"
    assert base["render_quality_q1_mode"] == "enforce"
    assert base["render_quality_q2_mode"] == "shadow"
    assert base["render_quality_q3_mode"] == "shadow"

    response = ctx.client.patch(
        "/api/v1/admin/config/rendering",
        json={
            "render_quality_q2_mode": "off",
            "render_quality_q3_mode": "enforce",
        },
    )
    assert response.status_code == 200
    assert response.json()["render_quality_q2_mode"] == "off"
    assert response.json()["render_quality_q3_mode"] == "enforce"

    with ctx.session_factory() as session:
        config = get_effective_config(session, DEFAULT_TENANT_ID)
    assert config.render_quality_q2_mode == "off"
    assert config.render_quality_q3_mode == "enforce"


def test_rendering_config_rejects_invalid_quality_gate_mode(
    ctx: AdminConfigRouteContext,
) -> None:
    response = ctx.client.patch(
        "/api/v1/admin/config/rendering",
        json={"render_quality_q2_mode": "disabled"},
    )

    assert response.status_code == 422


def test_rendering_config_recovery_defaults_and_plan_only_patch(
    ctx: AdminConfigRouteContext,
) -> None:
    base = ctx.client.get("/api/v1/admin/config/rendering").json()
    assert base["render_recovery_mode"] == "off"
    assert base["render_recovery_quality_admission_decision"] == "EXTEND"

    response = ctx.client.patch(
        "/api/v1/admin/config/rendering",
        json={
            "render_recovery_mode": "plan_only",
            "render_recovery_max_total_cost_fen": 100,
            "render_recovery_deadline_seconds": 60,
        },
    )
    assert response.status_code == 200
    assert response.json()["render_recovery_mode"] == "plan_only"

    with ctx.session_factory() as session:
        config = get_effective_config(session, DEFAULT_TENANT_ID)
    assert config.render_recovery_mode == "plan_only"
    assert config.render_recovery_max_total_cost_fen == 100




def test_render_space_plan_flag_defaults_false_and_patches(
    ctx: AdminConfigRouteContext,
) -> None:
    base = ctx.client.get("/api/v1/admin/config/feature-flags")
    assert base.status_code == 200
    assert base.json()["render_space_plan_enabled"] is False
    assert "render_space_plan_enabled" not in base.json()["customized_fields"]

    response = ctx.client.patch(
        "/api/v1/admin/config/feature-flags",
        json={"render_space_plan_enabled": True},
    )
    assert response.status_code == 200
    assert response.json()["render_space_plan_enabled"] is True
    assert "render_space_plan_enabled" in response.json()["customized_fields"]

    with ctx.session_factory() as session:
        cfg = get_effective_config(session, DEFAULT_TENANT_ID)
    assert cfg.render_space_plan_enabled is True


def test_feature_flags_config_requires_config_write_permission(
    ctx: AdminConfigRouteContext,
) -> None:
    app.dependency_overrides[require_subject] = lambda: replace(
        _make_admin_subject(), permissions=["admin:read"]
    )
    try:
        response = ctx.client.patch(
            "/api/v1/admin/config/feature-flags",
            json={"render_retry_enabled": False},
        )
    finally:
        app.dependency_overrides[require_subject] = _make_admin_subject

    assert response.status_code == 403
