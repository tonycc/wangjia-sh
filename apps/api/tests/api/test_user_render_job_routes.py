from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.rendering.schemas import RenderJobStatus
from app.domains.users.router import get_wechat_client
from app.integrations.wechat.client import WechatLoginIdentity, WechatPhoneIdentity
from app.main import app
from app.workers import tasks as worker_tasks
from tests.helpers.ai_models import seed_default_ai_model


class FakeWechatClient:
    def exchange_login_code(self, code: str) -> WechatLoginIdentity:
        return WechatLoginIdentity(openid=code)

    def exchange_phone_code(self, code: str) -> WechatPhoneIdentity:
        return WechatPhoneIdentity(phone="13800000000")


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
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

    seed_session = session_factory()
    seed_default_ai_model(seed_session)
    from app.domains.styles.seed import seed_default_style_templates

    seed_default_style_templates(seed_session)
    seed_session.commit()
    seed_session.close()

    original_delay = worker_tasks.process_render_job.delay
    worker_tasks.process_render_job.delay = lambda job_id: None
    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_settings] = lambda: Settings(
        admin_local_password="local-admin-password"
    )
    app.dependency_overrides[get_wechat_client] = lambda: FakeWechatClient()
    try:
        yield TestClient(app)
    finally:
        worker_tasks.process_render_job.delay = original_delay
        app.dependency_overrides.clear()


def login(client: TestClient, openid: str = "wechat-openid-user-jobs-001") -> dict:
    response = client.post(
        "/api/v1/auth/wechat-login",
        json={"code": openid},
    )
    assert response.status_code == 200
    return response.json()


def user_auth_headers(session: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {session['session_token']}"}


def create_render_job(
    client: TestClient,
    session: dict,
    plan_id: str = "kjl-sz-sunshine-a2",
) -> dict:
    from tests.api.test_render_job_routes import prepare_render_binding

    structure_snapshot_id, token = prepare_render_binding(client, session, plan_id=plan_id)
    response = client.post(
        "/api/v1/render-jobs",
        headers=user_auth_headers(session),
        json={
            "plan_id": plan_id,
            "style_template_id": "style-modern-minimal",
            "structure_snapshot_id": structure_snapshot_id,
            "binding_preparation_token": token,
            "structure_room_ids": ["843"],
            "room_cameras": [{
                "room_id": "843",
                "eye_x_mm": -17800,
                "eye_y_mm": -1700,
                "target_x_mm": -14500,
                "target_y_mm": 500,
                "eye_height_mm": 1600,
                "target_height_mm": 1000,
                "fov_horizontal_deg": 65,
            }],
        },
    )
    assert response.status_code == 201
    return response.json()


def test_list_user_render_jobs_requires_wechat_session(client: TestClient) -> None:
    response = client.get("/api/v1/users/me/render-jobs")

    assert response.status_code == 401


def test_list_user_render_jobs_returns_current_user_jobs(
    client: TestClient,
) -> None:
    session = login(client)
    created = create_render_job(client, session)

    response = client.get(
        "/api/v1/users/me/render-jobs",
        headers=user_auth_headers(session),
    )

    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 1
    item = payload[0]
    assert item["id"] == created["id"]
    assert item["status"] == RenderJobStatus.QUEUED
    assert item["floor_plan_snapshot"]["source_plan_id"] == "kjl-sz-sunshine-a2"
    assert item["style_template"]["code"] == "modern_minimal"
    assert item["completed_scene_count"] == 0
    assert item["failed_scene_count"] == 0
    assert item["failure_summary"] is None
    assert item["created_at"]
    assert item["updated_at"]
    assert "structure_snapshot" not in item
    assert "scenes" not in item


def test_list_user_render_jobs_does_not_return_other_users_jobs(
    client: TestClient,
) -> None:
    user_a = login(client, "wechat-openid-user-jobs-a")
    user_b = login(client, "wechat-openid-user-jobs-b")
    user_a_job = create_render_job(client, user_a)
    user_b_job = create_render_job(client, user_b)

    response = client.get(
        "/api/v1/users/me/render-jobs",
        headers=user_auth_headers(user_a),
    )

    assert response.status_code == 200
    job_ids = [item["id"] for item in response.json()]
    assert job_ids == [user_a_job["id"]]
    assert user_b_job["id"] not in job_ids


def test_list_user_render_jobs_supports_status_filter(
    client: TestClient,
) -> None:
    session = login(client)
    created = create_render_job(client, session)

    matching_response = client.get(
        "/api/v1/users/me/render-jobs",
        headers=user_auth_headers(session),
        params={"status": RenderJobStatus.QUEUED},
    )
    failed_response = client.get(
        "/api/v1/users/me/render-jobs",
        headers=user_auth_headers(session),
        params={"status": RenderJobStatus.FAILED},
    )

    assert matching_response.status_code == 200
    assert [item["id"] for item in matching_response.json()] == [created["id"]]
    assert failed_response.status_code == 200
    assert failed_response.json() == []
