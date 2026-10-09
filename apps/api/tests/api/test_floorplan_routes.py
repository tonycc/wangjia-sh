from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_session_token
from app.db.base import Base
from app.db.session import get_db_session
from app.main import app


def consumer_auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {create_session_token('floorplan-route-user')}"}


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


def test_search_floorplans_route_returns_stable_mock_results(client: TestClient) -> None:
    response = client.get(
        "/api/v1/floorplans/search",
        headers=consumer_auth_headers(),
        params={"city": "深圳", "community": "阳光花园"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 2
    assert [item["plan_id"] for item in payload["items"]] == [
        "kjl-sz-sunshine-a2",
        "kjl-sz-sunshine-b1",
    ]


def test_search_floorplans_route_supports_area_id_keyword(client: TestClient) -> None:
    response = client.get(
        "/api/v1/floorplans/search",
        headers=consumer_auth_headers(),
        params={"area_id": 440300, "keyword": "阳光"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 2
    assert len(payload["items"]) == 2


def test_create_floorplan_snapshot_route_requires_auth(client: TestClient) -> None:
    response = client.post("/api/v1/floorplans/kjl-sz-sunshine-a2/snapshots")

    assert response.status_code == 401


def test_create_floorplan_snapshot_route_returns_snapshots(client: TestClient) -> None:
    response = client.post(
        "/api/v1/floorplans/kjl-sz-sunshine-a2/snapshots",
        headers=consumer_auth_headers(),
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["floor_plan_snapshot"]["source_plan_id"] == "kjl-sz-sunshine-a2"
    assert (
        payload["structure_snapshot"]["floor_plan_snapshot_id"]
        == payload["floor_plan_snapshot"]["id"]
    )
    assert payload["structure_snapshot"]["rooms"]


def test_create_floorplan_snapshot_route_returns_404_for_unknown_plan(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/v1/floorplans/not-found/snapshots",
        headers=consumer_auth_headers(),
    )

    assert response.status_code == 404


def test_get_structure_snapshot_route_requires_auth(client: TestClient) -> None:
    response = client.get("/api/v1/structure-snapshots/snapshot-001")

    assert response.status_code == 401


def test_list_floorplan_areas_route_returns_mock_catalog(client: TestClient) -> None:
    response = client.get("/api/v1/floorplans/areas", headers=consumer_auth_headers())
    assert response.status_code == 200
    assert response.json()["provinces"]


def test_search_floorplan_communities_route_returns_results(client: TestClient) -> None:
    response = client.get(
        "/api/v1/floorplans/communities/search",
        headers=consumer_auth_headers(),
        params={"area_id": 440300, "keyword": "阳光"},
    )
    assert response.status_code == 200
    assert response.json()[0]["community_id"]


@pytest.mark.parametrize("path", [
    "search?area_id=440300&keyword=测试", "areas",
    "communities/search?area_id=440300&keyword=测试",
])
def test_supplier_routes_reject_anonymous_before_adapter(client, monkeypatch, path):
    def forbidden(*args, **kwargs):
        raise AssertionError("未鉴权请求不应构建供应商适配器")
    monkeypatch.setattr("app.domains.floorplans.router.build_kujiale_adapter", forbidden)
    assert client.get("/api/v1/floorplans/" + path).status_code == 401
