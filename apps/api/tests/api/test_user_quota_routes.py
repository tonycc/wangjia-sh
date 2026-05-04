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


def login(client: TestClient) -> dict:
    response = client.post(
        "/api/v1/auth/mock-wechat-login",
        json={"openid": "mock-openid-001"},
    )
    assert response.status_code == 200
    return response.json()


def test_mock_wechat_login_route_returns_user_id_and_session_token(
    client: TestClient,
) -> None:
    payload = login(client)

    assert payload["user_id"]
    assert payload["session_token"] == f"mock-session:{payload['user_id']}"


def test_bind_phone_route_uses_mock_user_header(client: TestClient) -> None:
    session = login(client)

    response = client.post(
        "/api/v1/users/me/phone",
        headers={"X-Mock-User-Id": session["user_id"]},
        json={"phone": "13800000000"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == session["user_id"]
    assert payload["openid"] == "mock-openid-001"
    assert payload["phone"] == "13800000000"


def test_bind_phone_route_returns_401_without_mock_user_header(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/v1/users/me/phone",
        json={"phone": "13800000000"},
    )

    assert response.status_code == 401


def test_get_today_quota_route_returns_limit_usage_and_remaining(
    client: TestClient,
) -> None:
    session = login(client)

    response = client.get(
        "/api/v1/quotas/me/today",
        headers={"X-Mock-User-Id": session["user_id"]},
    )

    assert response.status_code == 200
    assert response.json() == {"daily_limit": 1, "used": 0, "remaining": 1}
