"""两个独立客户端模拟云端同步；不等同于真机双设备验收。"""

import os
from copy import deepcopy
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core.security import create_session_token
from app.db.base import Base
from app.db.models import FloorPlanSnapshot, PlanDocumentRecord, StructureSnapshot, User
from app.db.session import get_db_session
from app.main import app


@pytest.fixture
def setup(tmp_path):
    postgres_url = os.environ.get("TEST_PLAN_DOCUMENT_DATABASE_URL")
    admin = None
    schema = "plan_test_" + uuid4().hex
    if postgres_url:
        admin = create_engine(postgres_url)
        with admin.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        engine = create_engine(postgres_url, connect_args={"options": f"-csearch_path={schema}"})
    else:
        engine = create_engine(
            f"sqlite:///{tmp_path / 'plans.db'}", connect_args={"check_same_thread": False}
        )
    Base.metadata.create_all(engine)
    snapshot_id = str(uuid4())
    with Session(engine) as db:
        db.add_all([User(id="alice", openid="alice"), User(id="bob", openid="bob")])
        db.add(
            FloorPlanSnapshot(
                id="floor",
                source_plan_id="plan",
                city="测试",
                community_name="脱敏小区",
                name="户型",
                area_square_meters=90,
                room_summary="三室",
            )
        )
        db.flush()
        db.add(
            StructureSnapshot(
                id=snapshot_id,
                floor_plan_snapshot_id="floor",
                rooms=[],
                walls=[],
                openings=[],
                element_mesh_summary=[],
            )
        )
        db.commit()

    def session():
        with Session(engine, expire_on_commit=False) as db:
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise

    app.dependency_overrides[get_db_session] = session
    document = {
        "schemaVersion": 1,
        "catalogVersion": "1",
        "generatorVersion": "1",
        "name": "测试方案",
        "source": {"kujialePlanId": "plan", "structureSnapshotId": snapshot_id},
        "nodes": {},
        "walls": {},
        "openings": {},
        "structuralElements": {},
        "rooms": {},
        "furniture": {},
        "measurements": {},
    }
    body = {
        "plan_id": "plan",
        "document": document,
        "base_revision": 0,
        "upload_id": str(uuid4()),
        "structure_snapshot_id": snapshot_id,
    }
    try:
        yield TestClient(app), engine, body
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
        if admin:
            with admin.begin() as connection:
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            admin.dispose()


def headers(user="alice"):
    return {"Authorization": f"Bearer {create_session_token(user)}"}


def url(id):
    return f"/api/v1/plan-documents/{id}"


def test_create_edit_replay_and_conflict(setup):
    c, _, body = setup
    key = str(uuid4())
    assert c.put(url(key), json=body).status_code == 401
    first = c.put(url(key), json=body, headers=headers())
    assert first.status_code == 200
    assert first.json()["acknowledged_revision"] == 1
    change = {**deepcopy(body), "base_revision": 1, "upload_id": str(uuid4())}
    change["document"]["name"] = "设备二的方案"
    assert c.put(url(key), json=change, headers=headers()).json()["current_revision"] == 2
    replay = c.put(url(key), json=body, headers=headers()).json()
    assert (replay["acknowledged_revision"], replay["current_revision"]) == (1, 2)
    change["upload_id"] = str(uuid4())
    conflict = c.put(url(key), json=change, headers=headers())
    assert conflict.status_code == 409
    assert conflict.json()["detail"] == {"code": "revision_conflict", "current_revision": 2}
    loaded = c.get("/api/v1/floorplans/plan/plan-document", headers=headers()).json()
    assert loaded["document"]["name"] == "设备二的方案"
    assert len(c.get("/api/v1/users/me/plan-documents", headers=headers()).json()) == 1


@pytest.mark.parametrize("create_first", [False, True])
def test_tombstone_precedes_replay_and_source_checks(setup, create_first):
    c, engine, body = setup
    key = str(uuid4())
    if create_first:
        assert c.put(url(key), json=body, headers=headers()).status_code == 200
    assert c.delete(url(key), headers=headers()).status_code == 204
    assert c.delete(url(key), headers=headers()).status_code == 204
    # 未创建就删除的墓碑没有 source；合法的迟到请求仍须返回 410。
    assert c.put(url(key), json=body, headers=headers()).status_code == 410
    body["plan_id"] = body["document"]["source"]["kujialePlanId"] = "another"
    assert c.put(url(key), json=body, headers=headers()).status_code == 410
    with Session(engine) as db:
        row = db.get(PlanDocumentRecord, key)
        assert row.document is None and row.recent_uploads == [] and row.document_bytes == 0
        assert row.structure_snapshot_id is None
    assert c.get("/api/v1/floorplans/plan/plan-document", headers=headers()).status_code == 404


def test_new_instance_after_delete_does_not_accept_old_requests(setup):
    c, _, body = setup
    old, new = str(uuid4()), str(uuid4())
    assert c.put(url(old), json=body, headers=headers()).status_code == 200
    assert c.delete(url(old), headers=headers()).status_code == 204
    body["upload_id"] = str(uuid4())
    assert c.put(url(new), json=body, headers=headers()).status_code == 200
    assert c.put(url(old), json=body, headers=headers()).status_code == 410
    assert c.get("/api/v1/floorplans/plan/plan-document", headers=headers()).json()["id"] == new


def test_instance_competition_and_owner_isolation(setup):
    c, _, body = setup
    key = str(uuid4())
    assert c.put(url(key), json=body, headers=headers()).status_code == 200
    competing = c.put(url(str(uuid4())), json=body, headers=headers())
    assert competing.status_code == 409
    assert competing.json()["detail"]["code"] == "instance_conflict"
    assert competing.json()["detail"]["instance_id"] == key
    for verb in ("put", "delete"):
        kwargs = {"json": body} if verb == "put" else {}
        assert getattr(c, verb)(url(key), headers=headers("bob"), **kwargs).status_code == 404
    assert c.get("/api/v1/users/me/plan-documents", headers=headers("bob")).json() == []
    assert c.put(url(str(uuid4())), json=body, headers=headers("bob")).status_code == 200


def test_invalid_reference_source_and_manual_geometry(setup):
    c, _, body = setup
    key = str(uuid4())
    body["document"]["walls"] = {
        "w": {
            "a": "missing",
            "b": "missing",
            "thickness": 100,
            "bottom": 0,
            "top": 2800,
            "structure": "unknown",
        }
    }
    assert c.put(url(key), json=body, headers=headers()).status_code == 422
    body["document"]["walls"] = {}
    body["document"]["furniture"] = {
        "outside": {
            "categoryId": "bed",
            "presetId": "bed-1",
            "x": -10000,
            "y": -10000,
            "rotation": 15,
            "width": 1800,
            "depth": 2000,
            "height": 800,
            "locked": False,
            "origin": "user",
        }
    }
    # 几何错误只作客户端提示，服务端允许原样保存。
    assert c.put(url(key), json=body, headers=headers()).status_code == 200
    body["document"]["source"]["structureSnapshotId"] = str(uuid4())
    body["structure_snapshot_id"] = body["document"]["source"]["structureSnapshotId"]
    body["base_revision"] = 1
    assert c.put(url(key), json=body, headers=headers()).status_code == 422


def test_concurrent_creates_have_one_winner(setup):
    from concurrent.futures import ThreadPoolExecutor

    c, engine, body = setup

    def create(_):
        return c.put(
            url(str(uuid4())), json={**body, "upload_id": str(uuid4())}, headers=headers()
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(create, range(2))) == [200, 409]
    with Session(engine) as db:
        assert len(db.scalars(select(PlanDocumentRecord)).all()) == 1


def test_upload_window_is_bounded(setup):
    c, engine, body = setup
    key = str(uuid4())
    for revision in range(22):
        body.update(base_revision=revision, upload_id=str(uuid4()))
        assert c.put(url(key), json=body, headers=headers()).status_code == 200
    with Session(engine) as db:
        assert len(db.get(PlanDocumentRecord, key).recent_uploads) == 20


def test_concurrent_updates_have_one_winner(setup):
    from concurrent.futures import ThreadPoolExecutor

    c, _, body = setup
    key = str(uuid4())
    assert c.put(url(key), json=body, headers=headers()).status_code == 200

    def change(index):
        request = deepcopy(body)
        request.update(base_revision=1, upload_id=str(uuid4()))
        request["document"]["name"] = f"设备 {index}"
        return c.put(url(key), json=request, headers=headers()).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(change, range(2))) == [200, 409]
    assert c.get("/api/v1/floorplans/plan/plan-document", headers=headers()).json()["revision"] == 2


def test_delete_racing_create_always_leaves_tombstone(setup):
    from concurrent.futures import ThreadPoolExecutor

    c, engine, body = setup
    key = str(uuid4())
    with ThreadPoolExecutor(max_workers=2) as pool:
        create = pool.submit(c.put, url(key), json=body, headers=headers())
        delete = pool.submit(c.delete, url(key), headers=headers())
        assert create.result().status_code in (200, 410)
        assert delete.result().status_code == 204
    with Session(engine) as db:
        assert db.get(PlanDocumentRecord, key).deleted_at is not None
