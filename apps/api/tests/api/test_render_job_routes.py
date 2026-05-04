from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db_session
from app.domains.rendering.schemas import RenderJobStatus, RenderSceneStatus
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


def login(client: TestClient) -> dict:
    response = client.post(
        "/api/v1/auth/mock-wechat-login",
        json={"openid": "mock-openid-render-001"},
    )
    assert response.status_code == 200
    return response.json()


def create_render_job(
    client: TestClient,
    user_id: str,
    plan_id: str = "kjl-sz-sunshine-a2",
) -> dict:
    response = client.post(
        "/api/v1/render-jobs",
        headers={"X-Mock-User-Id": user_id},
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

    payload = create_render_job(client, session["user_id"])
    quota_response = client.get(
        "/api/v1/quotas/me/today",
        headers={"X-Mock-User-Id": session["user_id"]},
    )

    assert payload["user_id"] == session["user_id"]
    assert payload["status"] == RenderJobStatus.STRUCTURE_READY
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


def test_get_render_job_route_returns_created_job_for_owner(
    client: TestClient,
) -> None:
    session = login(client)
    created = create_render_job(client, session["user_id"])

    response = client.get(
        f"/api/v1/render-jobs/{created['id']}",
        headers={"X-Mock-User-Id": session["user_id"]},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == created["id"]
    assert payload["user_id"] == session["user_id"]
    assert payload["status"] == RenderJobStatus.STRUCTURE_READY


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


def test_get_render_job_route_returns_404_for_unknown_job(client: TestClient) -> None:
    session = login(client)

    response = client.get(
        "/api/v1/render-jobs/not-found",
        headers={"X-Mock-User-Id": session["user_id"]},
    )

    assert response.status_code == 404


def test_create_render_job_route_returns_404_for_unknown_plan(
    client: TestClient,
) -> None:
    session = login(client)

    response = client.post(
        "/api/v1/render-jobs",
        headers={"X-Mock-User-Id": session["user_id"]},
        json={
            "plan_id": "not-found",
            "style_template_id": "style-modern-minimal",
        },
    )

    assert response.status_code == 404


def test_create_render_job_route_returns_409_when_quota_exceeded(
    client: TestClient,
) -> None:
    session = login(client)
    create_render_job(client, session["user_id"])

    response = client.post(
        "/api/v1/render-jobs",
        headers={"X-Mock-User-Id": session["user_id"]},
        json={
            "plan_id": "kjl-sz-sunshine-a2",
            "style_template_id": "style-modern-minimal",
        },
    )

    assert response.status_code == 409
