from collections.abc import Callable, Generator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.tenancy import DEFAULT_TENANT_ID
from app.db import models as db_models
from app.db.base import Base
from app.db.session import get_db_session
from app.main import app


@pytest.fixture
def session_factory() -> Callable[[], Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


@pytest.fixture
def client(session_factory: Callable[[], Session]) -> Generator[TestClient, None, None]:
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


def seed_feature_flags(session_factory: Callable[[], Session], **flags: bool) -> None:
    with session_factory() as session:
        session.add(
            db_models.AdminConfig(
                id=str(uuid4()),
                tenant_id=DEFAULT_TENANT_ID,
                key="feature_flags",
                value_json=flags,
            )
        )
        session.commit()


def test_app_config_is_public_and_enables_consult_lead_by_default(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/app-config")

    assert response.status_code == 200
    assert response.json()["consult_lead_enabled"] is True


def test_app_config_reflects_disabled_consult_lead_override(
    client: TestClient,
    session_factory: Callable[[], Session],
) -> None:
    seed_feature_flags(session_factory, consult_lead_enabled=False)

    response = client.get("/api/v1/app-config")

    assert response.status_code == 200
    assert response.json()["consult_lead_enabled"] is False


def test_app_config_render_space_plan_disabled_by_default(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/app-config")

    assert response.status_code == 200
    assert response.json()["render_space_plan_enabled"] is False


def test_app_config_reflects_render_space_plan_override(
    client: TestClient,
    session_factory: Callable[[], Session],
) -> None:
    seed_feature_flags(session_factory, render_space_plan_enabled=True)

    response = client.get("/api/v1/app-config")

    assert response.status_code == 200
    assert response.json()["render_space_plan_enabled"] is True
