from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db_session
from app.domains.rendering.schemas import RenderJobStatus
from app.main import app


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

    app.dependency_overrides[get_db_session] = override_db_session
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def login(client: TestClient, openid: str = "mock-openid-user-jobs-001") -> dict:
    response = client.post(
        "/api/v1/auth/mock-wechat-login",
        json={"openid": openid},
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


def test_list_user_render_jobs_requires_mock_user_header(client: TestClient) -> None:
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
    user_a = login(client, "mock-openid-user-jobs-a")
    user_b = login(client, "mock-openid-user-jobs-b")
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
