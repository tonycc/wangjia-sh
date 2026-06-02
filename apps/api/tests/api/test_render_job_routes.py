from collections.abc import Callable, Generator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.session import get_db_session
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


class FakeWechatClient:
    def exchange_login_code(self, code: str) -> WechatLoginIdentity:
        return WechatLoginIdentity(openid=code)

    def exchange_phone_code(self, code: str) -> WechatPhoneIdentity:
        return WechatPhoneIdentity(phone="13800000000")


def build_render_job_route_context(
    settings: Settings | None = None,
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
    enqueued_job_ids: list[str] = []
    original_delay = worker_tasks.process_render_job.delay
    worker_tasks.process_render_job.delay = lambda job_id: enqueued_job_ids.append(job_id)
    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_wechat_client] = lambda: FakeWechatClient()
    return RenderJobRouteContext(
        client=TestClient(app),
        enqueued_job_ids=enqueued_job_ids,
        restore_delay=lambda: setattr(worker_tasks.process_render_job, "delay", original_delay),
        session_factory=session_factory,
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


def admin_auth_headers(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/v1/admin/auth/login",
        json={"username": "local-admin", "password": "local-admin-password"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['session_token']}"}


def login_with_openid(client: TestClient, openid: str) -> dict:
    response = client.post(
        "/api/v1/auth/wechat-login",
        json={"code": openid},
    )
    assert response.status_code == 200
    return response.json()


def create_render_job(
    client: TestClient,
    session: dict,
    plan_id: str = "kjl-sz-sunshine-a2",
) -> dict:
    response = client.post(
        "/api/v1/render-jobs",
        headers=user_auth_headers(session),
        json={
            "plan_id": plan_id,
            "style_template_id": "style-modern-minimal",
        },
    )
    assert response.status_code == 201
    return response.json()


def test_create_render_job_route_returns_initial_job_and_consumes_quota(
    client: TestClient,
) -> None:
    session = login(client)

    payload = create_render_job(client, session)
    quota_response = client.get(
        "/api/v1/quotas/me/today",
        headers=user_auth_headers(session),
    )

    assert payload["user_id"] == session["user_id"]
    assert payload["status"] == RenderJobStatus.QUEUED
    assert payload["floor_plan_snapshot"]["source_plan_id"] == "kjl-sz-sunshine-a2"
    assert payload["structure_snapshot"]["rooms"]
    assert payload["style_template"]["code"] == "modern_minimal"
    assert [scene["room_type"] for scene in payload["scenes"]] == ["未命名"]
    assert [scene["status"] for scene in payload["scenes"]] == [
        RenderSceneStatus.PENDING,
    ]
    assert payload["completed_scene_count"] == 0
    assert payload["failed_scene_count"] == 0
    assert quota_response.status_code == 200
    assert quota_response.json()["remaining"] == 0


def test_create_render_job_route_uses_room_name_overrides(
    client: TestClient,
) -> None:
    session = login_with_openid(client, "wechat-openid-render-room-name-001")

    response = client.post(
        "/api/v1/render-jobs",
        headers=user_auth_headers(session),
        json={
            "plan_id": "kjl-sz-sunshine-a2",
            "style_template_id": "style-modern-minimal",
            "room_name_overrides": [
                {
                    "room_id": "843",
                    "name": "客餐厅",
                }
            ],
        },
    )

    assert response.status_code == 201
    assert [scene["room_type"] for scene in response.json()["scenes"]] == ["客餐厅"]


def test_create_render_job_route_enqueues_celery_task_when_configured(
) -> None:
    context = build_render_job_route_context(
        settings=Settings(
            admin_local_password="local-admin-password",
            admin_local_username="local-admin",
            render_job_queue_backend="celery",
        ),
    )

    try:
        session = login(context.client)
        payload = create_render_job(context.client, session)
    finally:
        context.restore_delay()
        app.dependency_overrides.clear()

    assert context.enqueued_job_ids == [payload["id"]]


def test_create_render_job_route_is_idempotent_with_idempotency_key(
    client: TestClient,
) -> None:
    session = login(client)
    headers = {
        **user_auth_headers(session),
        "Idempotency-Key": "miniapp-create-job-001",
    }

    first_response = client.post(
        "/api/v1/render-jobs",
        headers=headers,
        json={
            "plan_id": "kjl-sz-sunshine-a2",
            "style_template_id": "style-modern-minimal",
        },
    )
    second_response = client.post(
        "/api/v1/render-jobs",
        headers=headers,
        json={
            "plan_id": "kjl-sz-sunshine-a2",
            "style_template_id": "style-modern-minimal",
        },
    )
    quota_response = client.get(
        "/api/v1/quotas/me/today",
        headers=user_auth_headers(session),
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 201
    assert second_response.json()["id"] == first_response.json()["id"]
    assert quota_response.json()["used"] == 1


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


def test_admin_get_render_job_route_can_read_any_job(client: TestClient) -> None:
    owner_session = login_with_openid(client, "mock-openid-render-owner")
    other_session = login_with_openid(client, "mock-openid-render-other")
    created = create_render_job(client, owner_session)

    admin_response = client.get(
        f"/api/v1/admin/render-jobs/{created['id']}",
        headers=admin_auth_headers(client),
    )
    other_user_response = client.get(
        f"/api/v1/admin/render-jobs/{created['id']}",
        headers=user_auth_headers(other_session),
    )
    missing_admin_response = client.get(f"/api/v1/admin/render-jobs/{created['id']}")
    not_found_response = client.get(
        "/api/v1/admin/render-jobs/not-found",
        headers=admin_auth_headers(client),
    )

    assert admin_response.status_code == 200
    payload = admin_response.json()
    assert payload["id"] == created["id"]
    assert payload["user_id"] == owner_session["user_id"]
    assert payload["status"] == RenderJobStatus.QUEUED
    assert other_user_response.status_code == 401
    assert missing_admin_response.status_code == 401
    assert not_found_response.status_code == 404


def test_render_job_routes_require_wechat_session(client: TestClient) -> None:
    create_response = client.post(
        "/api/v1/render-jobs",
        json={
            "plan_id": "kjl-sz-sunshine-a2",
            "style_template_id": "style-modern-minimal",
        },
    )
    get_response = client.get("/api/v1/render-jobs/not-found")

    assert create_response.status_code == 401
    assert get_response.status_code == 401


def test_render_job_routes_reject_forged_user_header(client: TestClient) -> None:
    session = login(client)

    response = client.post(
        "/api/v1/render-jobs",
        headers={"X-Mock-User-Id": session["user_id"]},
        json={
            "plan_id": "kjl-sz-sunshine-a2",
            "style_template_id": "style-modern-minimal",
        },
    )

    assert response.status_code == 401


def test_get_render_job_route_returns_404_for_unknown_job(client: TestClient) -> None:
    session = login(client)

    response = client.get(
        "/api/v1/render-jobs/not-found",
        headers=user_auth_headers(session),
    )

    assert response.status_code == 404


def test_create_render_job_route_returns_404_for_unknown_plan(
    client: TestClient,
) -> None:
    session = login(client)

    response = client.post(
        "/api/v1/render-jobs",
        headers=user_auth_headers(session),
        json={
            "plan_id": "not-found",
            "style_template_id": "style-modern-minimal",
        },
    )

    assert response.status_code == 404


def test_create_render_job_route_returns_409_when_quota_exceeded() -> None:
    context = build_render_job_route_context(Settings(daily_free_quota=1))
    try:
        session = login(context.client)
        create_render_job(context.client, session)

        response = context.client.post(
            "/api/v1/render-jobs",
            headers=user_auth_headers(session),
            json={
                "plan_id": "kjl-sz-sunshine-a2",
                "style_template_id": "style-modern-minimal",
            },
        )
    finally:
        context.restore_delay()
        app.dependency_overrides.clear()

    assert response.status_code == 409
    assert response.json()["detail"] == "今日免费生成次数已用完，请明天再试。"


def test_create_render_job_route_uses_saved_admin_quota_config() -> None:
    context = build_render_job_route_context(
        Settings(
            admin_local_password="local-admin-password",
            admin_local_username="local-admin",
            daily_free_quota=1,
        )
    )
    try:
        session = login(context.client)
        config_response = context.client.patch(
            "/api/v1/admin/config/quota",
            headers=admin_auth_headers(context.client),
            json={"daily_free_quota": 2},
        )
        first_job = create_render_job(context.client, session, plan_id="kjl-sz-sunshine-a2")
        second_job = create_render_job(context.client, session, plan_id="kjl-sz-sunshine-b1")
        quota_response = context.client.get(
            "/api/v1/quotas/me/today",
            headers=user_auth_headers(session),
        )
    finally:
        context.restore_delay()
        app.dependency_overrides.clear()

    assert config_response.status_code == 200
    assert first_job["id"] != second_job["id"]
    assert quota_response.status_code == 200
    assert quota_response.json() == {"daily_limit": 2, "used": 2, "remaining": 0}
