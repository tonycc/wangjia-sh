from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_session_token
from app.db.base import Base
from app.db.session import get_db_session
from app.domains.floorplans.router import (
    get_layout_service,
    get_structure_snapshot_service,
)
from app.domains.floorplans.wall_editing import WallEditConflictError
from app.domains.rendering.cp_sat_layout import LayoutSolverError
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


def test_wall_edit_capabilities_route_requires_auth(client: TestClient) -> None:
    response = client.get(
        "/api/v1/structure-snapshots/snapshot-001/wall-edit-capabilities"
    )

    assert response.status_code == 401


def test_wall_edit_capabilities_route_returns_service_contract(
    client: TestClient,
) -> None:
    class FakeService:
        def get_wall_edit_capabilities(self, snapshot_id: str, *, user_id: str):
            assert snapshot_id == "snapshot-001"
            assert user_id == "floorplan-route-user"
            return {
                "structure_snapshot_id": snapshot_id,
                "walls": [
                    {
                        "wall_id": "wall-shared",
                        "editable": True,
                        "allowed_operations": ["MOVE_WALL", "DELETE_WALL"],
                        "blocked_reason": None,
                        "adjacent_room_ids": ["room-left", "room-right"],
                    }
                ],
            }

    app.dependency_overrides[get_structure_snapshot_service] = FakeService
    try:
        response = client.get(
            "/api/v1/structure-snapshots/snapshot-001/wall-edit-capabilities",
            headers=consumer_auth_headers(),
        )
    finally:
        app.dependency_overrides.pop(get_structure_snapshot_service, None)

    assert response.status_code == 200
    assert response.json()["walls"][0]["wall_id"] == "wall-shared"


def test_apply_wall_edits_route_requires_idempotency_key(client: TestClient) -> None:
    response = client.post(
        "/api/v1/structure-snapshots/snapshot-001/wall-edits",
        headers=consumer_auth_headers(),
        json={
            "operations": [
                {
                    "operation_id": "move-001",
                    "type": "MOVE_WALL",
                    "wall_id": "wall-shared",
                    "delta_x_mm": 500,
                    "delta_y_mm": 0,
                }
            ]
        },
    )

    assert response.status_code == 422


def test_apply_wall_edits_route_maps_idempotency_conflict(client: TestClient) -> None:
    class FakeService:
        def apply_wall_edits(self, *args, **kwargs):
            raise WallEditConflictError("IDEMPOTENCY_PAYLOAD_CONFLICT")

    app.dependency_overrides[get_structure_snapshot_service] = FakeService
    try:
        response = client.post(
            "/api/v1/structure-snapshots/snapshot-001/wall-edits",
            headers={
                **consumer_auth_headers(),
                "Idempotency-Key": "edit-request-001",
            },
            json={
                "operations": [
                    {
                        "operation_id": "move-001",
                        "type": "MOVE_WALL",
                        "wall_id": "wall-shared",
                        "delta_x_mm": 500,
                        "delta_y_mm": 0,
                    }
                ]
            },
        )
    finally:
        app.dependency_overrides.pop(get_structure_snapshot_service, None)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "IDEMPOTENCY_PAYLOAD_CONFLICT"


def test_apply_wall_edits_route_returns_derived_snapshot(client: TestClient) -> None:
    captured: dict = {}

    class FakeService:
        def apply_wall_edits(self, snapshot_id: str, **kwargs):
            captured.update(snapshot_id=snapshot_id, **kwargs)
            return {
                "source_structure_snapshot_id": snapshot_id,
                "structure_snapshot": {
                    "id": "snapshot-derived",
                    "floor_plan_snapshot_id": "floorplan-001",
                    "rooms": [],
                    "walls": [],
                    "openings": [],
                    "element_mesh_summary": [],
                    "source_structure_snapshot_id": snapshot_id,
                    "created_by_user_id": kwargs["user_id"],
                    "edit_revision": 1,
                    "edit_request_id": kwargs["idempotency_key"],
                    "edit_operations": kwargs["operations"],
                },
                "edit_revision": 1,
                "changed_room_ids": ["room-left", "room-right"],
                "removed_room_ids": [],
                "removed_opening_ids": [],
                "warnings": [],
            }

    app.dependency_overrides[get_structure_snapshot_service] = FakeService
    try:
        response = client.post(
            "/api/v1/structure-snapshots/snapshot-001/wall-edits",
            headers={
                **consumer_auth_headers(),
                "Idempotency-Key": "edit-request-001",
            },
            json={
                "operations": [
                    {
                        "operation_id": "move-001",
                        "type": "MOVE_WALL",
                        "wall_id": "wall-shared",
                        "delta_x_mm": 500,
                        "delta_y_mm": 0,
                    }
                ]
            },
        )
    finally:
        app.dependency_overrides.pop(get_structure_snapshot_service, None)

    assert response.status_code == 200
    assert response.json()["structure_snapshot"]["id"] == "snapshot-derived"
    assert captured["user_id"] == "floorplan-route-user"
    assert captured["idempotency_key"] == "edit-request-001"
    assert captured["operations"][0]["type"] == "MOVE_WALL"


def test_list_floorplan_areas_route_returns_mock_catalog(client: TestClient) -> None:
    response = client.get("/api/v1/floorplans/areas")
    assert response.status_code == 200
    assert response.json()["provinces"]


def test_search_floorplan_communities_route_returns_results(client: TestClient) -> None:
    response = client.get(
        "/api/v1/floorplans/communities/search",
        params={"area_id": 440300, "keyword": "阳光"},
    )
    assert response.status_code == 200
    assert response.json()[0]["community_id"]


@pytest.mark.parametrize(
    ("retryable", "expected_status"),
    [(False, 422), (True, 503)],
)
def test_get_layout_route_exposes_solver_failure(
    client: TestClient,
    retryable: bool,
    expected_status: int,
) -> None:
    captured: dict[str, object] = {}

    class FakeService:
        def get_structure_layout(self, *_args, **kwargs):
            captured.update(kwargs)
            raise LayoutSolverError(
                "LAYOUT_SOLVER_TIMEOUT" if retryable else "LAYOUT_GEOMETRY_INVALID",
                "家具布局生成失败，请重试",
                room_id="room-1",
                retryable=retryable,
            )

    app.dependency_overrides[get_layout_service] = FakeService
    try:
        response = client.get(
            "/api/v1/structure-snapshots/snapshot-001/layout",
            headers=consumer_auth_headers(),
        )
    finally:
        app.dependency_overrides.pop(get_layout_service, None)

    assert response.status_code == expected_status
    assert captured["allow_partial"] is False
    assert response.json()["detail"] == {
        "code": "LAYOUT_SOLVER_TIMEOUT" if retryable else "LAYOUT_GEOMETRY_INVALID",
        "message": "家具布局生成失败，请重试",
        "room_id": "room-1",
        "retryable": retryable,
    }


def test_get_layout_route_forwards_partial_success_opt_in(client: TestClient) -> None:
    captured: dict[str, object] = {}

    class FakeService:
        def get_structure_layout(self, *_args, **kwargs):
            captured.update(kwargs)
            raise LayoutSolverError(
                "LAYOUT_SOLVER_INFEASIBLE",
                "当前空间无法生成布局",
                room_id="room-1",
            )

    app.dependency_overrides[get_layout_service] = FakeService
    try:
        response = client.get(
            "/api/v1/structure-snapshots/snapshot-001/layout",
            params={"allow_partial": "true"},
            headers=consumer_auth_headers(),
        )
    finally:
        app.dependency_overrides.pop(get_layout_service, None)

    assert response.status_code == 422
    assert captured["allow_partial"] is True
