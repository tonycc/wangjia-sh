from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.identity.jwt_utils import decode_access_token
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
    claims = decode_access_token(payload["session_token"])
    assert claims["sub"] == payload["user_id"]
    assert claims["subject_scope"] == "consumer"
    assert payload["phone_bound"] is False


def test_wechat_login_route_reuses_user_for_same_openid(
    client: TestClient,
) -> None:
    first_session = wechat_login(client)
    second_session = wechat_login(client)

    assert second_session["user_id"] == first_session["user_id"]
    assert (
        decode_access_token(second_session["session_token"])["sub"]
        == decode_access_token(first_session["session_token"])["sub"]
    )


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


def test_get_wechat_client_resolves_credentials_from_db_admin_config() -> None:
    """回归: 单一来源配置重构后, 微信凭据由 admin UI 写入 DB(admin_configs),
    get_wechat_client 必须经 get_effective_config 解析 DB 配置, 而非读空的 env Settings,
    否则 wechat-login 因 '微信 AppID 或 AppSecret 未配置' 返回 400。"""
    import uuid

    from app.core import secret_crypto
    from app.core.tenancy import DEFAULT_TENANT_ID
    from app.db import models as db_models

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    try:
        session.add(
            db_models.AdminConfig(
                id=str(uuid.uuid4()),
                tenant_id=DEFAULT_TENANT_ID,
                key="wechat",
                value_json={
                    "wechat_app_id": "wx-db-appid",
                    "wechat_app_secret": secret_crypto.encrypt("wx-db-secret"),
                },
            )
        )
        session.commit()

        wechat_client = get_wechat_client(session)

        assert wechat_client.app_id == "wx-db-appid"
        assert wechat_client.app_secret == "wx-db-secret"
    finally:
        session.close()


def test_logout_revokes_session_token(client: TestClient, monkeypatch) -> None:
    from unittest.mock import MagicMock

    from app.core import token_blocklist

    mock_redis = MagicMock()
    revoked = set()
    mock_redis.setex = lambda k, t, v: revoked.add(k)
    mock_redis.exists = lambda k: 1 if k in revoked else 0
    monkeypatch.setattr(token_blocklist, "_redis_client", mock_redis)

    session = wechat_login(client)
    headers = user_auth_headers(session)

    response = client.post("/api/v1/auth/consumer-logout", headers=headers)
    assert response.status_code == 204

    quota_response = client.get("/api/v1/quotas/me/today", headers=headers)
    assert quota_response.status_code == 401


def test_logout_without_auth_returns_401(client: TestClient) -> None:
    response = client.post("/api/v1/auth/consumer-logout")
    assert response.status_code == 401


def test_wechat_login_failure_logs_underlying_reason(client: TestClient, caplog) -> None:
    """端点把 WechatClientError 吞成笼统 400, 但底层原因须记入结构化日志便于排查。"""
    import json

    caplog.set_level("INFO", logger="app.observability")

    response = client.post("/api/v1/auth/wechat-login", json={"code": "login-code-fail"})

    assert response.status_code == 400
    events = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == "app.observability"
    ]
    failed = [e for e in events if e["event"] == "auth.wechat_login.failed"]
    assert failed, "应记录 auth.wechat_login.failed 事件"
    assert failed[-1]["error_code"] == "WechatClientError"
    assert failed[-1]["reason"] == "login failed"
