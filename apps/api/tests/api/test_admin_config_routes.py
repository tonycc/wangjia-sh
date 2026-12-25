import base64
import io
from collections.abc import Callable, Generator
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.runtime_config import get_effective_config
from app.core.storage import StorageDownload, StorageObject
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import IdentityUser, TenantModuleAccess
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
        permissions=[
            "analytics:dashboard:read",
            "admin:read",
            "admin:config:write",
            "style:manage",
        ],
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(days=1),
    )


@dataclass
class AdminConfigRouteContext:
    client: TestClient
    session_factory: Callable[[], Session]


class _MemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_bytes(
        self,
        path: str,
        content_type: str,
        data: bytes,
        *,
        public_read: bool = False,
    ) -> StorageObject:
        del public_read
        self.objects[path] = data
        return StorageObject(
            path=path,
            url=f"memory://{path}",
            content_type=content_type,
            size_bytes=len(data),
        )

    def put_json(self, path: str, data) -> StorageObject:
        raise NotImplementedError

    def open_object(self, path: str) -> StorageDownload:
        data = self.objects[path]
        return StorageDownload(
            body=io.BytesIO(data),
            content_type="image/png",
            content_length=len(data),
        )

    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://assets.example/{path}?expires={expires_seconds}"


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
        seed_session.add(
            IdentityUser(
                id="admin-user-id",
                email="admin@example.com",
                password_hash="x",
            )
        )
        seed_default_style_templates(seed_session)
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


def test_dashboard_uses_dedicated_overview_permission(
    ctx: AdminConfigRouteContext,
) -> None:
    app.dependency_overrides[require_subject] = lambda: replace(
        _make_admin_subject(), permissions=["admin:read"]
    )
    try:
        forbidden = ctx.client.get("/api/v1/admin/dashboard/summary")
        app.dependency_overrides[require_subject] = lambda: replace(
            _make_admin_subject(), permissions=["analytics:dashboard:read"]
        )
        allowed = ctx.client.get("/api/v1/admin/dashboard/summary")
    finally:
        app.dependency_overrides[require_subject] = _make_admin_subject

    assert forbidden.status_code == 403
    assert allowed.status_code == 200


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


def test_rendering_config_style_reference_mode(
    ctx: AdminConfigRouteContext,
) -> None:
    base = ctx.client.get("/api/v1/admin/config/rendering").json()
    assert base["render_style_reference_mode"] == "dual_fallback"

    response = ctx.client.patch(
        "/api/v1/admin/config/rendering",
        json={"render_style_reference_mode": "required"},
    )
    assert response.status_code == 200
    assert response.json()["render_style_reference_mode"] == "required"

    with ctx.session_factory() as session:
        config = get_effective_config(session, DEFAULT_TENANT_ID)
    assert config.render_style_reference_mode == "required"

    invalid = ctx.client.patch(
        "/api/v1/admin/config/rendering",
        json={"render_style_reference_mode": "disabled"},
    )
    assert invalid.status_code == 422


def test_style_reference_asset_admin_lifecycle(
    ctx: AdminConfigRouteContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = _MemoryStorage()
    monkeypatch.setattr(
        "app.domains.admin.router.build_storage",
        lambda _settings: storage,
    )
    assert ctx.client.get("/api/v1/admin/style-templates").status_code == 200
    output = io.BytesIO()
    Image.new("RGB", (320, 256), (210, 190, 160)).save(output, format="PNG")

    created = ctx.client.post(
        "/api/v1/admin/style-templates/style-modern-minimal/style-reference-assets",
        json={
            "room_family": "bedroom",
            "image_base64": base64.b64encode(output.getvalue()).decode("ascii"),
            "mime_type": "image/png",
            "source_name": "licensed fixture",
            "license_name": "internal",
        },
    )
    assert created.status_code == 201
    asset = created.json()
    assert asset["status"] == "draft"
    assert asset["revision"] == 1
    assert "quality_status" not in asset
    assert "license_status" not in asset
    assert storage.objects[asset["object_path"]]

    reviewed = ctx.client.patch(
        f"/api/v1/admin/style-reference-assets/{asset['id']}",
        json={"status": "active"},
    )
    assert reviewed.status_code == 200
    assert reviewed.json()["status"] == "active"

    listed = ctx.client.get(
        "/api/v1/admin/style-templates/style-modern-minimal/style-reference-assets",
        params={"room_family": "bedroom"},
    )
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [asset["id"]]
    assert listed.json()[0]["preview_url"].startswith("https://assets.example/")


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


def test_sms_config_get_patch_mask_and_reset(
    ctx: AdminConfigRouteContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from cryptography.fernet import Fernet

    from app.core.config import _clear_settings_cache
    from app.core.runtime_config import invalidate_cache

    monkeypatch.setenv("AI_INTERIOR_CONFIG_ENCRYPTION_KEY", Fernet.generate_key().decode())
    _clear_settings_cache()
    invalidate_cache()
    try:
        initial = ctx.client.get("/api/v1/admin/config/sms")
        assert initial.status_code == 200
        assert initial.json()["plan_web_sms_region"] == "ap-guangzhou"
        assert initial.json()["tencent_secret_id_configured"] is False

        patched = ctx.client.patch(
            "/api/v1/admin/config/sms",
            json={
                "plan_web_enabled": True,
                "plan_web_sms_daily_limit": 5000,
                "plan_web_sms_region": "ap-nanjing",
                "plan_web_sms_sdk_app_id": "1400123456",
                "plan_web_sms_sign_name": "测试签名",
                "plan_web_sms_template_id": "998877",
                "plan_web_captcha_app_id": 2001234567,
                "plan_web_tencent_secret_id": "AKID_TEST_SECRET_ID_1234",
                "plan_web_tencent_secret_key": "TENCENT_SECRET_KEY_5678",
                "plan_web_captcha_app_secret_key": "CAPTCHA_SECRET_KEY_9012",
            },
        )
        assert patched.status_code == 200
        body = patched.json()
        assert body["plan_web_enabled"] is True
        assert body["plan_web_sms_daily_limit"] == 5000
        assert body["plan_web_sms_region"] == "ap-nanjing"
        assert body["plan_web_sms_sdk_app_id"] == "1400123456"
        assert body["plan_web_sms_sign_name"] == "测试签名"
        assert body["plan_web_sms_template_id"] == "998877"
        assert body["plan_web_captcha_app_id"] == 2001234567
        assert body["tencent_secret_id_configured"] is True
        assert body["tencent_secret_key_configured"] is True
        assert body["captcha_app_secret_key_configured"] is True
        assert "AKID_TEST_SECRET_ID_1234" not in patched.text
        assert "TENCENT_SECRET_KEY_5678" not in patched.text
        assert "CAPTCHA_SECRET_KEY_9012" not in patched.text

        with ctx.session_factory() as session:
            effective = get_effective_config(session, DEFAULT_TENANT_ID)
        assert effective.plan_web_enabled is True
        assert effective.plan_web_sms_daily_limit == 5000
        assert effective.plan_web_tencent_secret_id == "AKID_TEST_SECRET_ID_1234"
        assert effective.plan_web_tencent_secret_key == "TENCENT_SECRET_KEY_5678"
        assert effective.plan_web_captcha_app_secret_key == "CAPTCHA_SECRET_KEY_9012"

        reset_resp = ctx.client.post(
            "/api/v1/admin/config/sms/reset",
            json={"fields": ["plan_web_tencent_secret_key"]},
        )
        assert reset_resp.status_code == 200
        after_reset = ctx.client.get("/api/v1/admin/config/sms").json()
        assert after_reset["tencent_secret_key_configured"] is False
        assert after_reset["tencent_secret_id_configured"] is True
    finally:
        _clear_settings_cache()
        invalidate_cache()
