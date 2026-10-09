from collections.abc import Callable, Generator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import secret_crypto
from app.core.config import Settings, get_settings
from app.core.tenancy import DEFAULT_TENANT_ID, TenantContext, get_default_tenant_context
from app.db import models as db_models
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.ai_models.models import AiModelConfig
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
from app.domains.users.router import get_wechat_client
from app.integrations.wechat.client import WechatLoginIdentity, WechatPhoneIdentity
from app.main import app
from app.workers import tasks as worker_tasks


@dataclass
class RenderJobRouteContext:
    client: TestClient
    enqueued_job_ids: list[str]
    restore_delay: Callable[[], None]
    session_factory: Callable[[], Session]
    tenant_context: dict[str, TenantContext]


class FakeWechatClient:
    def exchange_login_code(self, code: str) -> WechatLoginIdentity:
        return WechatLoginIdentity(openid=code)

    def exchange_phone_code(self, code: str) -> WechatPhoneIdentity:
        return WechatPhoneIdentity(phone="13800000000")


def build_render_job_route_context(
    settings: Settings | None = None,
    *,
    tenant_id: str = DEFAULT_TENANT_ID,
    seed_default_model: bool = True,
) -> RenderJobRouteContext:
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

    test_settings = settings or Settings(
        admin_local_password="local-admin-password",
        admin_local_username="local-admin",
        daily_free_quota=1,
    )
    tenant_context = {
        "value": TenantContext(tenant_id=tenant_id, tenant_name=f"Tenant {tenant_id}")
    }
    enqueued_job_ids: list[str] = []
    original_delay = worker_tasks.process_render_job.delay
    worker_tasks.process_render_job.delay = lambda job_id: enqueued_job_ids.append(job_id)

    if seed_default_model:
        seed = session_factory()
        seed.add(
            AiModelConfig(
                id=f"model-{tenant_id}",
                tenant_id=tenant_id,
                name=f"Default {tenant_id}",
                provider_preset="wanxiang",
                protocol="ali_multimodal",
                endpoint_mode="base_url",
                endpoint="https://api.example.com/v1",
                model_id="wan2.7-image-pro",
                api_key_ciphertext=secret_crypto.encrypt("route-key"),
                parameters_json={"quality": "low", "render_mode": "edit"},
                is_default=True,
                verification_status="passed",
            )
        )
        seed.commit()
        seed.close()

    from app.domains.styles.seed import seed_default_style_templates

    style_seed = session_factory()
    seed_default_style_templates(style_seed)
    style_seed.commit()
    style_seed.close()

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_default_tenant_context] = lambda: tenant_context["value"]
    app.dependency_overrides[get_wechat_client] = lambda: FakeWechatClient()
    return RenderJobRouteContext(
        client=TestClient(app),
        enqueued_job_ids=enqueued_job_ids,
        restore_delay=lambda: setattr(worker_tasks.process_render_job, "delay", original_delay),
        session_factory=session_factory,
        tenant_context=tenant_context,
    )


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    context = build_render_job_route_context()
    try:
        yield context.client
    finally:
        context.restore_delay()
        app.dependency_overrides.clear()

def login(client: TestClient) -> dict:
    response = client.post(
        "/api/v1/auth/wechat-login",
        json={"code": "wechat-openid-render-001"},
    )
    assert response.status_code == 200
    return response.json()


def user_auth_headers(session: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {session['session_token']}"}


def login_with_openid(client: TestClient, openid: str) -> dict:
    response = client.post(
        "/api/v1/auth/wechat-login",
        json={"code": openid},
    )
    assert response.status_code == 200
    return response.json()


def create_render_job(client, session, plan_id="kjl-sz-sunshine-a2"):
    """只播种历史任务；被删除的新建入口不再参与读/重试验收。"""
    from uuid import uuid4

    from app.domains.quotas.service import QuotaService
    snapshot = client.post(f"/api/v1/floorplans/{plan_id}/snapshots",
                           headers=user_auth_headers(session)).json()
    dependency = app.dependency_overrides[get_db_session]()
    db = next(dependency)
    try:
        job = db_models.RenderJob(id=str(uuid4()), user_id=session["user_id"],
            tenant_id=DEFAULT_TENANT_ID, status="QUEUED",
            floor_plan_snapshot_id=snapshot["floor_plan_snapshot"]["id"],
            structure_snapshot_id=snapshot["structure_snapshot"]["id"],
            style_template_id="style-modern-minimal")
        db.add(job)
        db.add(db_models.RenderScene(id=str(uuid4()), render_job_id=job.id,
            structure_room_id="843", room_type="客厅", status="PENDING"))
        db.commit()
        QuotaService(db, 3).deduct_for_render_job(session["user_id"], job.id)
        job_id = job.id
    finally:
        dependency.close()
    response = client.get(f"/api/v1/render-jobs/{job_id}", headers=user_auth_headers(session))
    assert response.status_code == 200, response.text
    return response.json()


def test_get_render_job_route_returns_created_job_for_owner(
    client: TestClient,
) -> None:
    session = login(client)
    created = create_render_job(client, session)

    response = client.get(
        f"/api/v1/render-jobs/{created['id']}",
        headers=user_auth_headers(session),
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == created["id"]
    assert payload["user_id"] == session["user_id"]
    assert payload["status"] == RenderJobStatus.QUEUED


def test_render_job_routes_require_wechat_session(client):
    assert client.get("/api/v1/render-jobs/not-found").status_code == 401
    assert client.post("/api/v1/render-jobs", json={}).status_code == 404


def test_render_job_routes_reject_forged_user_header(client):
    session = login(client)
    response = client.get("/api/v1/render-jobs/not-found",
                          headers={"X-Mock-User-Id": session["user_id"]})
    assert response.status_code == 401


def test_get_render_job_route_returns_404_for_unknown_job(client: TestClient) -> None:
    session = login(client)

    response = client.get(
        "/api/v1/render-jobs/not-found",
        headers=user_auth_headers(session),
    )

    assert response.status_code == 404


def test_retry_and_quota_reversal_routes_for_failed_job() -> None:
    context = build_render_job_route_context(
        Settings(
            admin_local_password="local-admin-password",
            admin_local_username="local-admin",
            daily_free_quota=2,
        )
    )
    try:
        session = login_with_openid(
            context.client, "wechat-openid-render-retry-route-001"
        )
        job = create_render_job(context.client, session)
        scene_id = job["scenes"][0]["id"]
        with context.session_factory() as db:
            scene = db.get(db_models.RenderScene, scene_id)
            assert scene is not None
            scene.status = RenderSceneStatus.FAILED.value
            scene.failure_origin = "provider"
            render_job = db.get(db_models.RenderJob, job["id"])
            assert render_job is not None
            render_job.status = RenderJobStatus.FAILED.value
            db.commit()

        retry_response = context.client.post(
            f"/api/v1/render-jobs/{job['id']}/scenes/{scene_id}/retry",
            headers=user_auth_headers(session),
        )
        assert retry_response.status_code == 200
        assert retry_response.json()["status"] == RenderJobStatus.RENDERING
        assert retry_response.json()["scenes"][0]["status"] == RenderSceneStatus.PENDING
        assert job["id"] in context.enqueued_job_ids

        with context.session_factory() as db:
            scene = db.get(db_models.RenderScene, scene_id)
            assert scene is not None
            scene.status = RenderSceneStatus.FAILED.value
            scene.failure_origin = "provider"
            scene.retry_count = 3
            render_job = db.get(db_models.RenderJob, job["id"])
            assert render_job is not None
            render_job.status = RenderJobStatus.FAILED.value
            db.commit()

        limited = context.client.post(
            f"/api/v1/render-jobs/{job['id']}/scenes/{scene_id}/retry",
            headers=user_auth_headers(session),
        )
        assert limited.status_code == 409

        reversal = context.client.post(
            f"/api/v1/render-jobs/{job['id']}/quota-reversal",
            headers=user_auth_headers(session),
        )
        assert reversal.status_code == 200
        assert reversal.json()["used"] == 0
        assert reversal.json()["remaining"] == reversal.json()["daily_limit"]
    finally:
        context.restore_delay()
        app.dependency_overrides.clear()
