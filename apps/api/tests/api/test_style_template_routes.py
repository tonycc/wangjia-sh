from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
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
    app.dependency_overrides[get_settings] = lambda: Settings(
        admin_local_username="local-admin",
        admin_local_password="local-admin-password"
    )
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_list_style_templates_seeds_and_returns_enabled_templates(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/style-templates")

    assert response.status_code == 200
    payload = response.json()
    assert [template["code"] for template in payload] == [
        "modern_minimal",
        "warm_wood",
        "light_luxury",
    ]
    assert payload[0]["id"] == "style-modern-minimal"
    assert payload[0]["name"] == "现代简约"
    assert payload[0]["enabled"] is True


def admin_auth_headers(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/v1/admin/auth/login",
        json={"username": "local-admin", "password": "local-admin-password"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['session_token']}"}


def test_admin_can_disable_template_and_public_list_filters_it(
    client: TestClient,
) -> None:
    patch_response = client.patch(
        "/api/v1/admin/style-templates/style-warm-wood",
        headers=admin_auth_headers(client),
        json={"enabled": False},
    )
    list_response = client.get("/api/v1/style-templates")

    assert patch_response.status_code == 200
    assert patch_response.json()["enabled"] is False
    assert list_response.status_code == 200
    assert [template["code"] for template in list_response.json()] == [
        "modern_minimal",
        "light_luxury",
    ]


def test_admin_update_style_template_returns_updated_template(
    client: TestClient,
) -> None:
    response = client.patch(
        "/api/v1/admin/style-templates/style-light-luxury",
        headers=admin_auth_headers(client),
        json={
            "name": "柔光轻奢",
            "description": "更克制的轻奢表达。",
            "enabled": True,
            "prompt_config": {
                "style_keywords": ["轻奢", "柔光"],
                "material_keywords": ["石材", "金属"],
                "lighting": "柔和层次光",
                "negative_prompt": "过度装饰",
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == "style-light-luxury"
    assert payload["code"] == "light_luxury"
    assert payload["name"] == "柔光轻奢"
    assert payload["description"] == "更克制的轻奢表达。"
    assert payload["prompt_config"]["lighting"] == "柔和层次光"


def test_admin_update_style_template_requires_admin_token(
    client: TestClient,
) -> None:
    response = client.patch(
        "/api/v1/admin/style-templates/style-light-luxury",
        json={"name": "柔光轻奢"},
    )

    assert response.status_code == 401


def test_admin_update_style_template_returns_404_for_unknown_template(
    client: TestClient,
) -> None:
    response = client.patch(
        "/api/v1/admin/style-templates/not-found",
        headers=admin_auth_headers(client),
        json={"name": "不存在"},
    )

    assert response.status_code == 404
