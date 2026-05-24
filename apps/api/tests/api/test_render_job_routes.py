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
from app.main import app
from app.workers import tasks as worker_tasks


@dataclass
class RenderJobRouteContext:
    client: TestClient
    session_factory: Callable[[], Session]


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
        daily_free_quota=1,
        render_job_queue_backend="noop",
        admin_api_token="local-admin-token",
    )
    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_settings] = lambda: test_settings
    return RenderJobRouteContext(
        client=TestClient(app),
        session_factory=session_factory,
    )


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    context = build_render_job_route_context()
    try:
        yield context.client
    finally:
        app.dependency_overrides.clear()


def login(client: TestClient) -> dict:
    response = client.post(
        "/api/v1/auth/mock-wechat-login",
        json={"openid": "mock-openid-render-001"},
    )
    assert response.status_code == 200
    return response.json()


def user_auth_headers(session: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {session['session_token']}"}


def admin_auth_headers() -> dict[str, str]:
    return {"Authorization": "Bearer local-admin-token"}


def login_with_openid(client: TestClient, openid: str) -> dict:
    response = client.post(
        "/api/v1/auth/mock-wechat-login",
        json={"openid": openid},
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
    assert [scene["room_type"] for scene in payload["scenes"]] == [
        "living_room",
        "master_bedroom",
    ]
    assert [scene["status"] for scene in payload["scenes"]] == [
        RenderSceneStatus.PENDING,
        RenderSceneStatus.PENDING,
    ]
    assert payload["completed_scene_count"] == 0
    assert payload["failed_scene_count"] == 0
    assert quota_response.status_code == 200
    assert quota_response.json()["remaining"] == 0


def test_create_render_job_route_enqueues_celery_task_when_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = build_render_job_route_context(
        settings=Settings(render_job_queue_backend="celery"),
    )
    enqueued_job_ids: list[str] = []
    monkeypatch.setattr(
        worker_tasks.process_render_job,
        "delay",
        lambda job_id: enqueued_job_ids.append(job_id),
    )

    try:
        session = login(context.client)
        payload = create_render_job(context.client, session)
    finally:
        app.dependency_overrides.clear()

    assert enqueued_job_ids == [payload["id"]]


def test_create_render_job_route_runs_inline_pipeline_when_configured(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    settings = Settings(
        render_job_queue_backend="inline",
        object_storage_local_root=str(tmp_path),
        object_storage_public_base_url="http://assets.test",
    )
    context = build_render_job_route_context(settings=settings)
    monkeypatch.setattr(worker_tasks, "SessionLocal", context.session_factory)

    try:
        session = login(context.client)
        payload = create_render_job(context.client, session)
    finally:
        app.dependency_overrides.clear()

    assert payload["status"] == RenderJobStatus.SUCCEEDED
    assert payload["completed_scene_count"] == 2
    assert payload["failed_scene_count"] == 0
    assert all(scene["status"] == RenderSceneStatus.SUCCEEDED for scene in payload["scenes"])
    assert all(scene["assets"] for scene in payload["scenes"])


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
        headers=admin_auth_headers(),
    )
    other_user_response = client.get(
        f"/api/v1/admin/render-jobs/{created['id']}",
        headers=user_auth_headers(other_session),
    )
    missing_admin_response = client.get(f"/api/v1/admin/render-jobs/{created['id']}")
    not_found_response = client.get(
        "/api/v1/admin/render-jobs/not-found",
        headers=admin_auth_headers(),
    )

    assert admin_response.status_code == 200
    payload = admin_response.json()
    assert payload["id"] == created["id"]
    assert payload["user_id"] == owner_session["user_id"]
    assert payload["status"] == RenderJobStatus.QUEUED
    assert other_user_response.status_code == 401
    assert missing_admin_response.status_code == 401
    assert not_found_response.status_code == 404


def test_render_job_routes_require_mock_user_header(client: TestClient) -> None:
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


def test_render_job_routes_reject_forged_mock_user_header(client: TestClient) -> None:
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
    context = build_render_job_route_context(
        Settings(render_job_queue_backend="noop", daily_free_quota=1)
    )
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
        app.dependency_overrides.clear()

    assert response.status_code == 409
    assert response.json()["detail"] == "今日免费生成次数已用完，请明天再试。"
