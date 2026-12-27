from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_session_token
from app.core.tenancy import DEFAULT_TENANT_ID
from app.db.base import Base
from app.db.models import FloorPlanSnapshot, StructureSnapshot
from app.db.session import get_db_session
from app.domains.identity.dependencies import CurrentSubject, require_subject
from app.domains.identity.models import TenantModuleAccess
from app.main import app

ROOMS = [{"id": "room-1", "name": "客厅"}]
OTHER_ROOMS = [{"id": "room-2", "name": "卧室"}]


def _furniture(item_id: str = "sofa-1", x: float = 1200) -> dict:
    return {
        item_id: {
            "categoryId": "sofa",
            "presetId": "preset-1",
            "x": x,
            "y": 800,
            "rotation": 0,
            "width": 2000,
            "depth": 900,
            "height": 800,
            "locked": False,
            "origin": "auto",
        }
    }


def _seed(item_id: str = "sofa-1", x: float = 1200) -> dict:
    return {
        "schemaVersion": 1,
        "catalogVersion": "catalog-1",
        "generatorVersion": "generator-1",
        "furniture": _furniture(item_id, x),
    }


def _subject(permissions: list[str]) -> CurrentSubject:
    return CurrentSubject(
        identity_user_id="operator-1",
        tenant_id=DEFAULT_TENANT_ID,
        membership_id="membership-1",
        session_id="session-1",
        client_id="supply-web",
        client_type="web",
        subject_scope="tenant",
        roles=["ops-admin"],
        permissions=permissions,
        permission_version=1,
        session_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


def _add_plan(
    session: Session,
    *,
    plan_id: str,
    snapshot_id: str,
    floor_id: str,
    rooms: list[dict],
) -> None:
    session.add(
        FloorPlanSnapshot(
            id=floor_id,
            source_plan_id=plan_id,
            city="深圳",
            community_name="阳光花园",
            name="A户型",
            area_square_meters=Decimal("88.00"),
            room_summary="2室",
        )
    )
    session.add(
        StructureSnapshot(
            id=snapshot_id,
            floor_plan_snapshot_id=floor_id,
            rooms=rooms,
            walls=[],
            openings=[],
            element_mesh_summary=[],
        )
    )


@pytest.fixture
def sessions() -> Generator[sessionmaker[Session], None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_db() -> Generator[Session, None, None]:
        session = factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    with factory() as session:
        session.add(
            TenantModuleAccess(
                id="module-render",
                tenant_id=DEFAULT_TENANT_ID,
                module_code="render",
                enabled=True,
            )
        )
        session.commit()

    app.dependency_overrides[get_db_session] = override_db
    try:
        yield factory
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _client() -> TestClient:
    return TestClient(app)


def _use_ops_writer() -> None:
    app.dependency_overrides[require_subject] = lambda: _subject(["ops:plan_layout:write"])


def _consumer_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {create_session_token('layout-reader')}"}


def test_same_geometry_different_snapshot_shares_one_seed(sessions: sessionmaker[Session]) -> None:
    with sessions() as session:
        _add_plan(
            session,
            plan_id="plan-a",
            snapshot_id="snap-a",
            floor_id="floor-a",
            rooms=ROOMS,
        )
        _add_plan(
            session,
            plan_id="plan-a",
            snapshot_id="snap-b",
            floor_id="floor-b",
            rooms=ROOMS,
        )
        _add_plan(
            session,
            plan_id="plan-b",
            snapshot_id="snap-other-plan",
            floor_id="floor-c",
            rooms=ROOMS,
        )
        _add_plan(
            session,
            plan_id="plan-a",
            snapshot_id="snap-other-geometry",
            floor_id="floor-d",
            rooms=OTHER_ROOMS,
        )
        session.commit()

    _use_ops_writer()
    client = _client()
    created = client.put(
        "/api/v1/ops/plan-layouts/snap-a",
        json={"seed": _seed(x=1200)},
    )
    assert created.status_code == 200
    assert created.json() == {"version": 1}

    shared = client.get("/api/v1/ops/plan-layouts/snap-b")
    assert shared.status_code == 200
    assert shared.json()["version"] == 1
    assert shared.json()["seed"]["furniture"]["sofa-1"]["x"] == 1200

    consumer = client.get(
        "/api/v1/plan-layout-seeds/snap-b",
        headers=_consumer_headers(),
    )
    assert consumer.status_code == 200
    assert set(consumer.json()) == {
        "schemaVersion",
        "catalogVersion",
        "generatorVersion",
        "furniture",
    }

    assert client.get("/api/v1/ops/plan-layouts/snap-other-plan").json() == {
        "seed": None,
        "version": None,
    }
    assert client.get("/api/v1/ops/plan-layouts/snap-other-geometry").json() == {
        "seed": None,
        "version": None,
    }

    updated = client.put(
        "/api/v1/ops/plan-layouts/snap-b",
        json={"expected_version": 1, "seed": _seed(x=1400)},
    )
    assert updated.status_code == 200
    assert updated.json()["version"] == 2
    reread = client.get(
        "/api/v1/plan-layout-seeds/snap-a",
        headers=_consumer_headers(),
    )
    assert reread.json()["furniture"]["sofa-1"]["x"] == 1400


def test_stale_version_returns_409_and_keeps_the_saved_seed(
    sessions: sessionmaker[Session],
) -> None:
    with sessions() as session:
        _add_plan(
            session,
            plan_id="plan-a",
            snapshot_id="snap-a",
            floor_id="floor-a",
            rooms=ROOMS,
        )
        session.commit()

    _use_ops_writer()
    client = _client()
    assert client.put(
        "/api/v1/ops/plan-layouts/snap-a",
        json={"seed": _seed(x=1200)},
    ).status_code == 200
    assert client.put(
        "/api/v1/ops/plan-layouts/snap-a",
        json={"expected_version": 1, "seed": _seed(x=1500)},
    ).json()["version"] == 2

    conflict = client.put(
        "/api/v1/ops/plan-layouts/snap-a",
        json={"expected_version": 1, "seed": _seed(x=1800)},
    )
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "PLAN_LAYOUT_VERSION_CONFLICT"

    missing_version = client.put(
        "/api/v1/ops/plan-layouts/snap-a",
        json={"seed": _seed(x=1800)},
    )
    assert missing_version.status_code == 409

    current = client.get("/api/v1/ops/plan-layouts/snap-a").json()
    assert current["version"] == 2
    assert current["seed"]["furniture"]["sofa-1"]["x"] == 1500


def test_identical_write_keeps_the_same_version(sessions: sessionmaker[Session]) -> None:
    with sessions() as session:
        _add_plan(
            session,
            plan_id="plan-a",
            snapshot_id="snap-a",
            floor_id="floor-a",
            rooms=ROOMS,
        )
        session.commit()

    _use_ops_writer()
    client = _client()
    body = {"expected_version": 1, "seed": _seed()}
    assert client.put("/api/v1/ops/plan-layouts/snap-a", json={"seed": _seed()}).json() == {
        "version": 1
    }
    assert client.put("/api/v1/ops/plan-layouts/snap-a", json=body).json() == {"version": 1}
    assert client.get("/api/v1/ops/plan-layouts/snap-a").json()["version"] == 1


def test_catalog_styles_and_new_categories_round_trip(sessions: sessionmaker[Session]) -> None:
    with sessions() as session:
        _add_plan(
            session, plan_id="plan-a", snapshot_id="snap-a", floor_id="floor-a", rooms=ROOMS
        )
        session.commit()

    _use_ops_writer()
    client = _client()
    seed = _seed()
    sofa = seed["furniture"]["sofa-1"]
    seed["furniture"] = {
        "sofa-1": {**sofa, "presetId": "style:sofa-corner", "width": 2800, "depth": 1700},
        "heater-1": {
            **sofa, "categoryId": "water-heater", "presetId": "water-heater-1",
            "width": 800, "depth": 450, "height": 880, "elevation": 1300,
        },
    }

    assert client.put("/api/v1/ops/plan-layouts/snap-a", json={"seed": seed}).status_code == 200
    saved = client.get("/api/v1/ops/plan-layouts/snap-a").json()["seed"]["furniture"]
    assert saved["sofa-1"]["presetId"] == "style:sofa-corner"
    assert saved["sofa-1"]["width"] == 2800
    assert saved["heater-1"]["categoryId"] == "water-heater"
    assert saved["heater-1"]["elevation"] == 1300


def test_empty_furniture_deletes_the_seed(sessions: sessionmaker[Session]) -> None:
    with sessions() as session:
        _add_plan(
            session,
            plan_id="plan-a",
            snapshot_id="snap-a",
            floor_id="floor-a",
            rooms=ROOMS,
        )
        session.commit()

    _use_ops_writer()
    client = _client()
    client.put("/api/v1/ops/plan-layouts/snap-a", json={"seed": _seed()})
    deleted = client.put(
        "/api/v1/ops/plan-layouts/snap-a",
        json={"expected_version": 1, "seed": {**_seed(), "furniture": {}}},
    )
    assert deleted.status_code == 200
    assert deleted.json() == {"version": None}
    assert client.get(
        "/api/v1/plan-layout-seeds/snap-a",
        headers=_consumer_headers(),
    ).status_code == 404
    assert client.get("/api/v1/ops/plan-layouts/snap-a").json() == {
        "seed": None,
        "version": None,
    }
    assert client.put(
        "/api/v1/ops/plan-layouts/snap-a",
        json={"seed": {**_seed(), "furniture": {}}},
    ).json() == {"version": None}
    stale_delete = client.put(
        "/api/v1/ops/plan-layouts/snap-a",
        json={"expected_version": 1, "seed": {**_seed(), "furniture": {}}},
    )
    assert stale_delete.status_code == 409


def test_consumer_gets_404_when_seed_or_snapshot_is_absent(
    sessions: sessionmaker[Session],
) -> None:
    with sessions() as session:
        _add_plan(
            session,
            plan_id="plan-a",
            snapshot_id="snap-a",
            floor_id="floor-a",
            rooms=ROOMS,
        )
        session.commit()

    client = _client()
    headers = _consumer_headers()
    assert client.get("/api/v1/plan-layout-seeds/snap-a", headers=headers).status_code == 404
    assert client.get("/api/v1/plan-layout-seeds/missing", headers=headers).status_code == 404
    assert client.get("/api/v1/plan-layout-seeds/snap-a").status_code == 401


def test_ops_get_returns_null_seed_when_snapshot_has_no_layout(
    sessions: sessionmaker[Session],
) -> None:
    with sessions() as session:
        _add_plan(
            session,
            plan_id="plan-a",
            snapshot_id="snap-a",
            floor_id="floor-a",
            rooms=ROOMS,
        )
        session.commit()

    _use_ops_writer()
    client = _client()
    assert client.get("/api/v1/ops/plan-layouts/snap-a").json() == {
        "seed": None,
        "version": None,
    }
    assert client.get("/api/v1/ops/plan-layouts/missing").status_code == 404
    assert client.put(
        "/api/v1/ops/plan-layouts/missing",
        json={"seed": _seed()},
    ).status_code == 404


def test_ops_layout_write_denies_missing_permission(sessions: sessionmaker[Session]) -> None:
    with sessions() as session:
        _add_plan(
            session,
            plan_id="plan-a",
            snapshot_id="snap-a",
            floor_id="floor-a",
            rooms=ROOMS,
        )
        session.commit()

    app.dependency_overrides[require_subject] = lambda: _subject(["design_asset:write"])
    client = _client()
    denied = client.put("/api/v1/ops/plan-layouts/snap-a", json={"seed": _seed()})
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "PERMISSION_DENIED"


def test_ops_layout_requires_render_module(sessions: sessionmaker[Session]) -> None:
    with sessions() as session:
        session.execute(delete(TenantModuleAccess))
        _add_plan(
            session,
            plan_id="plan-a",
            snapshot_id="snap-a",
            floor_id="floor-a",
            rooms=ROOMS,
        )
        session.commit()

    _use_ops_writer()
    client = _client()
    denied = client.get("/api/v1/ops/plan-layouts/snap-a")
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "MODULE_DISABLED"


def test_list_saved_ops_plan_layouts_filters_by_keyword(
    sessions: sessionmaker[Session],
) -> None:
    with sessions() as session:
        _add_plan(
            session,
            plan_id="plan-a",
            snapshot_id="snap-a",
            floor_id="floor-a",
            rooms=ROOMS,
        )
        _add_plan(
            session,
            plan_id="plan-b",
            snapshot_id="snap-b",
            floor_id="floor-b",
            rooms=ROOMS,
        )
        session.commit()

    _use_ops_writer()
    client = _client()
    assert client.put("/api/v1/ops/plan-layouts/snap-a", json={"seed": _seed()}).status_code == 200
    assert client.put(
        "/api/v1/ops/plan-layouts/snap-b",
        json={"seed": _seed(item_id="sofa-2")},
    ).status_code == 200

    empty_keyword = client.get("/api/v1/ops/plan-layouts")
    assert empty_keyword.status_code == 200
    assert empty_keyword.json()["total"] == 2
    assert {item["plan_id"] for item in empty_keyword.json()["items"]} == {"plan-a", "plan-b"}
    assert empty_keyword.json()["items"][0]["furniture_count"] == 1
    assert empty_keyword.json()["items"][0]["community_name"] == "阳光花园"
    assert empty_keyword.json()["items"][0]["layout_id"]

    filtered = client.get("/api/v1/ops/plan-layouts", params={"keyword": "plan-a"})
    assert filtered.status_code == 200
    assert [item["plan_id"] for item in filtered.json()["items"]] == ["plan-a"]

    layout_id = empty_keyword.json()["items"][0]["layout_id"]
    version = empty_keyword.json()["items"][0]["version"]
    deleted = client.delete(
        f"/api/v1/ops/plan-layouts/layouts/{layout_id}",
        params={"expected_version": version},
    )
    assert deleted.status_code == 204
    assert client.get("/api/v1/ops/plan-layouts").json()["total"] == 1


def test_ops_floorplan_facade_reuses_search_and_rejects_consumer_token(
    sessions: sessionmaker[Session],
) -> None:
    client = _client()
    params = {"area_id": 440300, "keyword": "阳光"}
    anonymous = client.get("/api/v1/ops/floorplans/search", params=params)
    assert anonymous.status_code == 401

    consumer = client.get(
        "/api/v1/ops/floorplans/search",
        params=params,
        headers=_consumer_headers(),
    )
    assert consumer.status_code == 401

    _use_ops_writer()
    found = client.get("/api/v1/ops/floorplans/search", params=params)
    assert found.status_code == 200
    assert [item["plan_id"] for item in found.json()["items"]] == [
        "kjl-sz-sunshine-a2",
        "kjl-sz-sunshine-b1",
    ]
    assert client.get("/api/v1/ops/floorplans/areas").status_code == 200
    communities = client.get(
        "/api/v1/ops/floorplans/communities/search",
        params={"area_id": 440300, "keyword": "阳光"},
    )
    assert communities.status_code == 200
    assert communities.json()[0]["community_id"]
    created = client.post("/api/v1/ops/floorplans/kjl-sz-sunshine-a2/snapshots")
    assert created.status_code == 200
    assert created.json()["floor_plan_snapshot"]["source_plan_id"] == "kjl-sz-sunshine-a2"
    assert created.json()["structure_snapshot"]["id"]


def test_room_wall_material_round_trips_in_rooms_and_structure(
    sessions: sessionmaker[Session],
) -> None:
    with sessions() as session:
        _add_plan(
            session,
            plan_id="plan-wall-material",
            snapshot_id="snap-wall-material",
            floor_id="floor-wall-material",
            rooms=ROOMS,
        )
        session.commit()

    _use_ops_writer()
    client = _client()
    url = "/api/v1/ops/plan-layouts/snap-wall-material"
    consumer_url = "/api/v1/plan-layout-seeds/snap-wall-material"
    override = {"name": "客厅", "type": "living"}
    room = {
        **override,
        "floorMaterialId": "floor-wood-1",
        "floorElevation": 0,
        "ceilingHeight": 2800,
        "anchor": {"x": 2000, "y": 1500},
    }

    def seed(**wall: str | None) -> dict:
        return {
            **_seed(),
            "rooms": {"r1": {**override, **wall}},
            "structure": {
                "nodes": {}, "walls": {}, "openings": {}, "rooms": {"r1": {**room, **wall}},
            },
        }

    def stored() -> list[dict]:
        ops = client.get(url).json()["seed"]
        consumer = client.get(consumer_url, headers=_consumer_headers()).json()
        return [
            owner["rooms"]["r1"]
            for owner in (ops, ops["structure"], consumer, consumer["structure"])
        ]

    # 不认识的材质也能保存，目录由两端共享包维护
    for version, material in enumerate(("wall-tile-1", "wall-future"), start=1):
        body = {"seed": seed(wallMaterialId=material)}
        if version > 1:
            body["expected_version"] = version - 1
        assert client.put(url, json=body).json() == {"version": version}
        assert [item["wallMaterialId"] for item in stored()] == [material] * 4

    # null 与缺省含义相同，重复保存不推进版本
    cleared = client.put(url, json={"expected_version": 2, "seed": seed(wallMaterialId=None)})
    assert cleared.json() == {"version": 3}
    assert all(item.get("wallMaterialId") is None for item in stored())
    omitted = client.put(url, json={"expected_version": 3, "seed": seed()})
    assert omitted.json() == {"version": 3}

    for invalid in ("", "x" * 129):
        for part in ("rooms", "structure"):
            payload = {**seed(), part: seed(wallMaterialId=invalid)[part]}
            response = client.put(url, json={"expected_version": 3, "seed": payload})
            assert response.status_code == 422

    # 单面墙材质（含护墙格栅）在 rooms 与 structure.rooms 两端均可保存并读回
    face_map = {"w1:left": "wall-grille-1", "w2:right": None}
    saved_face = client.put(
        url,
        json={
            "expected_version": 3,
            "seed": seed(wallMaterialId="wall-paint-beige", wallFaceMaterials=face_map),
        },
    )
    assert saved_face.json() == {"version": 4}
    assert [item["wallFaceMaterials"] for item in stored()] == [face_map] * 4

    # 拒绝保留键
    for part in ("rooms", "structure"):
        payload = {**seed(), part: seed(wallFaceMaterials={"__proto__": "wall-grille-1"})[part]}
        bad = client.put(url, json={"expected_version": 4, "seed": payload})
        assert bad.status_code == 422


def test_room_overrides_persist_in_seed_and_reject_reserved_keys(
    sessions: sessionmaker[Session],
) -> None:
    with sessions() as session:
        _add_plan(
            session,
            plan_id="plan-room-rename",
            snapshot_id="snap-room-rename",
            floor_id="floor-room-rename",
            rooms=ROOMS,
        )
        session.commit()

    _use_ops_writer()
    client = _client()
    seed_with_rooms = {
        **_seed(),
        "rooms": {"r1": {"name": "书房", "type": "study"}},
    }
    first = client.put(
        "/api/v1/ops/plan-layouts/snap-room-rename",
        json={"seed": seed_with_rooms},
    )
    assert first.status_code == 200
    assert first.json() == {"version": 1}

    # 幂等写入相同 rooms 内容不推进版本
    same = client.put(
        "/api/v1/ops/plan-layouts/snap-room-rename",
        json={"expected_version": 1, "seed": seed_with_rooms},
    )
    assert same.status_code == 200
    assert same.json() == {"version": 1}

    # 运营端与 C 端均能读回已保存的空间改名
    ops_read = client.get("/api/v1/ops/plan-layouts/snap-room-rename").json()
    assert ops_read["seed"]["rooms"] == {
        "r1": {"name": "书房", "type": "study", "wallMaterialId": None, "wallFaceMaterials": None}
    }
    consumer_read = client.get(
        "/api/v1/plan-layout-seeds/snap-room-rename",
        headers=_consumer_headers(),
    ).json()
    assert consumer_read["rooms"] == {"r1": {"name": "书房", "type": "study"}}

    # 拒绝保留键名
    bad = client.put(
        "/api/v1/ops/plan-layouts/snap-room-rename",
        json={
            "expected_version": 1,
            "seed": {**_seed(), "rooms": {"__proto__": {"name": "书房", "type": "study"}}},
        },
    )
    assert bad.status_code == 422


def test_structure_override_persists_even_without_furniture_and_validates_refs(
    sessions: sessionmaker[Session],
) -> None:
    with sessions() as session:
        _add_plan(
            session,
            plan_id="plan-wall-seed",
            snapshot_id="snap-wall-seed",
            floor_id="floor-wall-seed",
            rooms=ROOMS,
        )
        session.commit()

    _use_ops_writer()
    client = _client()
    structure_payload = {
        "nodes": {
            "n0": {"x": 0, "y": 0},
            "n1": {"x": 4000, "y": 0},
        },
        "walls": {
            "w1": {
                "a": "n0",
                "b": "n1",
                "thickness": 120,
                "bottom": 0,
                "top": 2800,
                "structure": "partition",
            }
        },
        "openings": {},
        "rooms": {
            "r1": {
                "type": "living",
                "name": "客厅",
                "floorMaterialId": "floor-wood-1",
                "anchor": {"x": 2000, "y": 1500},
            }
        },
    }
    seed_only_structure = {
        "schemaVersion": 1,
        "catalogVersion": "catalog-1",
        "generatorVersion": "generator-1",
        "furniture": {},
        "structure": structure_payload,
    }
    saved = client.put(
        "/api/v1/ops/plan-layouts/snap-wall-seed",
        json={"seed": seed_only_structure},
    )
    assert saved.status_code == 200
    assert saved.json() == {"version": 1}

    ops_read = client.get("/api/v1/ops/plan-layouts/snap-wall-seed").json()
    assert ops_read["seed"]["structure"]["walls"]["w1"]["thickness"] == 120

    # 墙引用不存在的节点 -> 422
    bad_wall = client.put(
        "/api/v1/ops/plan-layouts/snap-wall-seed",
        json={
            "expected_version": 1,
            "seed": {
                **seed_only_structure,
                "structure": {
                    **structure_payload,
                    "walls": {
                        "w-bad": {
                            "a": "missing-node",
                            "b": "n1",
                            "thickness": 120,
                            "bottom": 0,
                            "top": 2800,
                            "structure": "partition",
                        }
                    },
                },
            },
        },
    )
    assert bad_wall.status_code == 422

    # 洞口引用不存在的墙 -> 422
    bad_opening = client.put(
        "/api/v1/ops/plan-layouts/snap-wall-seed",
        json={
            "expected_version": 1,
            "seed": {
                **seed_only_structure,
                "structure": {
                    **structure_payload,
                    "openings": {
                        "o-bad": {
                            "wallId": "missing-wall",
                            "offset": 1000,
                            "width": 900,
                            "sill": 0,
                            "head": 2100,
                            "kind": "swing_door",
                        }
                    },
                },
            },
        },
    )
    assert bad_opening.status_code == 422
