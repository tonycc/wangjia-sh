from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.identity.jwt_utils import decode_access_token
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


def test_wechat_login_route_returns_user_id_and_session_token(
    client: TestClient,
) -> None:
    payload = login(client)

    assert payload["user_id"]
    assert decode_access_token(payload["session_token"])["sub"] == payload["user_id"]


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


def test_get_today_quota_route_respects_admin_override() -> None:
    """Quota endpoint reflects the admin daily_free_quota override via effective config."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    seed = session_factory()
    seed.add(
        db_models.AdminConfig(
            id="cfg-quota",
            tenant_id=DEFAULT_TENANT_ID,
            key="quota",
            value_json={"daily_free_quota": 6},
        )
    )
    seed.commit()
    seed.close()

    def override_db_session() -> Generator[Session, None, None]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_wechat_client] = lambda: FakeWechatClient()
    try:
        client = TestClient(app)
        session = login(client)
        response = client.get(
            "/api/v1/quotas/me/today",
            headers=user_auth_headers(session),
        )
        assert response.status_code == 200
        assert response.json() == {"daily_limit": 6, "used": 0, "remaining": 6}
    finally:
        app.dependency_overrides.clear()
