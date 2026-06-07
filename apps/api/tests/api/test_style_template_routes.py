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


