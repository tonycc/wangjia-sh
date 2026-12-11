"""端到端验收：通过 AI_INTERIOR_MINIAPP_TENANT_ID 将小程序（C 端）指向指定租户。"""

from collections.abc import Generator
from dataclasses import dataclass
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Polygon
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import secret_crypto
from app.core.config import get_settings
from app.core.runtime_config import invalidate_cache
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.design_assets.models import DesignAssetDerivationJob
from app.domains.identity.models import Tenant
from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.rendering.router import get_design_model_storage
from app.domains.rendering.structure_validation import structure_snapshot_source
from app.domains.users.router import get_wechat_client
from app.integrations.wechat.client import WechatLoginIdentity, WechatPhoneIdentity
from app.main import app
from app.workers import tasks as worker_tasks
from tests.domains.design_assets._ready_asset import seed_ready_asset
from tests.helpers.ai_models import seed_default_ai_model

PLAN_ID = "kjl-sz-sunshine-a2"
STYLE_ID = "style-modern-minimal"
CUSTOM_TENANT_ID = "tenant-miniapp-custom-001"
CUSTOM_TENANT_CODE = "wangjia_custom"


class _FakeWechatClient:
    def exchange_login_code(self, code: str) -> WechatLoginIdentity:
        return WechatLoginIdentity(openid=code)

    def exchange_phone_code(self, code: str) -> WechatPhoneIdentity:
        return WechatPhoneIdentity(phone="13800000000")


class _SigningStorage:
    def signed_url(self, path: str, expires_seconds: int) -> str:
        return f"https://cdn.test/{path}?expires={expires_seconds}"


@dataclass
class _RoutingContext:
    client: TestClient
    session_factory: sessionmaker
    enqueued: list[str]


@pytest.fixture
def routing_ctx() -> Generator[_RoutingContext, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_factory() as db:
        db.add_all(
            [
                Tenant(
                    id=DEFAULT_TENANT_ID,
                    code=DEFAULT_TENANT_ID,
                    name="系统默认租户",
                    status="active",
                ),
                Tenant(
                    id=CUSTOM_TENANT_ID,
                    code=CUSTOM_TENANT_CODE,
                    name="指定业务租户",
                    status="active",
                ),
            ]
        )
        # system_default 与自定义租户配置显著不同的值，验证完全隔离
        db.add_all(
            [
                db_models.AdminConfig(
                    id=str(uuid4()),
                    tenant_id=DEFAULT_TENANT_ID,
                    key="feature_flags",
                    value_json={"consult_lead_enabled": True},
                ),
                db_models.AdminConfig(
                    id=str(uuid4()),
                    tenant_id=DEFAULT_TENANT_ID,
                    key="quota",
                    value_json={"daily_free_quota": 1},
                ),
                db_models.AdminConfig(
                    id=str(uuid4()),
                    tenant_id=DEFAULT_TENANT_ID,
                    key="wechat",
                    value_json={
                        "wechat_app_id": "wx-default-appid",
                        "wechat_app_secret": secret_crypto.encrypt("wx-default-secret"),
                    },
                ),
                db_models.AdminConfig(
                    id=str(uuid4()),
                    tenant_id=CUSTOM_TENANT_ID,
                    key="feature_flags",
                    value_json={"consult_lead_enabled": False},
                ),
                db_models.AdminConfig(
                    id=str(uuid4()),
                    tenant_id=CUSTOM_TENANT_ID,
                    key="quota",
                    value_json={"daily_free_quota": 7},
                ),
                db_models.AdminConfig(
                    id=str(uuid4()),
                    tenant_id=CUSTOM_TENANT_ID,
                    key="wechat",
                    value_json={
                        "wechat_app_id": "wx-custom-appid",
                        "wechat_app_secret": secret_crypto.encrypt("wx-custom-secret"),
                    },
                ),
            ]
        )
        # 仅为自定义租户配置默认 AI 模型与 3D 家具资产（system_default 故意不配）
        seed_default_ai_model(db, tenant_id=CUSTOM_TENANT_ID)
        seed_ready_asset(
            db,
            tenant_id=CUSTOM_TENANT_ID,
            asset_id="custom-sofa-1",
            code="custom-sofa-1",
            semantic_category="sofa",
            width_mm=2400,
            depth_mm=950,
            height_mm=850,
            with_optional=True,
        )
        db.get(DesignAssetDerivationJob, "job-custom-sofa-1").result_manifest_json = {
            "toolchain": {"converter_version": "fbx-obj-derivation-v7"}
        }
        db.commit()

    def override_db_session() -> Generator[Session, None, None]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    enqueued: list[str] = []
    original_delay = worker_tasks.process_render_job.delay
    worker_tasks.process_render_job.delay = enqueued.append
    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_design_model_storage] = lambda: _SigningStorage()
    try:
        yield _RoutingContext(TestClient(app), session_factory, enqueued)
    finally:
        worker_tasks.process_render_job.delay = original_delay
        app.dependency_overrides.clear()


def _set_miniapp_tenant(monkeypatch: pytest.MonkeyPatch, target: str) -> None:
    monkeypatch.setenv("AI_INTERIOR_MINIAPP_TENANT_ID", target)
    get_settings.cache_clear()
    invalidate_cache()


def _build_plan_document(ctx: _RoutingContext, headers: dict[str, str]) -> dict:
    snapshot = ctx.client.post(f"/api/v1/floorplans/{PLAN_ID}/snapshots", headers=headers)
    assert snapshot.status_code in (200, 201), snapshot.text
    snapshot_id = snapshot.json()["structure_snapshot"]["id"]
    with ctx.session_factory() as db:
        row = db.get(db_models.StructureSnapshot, snapshot_id)
        model = SpatialModelBuilder().build(structure_snapshot_source(row))
    room = max(
        (r for r in model.rooms if len(r.polygon) >= 3),
        key=lambda r: Polygon([(p.x, p.y) for p in r.polygon]).area,
    )
    point = Polygon([(p.x, p.y) for p in room.polygon]).representative_point()
    return {
        "schemaVersion": 1,
        "catalogVersion": "1",
        "generatorVersion": "1",
        "name": "测试方案",
        "source": {"kujialePlanId": PLAN_ID, "structureSnapshotId": snapshot_id},
        "nodes": {},
        "walls": {},
        "openings": {},
        "structuralElements": {},
        "rooms": {
            "r-main": {
                "type": "living",
                "name": "客厅",
                "floorMaterialId": "floor-wood-1",
                "anchor": {"x": point.x, "y": point.y},
            },
        },
        "furniture": {
            "f-table": {
                "categoryId": "coffee-table",
                "presetId": "coffee-table-1",
                "x": point.x,
                "y": point.y,
                "rotation": 0,
                "width": 800,
                "depth": 500,
                "height": 450,
                "locked": False,
                "origin": "auto",
            },
        },
        "measurements": {},
    }


@pytest.mark.parametrize("configured_value", [CUSTOM_TENANT_CODE, CUSTOM_TENANT_ID])
def test_miniapp_routes_target_configured_tenant(
    routing_ctx: _RoutingContext,
    monkeypatch: pytest.MonkeyPatch,
    configured_value: str,
) -> None:
    _set_miniapp_tenant(monkeypatch, configured_value)

    # 1. 公开应用配置读取指定租户
    app_cfg = routing_ctx.client.get("/api/v1/app-config")
    assert app_cfg.status_code == 200
    assert app_cfg.json()["consult_lead_enabled"] is False

    # 2. 微信客户端凭据读取指定租户
    with routing_ctx.session_factory() as db:
        wx_client = get_wechat_client(db)
        assert wx_client.app_id == "wx-custom-appid"
        assert wx_client.app_secret == "wx-custom-secret"

    # 3. 登录、每日额度、家具模型预览、方案出图均命中指定租户
    app.dependency_overrides[get_wechat_client] = lambda: _FakeWechatClient()
    login_resp = routing_ctx.client.post(
        "/api/v1/auth/wechat-login",
        json={"code": f"openid-{configured_value}"},
    )
    assert login_resp.status_code == 200
    headers = {"Authorization": f"Bearer {login_resp.json()['session_token']}"}

    quota_resp = routing_ctx.client.get("/api/v1/quotas/me/today", headers=headers)
    assert quota_resp.status_code == 200
    assert quota_resp.json()["daily_limit"] == 7

    models_resp = routing_ctx.client.post(
        "/api/v1/plan-furniture-models",
        json={
            "style_template_id": STYLE_ID,
            "items": [
                {
                    "key": "k1",
                    "category_id": "sofa",
                    "width_mm": 2400,
                    "depth_mm": 950,
                    "height_mm": 850,
                    "room_type": "living",
                }
            ],
        },
        headers=headers,
    )
    assert models_resp.status_code == 200, models_resp.text
    assert models_resp.json()["models"][0]["status"] == "resolved"
    assert models_resp.json()["models"][0]["asset_id"] == "custom-sofa-1"

    document = _build_plan_document(routing_ctx, headers)
    job_resp = routing_ctx.client.post(
        "/api/v1/plan-render-jobs",
        json={
            "plan_id": PLAN_ID,
            "document": document,
            "room_id": "r-main",
            "style_template_id": STYLE_ID,
        },
        headers=headers,
    )
    assert job_resp.status_code == 201, job_resp.text
    job_id = job_resp.json()["id"]
    with routing_ctx.session_factory() as db:
        job = db.get(db_models.RenderJob, job_id)
        assert job is not None
        assert job.tenant_id == CUSTOM_TENANT_ID


def test_miniapp_routes_return_503_when_configured_tenant_missing_or_disabled(
    routing_ctx: _RoutingContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_miniapp_tenant(monkeypatch, "non-existent-tenant")
    missing_resp = routing_ctx.client.get("/api/v1/app-config")
    assert missing_resp.status_code == 503

    with routing_ctx.session_factory() as db:
        tenant = db.get(Tenant, CUSTOM_TENANT_ID)
        assert tenant is not None
        tenant.status = "disabled"
        db.commit()

    _set_miniapp_tenant(monkeypatch, CUSTOM_TENANT_CODE)
    disabled_resp = routing_ctx.client.get("/api/v1/app-config")
    assert disabled_resp.status_code == 503
