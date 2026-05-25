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
from app.integrations.wechat.client import (
    WechatClientError,
    WechatLoginIdentity,
    WechatPhoneIdentity,
)
from app.main import app


class FakeWechatClient:
    def exchange_login_code(self, code: str) -> WechatLoginIdentity:
        if code == "login-code-fail":
            raise WechatClientError("login failed")
        return WechatLoginIdentity(openid="wechat-openid-001")

    def exchange_phone_code(self, code: str) -> WechatPhoneIdentity:
        if code == "phone-code-fail":
            raise WechatClientError("phone failed")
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

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_settings] = lambda: Settings()
    app.dependency_overrides[get_wechat_client] = lambda: FakeWechatClient()
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def wechat_login(client: TestClient, code: str = "login-code-001") -> dict:
    response = client.post("/api/v1/auth/wechat-login", json={"code": code})
    assert response.status_code == 200
    return response.json()


def user_auth_headers(session: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {session['session_token']}"}


def test_wechat_login_route_returns_user_id_session_token_and_phone_state(
    client: TestClient,
) -> None:
    payload = wechat_login(client)

    assert payload["user_id"]
    assert payload["session_token"] == f"wechat-session:{payload['user_id']}"
    assert payload["phone_bound"] is False


def test_wechat_login_route_reuses_user_for_same_openid(
    client: TestClient,
) -> None:
    first_session = wechat_login(client)
    second_session = wechat_login(client)

    assert second_session["user_id"] == first_session["user_id"]
    assert second_session["session_token"] == first_session["session_token"]


def test_wechat_login_route_returns_400_when_code_exchange_fails(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/v1/auth/wechat-login",
        json={"code": "login-code-fail"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "微信登录失败"


def test_bind_wechat_phone_route_uses_wechat_session(client: TestClient) -> None:
    session = wechat_login(client)

    response = client.post(
        "/api/v1/users/me/phone/wechat",
        headers=user_auth_headers(session),
        json={"code": "phone-code-001"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == session["user_id"]
    assert payload["openid"] == "wechat-openid-001"
    assert payload["phone"] == "138****0000"


def test_bind_wechat_phone_route_returns_400_when_code_exchange_fails(
    client: TestClient,
) -> None:
    session = wechat_login(client)

    response = client.post(
        "/api/v1/users/me/phone/wechat",
        headers=user_auth_headers(session),
        json={"code": "phone-code-fail"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "手机号授权失败"
