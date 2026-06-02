from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.users.router import get_wechat_client
from app.integrations.wechat.client import WechatLoginIdentity, WechatPhoneIdentity
from app.main import app
from app.workers import tasks as worker_tasks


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

    original_delay = worker_tasks.process_render_job.delay
    worker_tasks.process_render_job.delay = lambda job_id: None
    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_settings] = lambda: Settings(
        admin_local_username="local-admin",
        admin_local_password="local-admin-password"
    )
    app.dependency_overrides[get_wechat_client] = lambda: FakeWechatClient()
    try:
        yield TestClient(app)
    finally:
        worker_tasks.process_render_job.delay = original_delay
        app.dependency_overrides.clear()


def login(client: TestClient) -> dict:
    response = client.post(
        "/api/v1/auth/wechat-login",
        json={"code": "wechat-openid-001"},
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


def submit_lead(client: TestClient, session: dict, job_id: str, phone: str) -> dict:
    response = client.post(
        f"/api/v1/render-jobs/{job_id}/leads",
        headers=user_auth_headers(session),
        json={
            "phone": phone,
            "contact_name": "王先生",
            "city": "深圳",
            "note": "希望周末联系",
        },
    )
    assert response.status_code == 201
    return response.json()


def admin_auth_headers_for(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/v1/admin/auth/login",
        json={"username": "local-admin", "password": "local-admin-password"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['session_token']}"}


def test_wechat_login_route_returns_user_id_and_session_token(
    client: TestClient,
) -> None:
    payload = login(client)

    assert payload["user_id"]
    assert payload["session_token"] == f"wechat-session:{payload['user_id']}"


def test_bind_wechat_phone_route_uses_wechat_session(client: TestClient) -> None:
    session = login(client)

    response = client.post(
        "/api/v1/users/me/phone/wechat",
        headers=user_auth_headers(session),
        json={"code": "wechat-phone-code-001"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == session["user_id"]
    assert payload["openid"] == "wechat-openid-001"
    assert payload["phone"] == "138****0000"


def test_admin_users_route_returns_masked_phone(client: TestClient) -> None:
    session = login(client)
    bind_response = client.post(
        "/api/v1/users/me/phone/wechat",
        headers=user_auth_headers(session),
        json={"code": "wechat-phone-code-001"},
    )

    response = client.get(
        "/api/v1/admin/users",
        headers=admin_auth_headers_for(client),
    )

    assert bind_response.status_code == 200
    assert response.status_code == 200
    assert response.json()[0]["phone"] == "138****0000"


def test_admin_users_route_requires_admin_token(client: TestClient) -> None:
    response = client.get("/api/v1/admin/users")

    assert response.status_code == 401


def test_admin_user_detail_route_returns_quota_jobs_and_leads(
    client: TestClient,
) -> None:
    session = login_with_openid(client, "wechat-openid-user-detail-001")
    other_session = login_with_openid(client, "wechat-openid-user-detail-002")
    bind_response = client.post(
        "/api/v1/users/me/phone/wechat",
        headers=user_auth_headers(session),
        json={"code": "wechat-phone-code-001"},
    )
    job = create_render_job(client, session)
    other_job = create_render_job(client, other_session)
    lead = submit_lead(client, session, job["id"], phone="13900000000")
    other_lead = submit_lead(client, other_session, other_job["id"], phone="13700000000")

    response = client.get(
        f"/api/v1/admin/users/{session['user_id']}",
        headers=admin_auth_headers_for(client),
    )
    missing_token_response = client.get(f"/api/v1/admin/users/{session['user_id']}")
    not_found_response = client.get(
        "/api/v1/admin/users/not-found",
        headers=admin_auth_headers_for(client),
    )

    assert bind_response.status_code == 200
    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == session["user_id"]
    assert payload["openid"] == "wechat-openid-user-detail-001"
    assert payload["phone"] == "138****0000"
    assert payload["phone_bound"] is True
    assert payload["quota"] == {"daily_limit": 1, "used": 1, "remaining": 0}
    assert [item["id"] for item in payload["recent_render_jobs"]] == [job["id"]]
    assert other_job["id"] not in [item["id"] for item in payload["recent_render_jobs"]]
    assert payload["recent_render_jobs"][0]["floor_plan_snapshot"]["name"]
    assert [item["id"] for item in payload["recent_leads"]] == [lead["id"]]
    assert other_lead["id"] not in [item["id"] for item in payload["recent_leads"]]
    assert payload["recent_leads"][0]["phone"] == "139****0000"
    assert missing_token_response.status_code == 401
    assert not_found_response.status_code == 404


def test_admin_user_detail_uses_saved_quota_config(client: TestClient) -> None:
    headers = admin_auth_headers_for(client)
    session = login_with_openid(client, "wechat-openid-user-quota-config-001")

    config_response = client.patch(
        "/api/v1/admin/config/quota",
        headers=headers,
        json={"daily_free_quota": 4},
    )
    job = create_render_job(client, session)
    response = client.get(
        f"/api/v1/admin/users/{session['user_id']}",
        headers=headers,
    )

    assert config_response.status_code == 200
    assert job["id"]
    assert response.status_code == 200
    assert response.json()["quota"] == {"daily_limit": 4, "used": 1, "remaining": 3}


def test_bind_wechat_phone_route_returns_401_without_wechat_session(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/v1/users/me/phone/wechat",
        json={"code": "wechat-phone-code-001"},
    )

    assert response.status_code == 401


def test_bind_wechat_phone_route_rejects_forged_user_header(
    client: TestClient,
) -> None:
    session = login(client)

    response = client.post(
        "/api/v1/users/me/phone/wechat",
        headers={"X-Mock-User-Id": session["user_id"]},
        json={"code": "wechat-phone-code-001"},
    )

    assert response.status_code == 401


def test_get_today_quota_route_returns_limit_usage_and_remaining(
    client: TestClient,
) -> None:
    session = login(client)

    response = client.get(
        "/api/v1/quotas/me/today",
        headers=user_auth_headers(session),
    )

    assert response.status_code == 200
    assert response.json() == {"daily_limit": 1, "used": 0, "remaining": 1}


def test_get_today_quota_route_uses_saved_admin_quota_config(
    client: TestClient,
) -> None:
    headers = admin_auth_headers_for(client)
    session = login_with_openid(client, "wechat-openid-quota-config-001")

    config_response = client.patch(
        "/api/v1/admin/config/quota",
        headers=headers,
        json={"daily_free_quota": 6},
    )
    response = client.get(
        "/api/v1/quotas/me/today",
        headers=user_auth_headers(session),
    )

    assert config_response.status_code == 200
    assert response.status_code == 200
    assert response.json() == {"daily_limit": 6, "used": 0, "remaining": 6}
