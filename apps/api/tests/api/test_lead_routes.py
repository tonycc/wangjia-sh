from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db_session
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


def login(client: TestClient, openid: str = "mock-openid-lead-route-001") -> dict:
    response = client.post(
        "/api/v1/auth/mock-wechat-login",
        json={"openid": openid},
    )
    assert response.status_code == 200
    return response.json()


def user_auth_headers(session: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {session['session_token']}"}


def admin_auth_headers() -> dict[str, str]:
    return {"Authorization": "Bearer local-admin-token"}


def create_render_job(client: TestClient, session: dict) -> dict:
    response = client.post(
        "/api/v1/render-jobs",
        headers=user_auth_headers(session),
        json={
            "plan_id": "kjl-sz-sunshine-a2",
            "style_template_id": "style-modern-minimal",
        },
    )
    assert response.status_code == 201
    return response.json()


def submit_lead(client: TestClient, session: dict, job_id: str) -> dict:
    response = client.post(
        f"/api/v1/render-jobs/{job_id}/leads",
        headers=user_auth_headers(session),
        json={
            "phone": "13800000000",
            "contact_name": "王先生",
            "city": "深圳",
            "note": "希望周末联系",
        },
    )
    assert response.status_code == 201
    return response.json()


def test_create_lead_route_persists_links_and_admin_list_returns_it(
    client: TestClient,
) -> None:
    session = login(client)
    job = create_render_job(client, session)

    lead = submit_lead(client, session, job["id"])
    list_response = client.get("/api/v1/admin/leads", headers=admin_auth_headers())

    assert lead["user_id"] == session["user_id"]
    assert lead["render_job_id"] == job["id"]
    assert lead["plan_snapshot_id"] == job["floor_plan_snapshot"]["id"]
    assert lead["style_template_id"] == job["style_template"]["id"]
    assert lead["phone"] == "138****0000"
    assert lead["contact_name"] == "王先生"
    assert lead["city"] == "深圳"
    assert lead["note"] == "希望周末联系"
    assert lead["status"] == "new"
    assert list_response.status_code == 200
    assert list_response.json()[0]["phone"] == "138****0000"
    assert [item["id"] for item in list_response.json()] == [lead["id"]]


def test_get_admin_lead_route_returns_detail_and_followups(
    client: TestClient,
) -> None:
    session = login(client)
    job = create_render_job(client, session)
    lead = submit_lead(client, session, job["id"])

    detail_response = client.get(
        f"/api/v1/admin/leads/{lead['id']}",
        headers=admin_auth_headers(),
    )

    assert detail_response.status_code == 200
    detail = detail_response.json()
    assert detail["id"] == lead["id"]
    assert detail["phone"] == "138****0000"
    assert detail["followups"] == []


def test_patch_admin_lead_route_updates_status_and_adds_followup(
    client: TestClient,
) -> None:
    session = login(client)
    job = create_render_job(client, session)
    lead = submit_lead(client, session, job["id"])

    update_response = client.patch(
        f"/api/v1/admin/leads/{lead['id']}",
        headers=admin_auth_headers(),
        json={
            "status": "contacted",
            "follow_up_note": "已电话联系，用户希望周末回访",
        },
    )

    assert update_response.status_code == 200
    updated = update_response.json()
    assert updated["status"] == "contacted"
    assert updated["phone"] == "138****0000"
    assert len(updated["followups"]) == 1
    assert updated["followups"][0]["tenant_id"] == "system_default"
    assert updated["followups"][0]["operator_id"] == "local-admin"
    assert updated["followups"][0]["status"] == "contacted"
    assert updated["followups"][0]["note"] == "已电话联系，用户希望周末回访"


def test_patch_admin_lead_route_rejects_invalid_status(client: TestClient) -> None:
    session = login(client)
    job = create_render_job(client, session)
    lead = submit_lead(client, session, job["id"])

    response = client.patch(
        f"/api/v1/admin/leads/{lead['id']}",
        headers=admin_auth_headers(),
        json={"status": "pending"},
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"status": None, "follow_up_note": None},
        {"follow_up_note": "   "},
    ],
)
def test_patch_admin_lead_route_rejects_empty_updates(
    client: TestClient,
    payload: dict,
) -> None:
    session = login(client)
    job = create_render_job(client, session)
    lead = submit_lead(client, session, job["id"])

    response = client.patch(
        f"/api/v1/admin/leads/{lead['id']}",
        headers=admin_auth_headers(),
        json=payload,
    )
    detail_response = client.get(
        f"/api/v1/admin/leads/{lead['id']}",
        headers=admin_auth_headers(),
    )

    assert response.status_code == 422
    assert detail_response.status_code == 200
    assert detail_response.json()["followups"] == []


def test_admin_lead_detail_route_requires_admin_token(client: TestClient) -> None:
    response = client.get("/api/v1/admin/leads/not-found")

    assert response.status_code == 401


def test_admin_lead_detail_and_update_routes_return_404_for_unknown_lead(
    client: TestClient,
) -> None:
    detail_response = client.get(
        "/api/v1/admin/leads/not-found",
        headers=admin_auth_headers(),
    )
    update_response = client.patch(
        "/api/v1/admin/leads/not-found",
        headers=admin_auth_headers(),
        json={"status": "contacted"},
    )

    assert detail_response.status_code == 404
    assert update_response.status_code == 404


def test_create_lead_route_is_idempotent_for_same_user_and_job(
    client: TestClient,
) -> None:
    session = login(client)
    job = create_render_job(client, session)

    first_lead = submit_lead(client, session, job["id"])
    second_lead = submit_lead(client, session, job["id"])
    list_response = client.get("/api/v1/admin/leads", headers=admin_auth_headers())
    leads_for_job = [
        lead for lead in list_response.json() if lead["render_job_id"] == job["id"]
    ]

    assert first_lead["duplicated"] is False
    assert second_lead["duplicated"] is True
    assert second_lead["id"] == first_lead["id"]
    assert list_response.status_code == 200
    assert len(leads_for_job) == 1


def test_create_lead_route_requires_mock_user_header(client: TestClient) -> None:
    response = client.post(
        "/api/v1/render-jobs/not-found/leads",
        json={
            "phone": "13800000000",
            "contact_name": "王先生",
            "city": "深圳",
            "note": "希望周末联系",
        },
    )

    assert response.status_code == 401


def test_create_lead_route_rejects_forged_mock_user_header(client: TestClient) -> None:
    session = login(client)

    response = client.post(
        "/api/v1/render-jobs/not-found/leads",
        headers={"X-Mock-User-Id": session["user_id"]},
        json={
            "phone": "13800000000",
            "contact_name": "王先生",
            "city": "深圳",
            "note": "希望周末联系",
        },
    )

    assert response.status_code == 401


def test_admin_leads_route_requires_admin_token(client: TestClient) -> None:
    response = client.get("/api/v1/admin/leads")

    assert response.status_code == 401


def test_create_lead_route_returns_404_for_unknown_or_other_user_job(
    client: TestClient,
) -> None:
    session = login(client)
    other_session = login(client, openid="mock-openid-lead-route-002")
    job = create_render_job(client, session)

    unknown_response = client.post(
        "/api/v1/render-jobs/not-found/leads",
        headers=user_auth_headers(session),
        json={
            "phone": "13800000000",
            "contact_name": "王先生",
            "city": "深圳",
            "note": None,
        },
    )
    other_user_response = client.post(
        f"/api/v1/render-jobs/{job['id']}/leads",
        headers=user_auth_headers(other_session),
        json={
            "phone": "13800000000",
            "contact_name": "王先生",
            "city": "深圳",
            "note": None,
        },
    )

    assert unknown_response.status_code == 404
    assert other_user_response.status_code == 404
