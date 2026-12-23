import copy
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.db.models import FloorPlanSnapshot, StructureSnapshot, UserPlan
from app.domains.plan_web.service import PlanWebAccountService
from app.domains.users.service import UserService
from tests.helpers.plan_web import OTHER_PHONE, PHONE, add_user, login, send

SNAPSHOT = "11111111-1111-4111-8111-111111111111"
OTHER_SNAPSHOT = "22222222-2222-4222-8222-222222222222"


@pytest.fixture
def env(plan_web_env):
    with plan_web_env.db() as db:
        for index, snapshot_id in enumerate((SNAPSHOT, OTHER_SNAPSHOT)):
            db.add(
                FloorPlanSnapshot(
                    id=f"floor-{index}", source_plan_id=f"kjl-{index}", city="上海",
                    community_name="阳光花园", name=f"A{index} 户型", area_square_meters=89.5,
                    room_summary="2室1厅", raw_snapshot_url="https://storage/raw.json",
                )
            )
            db.add(
                StructureSnapshot(
                    id=snapshot_id, floor_plan_snapshot_id=f"floor-{index}", rooms=[], walls=[],
                    openings=[], element_mesh_summary=[],
                )
            )
        db.commit()
    return plan_web_env


def document(name: str = "我的家", **changes) -> dict:
    return {
        "schemaVersion": 1, "catalogVersion": "1", "generatorVersion": "1", "name": name,
        "source": {"kujialePlanId": "kjl-0", "structureSnapshotId": SNAPSHOT},
        "nodes": {"a": {"x": 0, "y": 0}, "b": {"x": 6000, "y": 0.5}},
        "walls": {
            "w": {
                "a": "a", "b": "b", "thickness": 200, "bottom": 0, "top": 2800,
                "structure": "load_bearing",
            }
        },
        "openings": {},
        "structuralElements": {},
        "rooms": {
            "r": {
                "type": "bedroom", "name": "主卧", "floorMaterialId": "wood", "floorElevation": 0,
                "ceilingHeight": 2800, "anchor": {"x": 1, "y": 1}, "wallMaterialId": None,
            }
        },
        # 房间外的家具也原样保存
        "furniture": {
            "outside": {
                "categoryId": "sofa", "presetId": "sofa-1", "x": -9000, "y": 10, "rotation": 0,
                "width": 2400, "depth": 950, "height": 800, "locked": False, "origin": "user",
            }
        },
        "measurements": {},
        **changes,
    }


def path(plan_id: str) -> str:
    return f"/api/v1/plan-web/plans/{plan_id}"


def save(client, plan_id: str, doc: dict | None = None, version: int | None = None):
    return client.put(
        path(plan_id), json={"expected_version": version, "document": doc or document()}
    )


def code(response) -> tuple[int, str]:
    return response.status_code, response.json()["detail"]["code"]


def test_save_and_open_returns_identical_document(env) -> None:
    client, plan_id = login(env), str(uuid4())
    saved = save(client, plan_id)
    assert saved.status_code == 200 and saved.json()["version"] == 1
    opened = client.get(path(plan_id)).json()
    assert opened["document"] == document()
    assert opened["floor_plan"] == {
        "source_plan_id": "kjl-0", "city": "上海", "community_name": "阳光花园", "name": "A0 户型",
        "area_square_meters": 89.5, "room_summary": "2室1厅",
    }
    # 再次保存打开的正文视为没有变化
    assert save(client, plan_id, opened["document"], 1).json()["version"] == 1
    assert "raw_snapshot_url" not in str(opened)


def test_versions_conflicts_and_retries(env) -> None:
    client, plan_id = login(env), str(uuid4())
    save(client, plan_id)
    assert save(client, plan_id, document("第二版"), 1).json()["version"] == 2
    # 相同内容的重试不报冲突，也不升版本
    assert save(client, plan_id, document("第二版"), 1).json()["version"] == 2
    assert code(save(client, plan_id, document("另一个页面"), 1)) == (409, "PLAN_VERSION_CONFLICT")
    assert code(save(client, plan_id, document("另一个页面"))) == (409, "PLAN_VERSION_CONFLICT")
    assert client.get(path(plan_id)).json()["document"]["name"] == "第二版"
    # 在别处删除后不会被旧页面悄悄恢复
    assert client.delete(path(plan_id)).status_code == 204
    assert code(save(client, plan_id, document("第三版"), 2)) == (404, "PLAN_NOT_FOUND")
    assert code(client.delete(path(plan_id))) == (404, "PLAN_NOT_FOUND")
    assert save(client, plan_id, document("第三版")).json()["version"] == 1


def test_other_users_plan_looks_missing(env) -> None:
    owner, stranger, plan_id = login(env), login(env, OTHER_PHONE), str(uuid4())
    save(owner, plan_id)
    missing = stranger.get(path(str(uuid4())))
    for response in (
        stranger.get(path(plan_id)),
        save(stranger, plan_id, document("改掉"), 1),
        save(stranger, plan_id),
        stranger.delete(path(plan_id)),
    ):
        assert (response.status_code, response.json()) == (404, missing.json())
    assert stranger.get("/api/v1/plan-web/plans").json()["total"] == 0
    assert owner.get(path(plan_id)).json()["document"] == document()
    assert env.client().get(path(plan_id)).status_code == 401


def test_source_must_match_snapshot(env) -> None:
    client, plan_id = login(env), str(uuid4())
    for source in (
        {"kujialePlanId": "kjl-1", "structureSnapshotId": SNAPSHOT},
        {"kujialePlanId": "kjl-0", "structureSnapshotId": str(uuid4())},
    ):
        response = save(client, plan_id, document(source=source))
        assert code(response) == (422, "PLAN_SOURCE_MISMATCH")
    save(client, plan_id)
    moved = document(source={"kujialePlanId": "kjl-1", "structureSnapshotId": OTHER_SNAPSHOT})
    assert code(save(client, plan_id, moved, 1)) == (422, "PLAN_SOURCE_MISMATCH")


def test_invalid_documents_are_rejected(env) -> None:
    client, plan_id = login(env), str(uuid4())
    broken_wall = copy.deepcopy(document())
    broken_wall["walls"]["w"]["a"] = "missing"
    huge = document(
        nodes={f"{index:0>120}": {"x": 0, "y": 0} for index in range(5000)}
        | document()["nodes"],
    )
    huge["measurements"] = {
        f"{index:0>120}": {"a": {"x": 0, "y": 0}, "b": {"x": 0, "y": 0}} for index in range(500)
    }
    huge["structuralElements"] = {
        str(index): {"kind": "pillar", "polygon": [{"x": 1, "y": 1}] * 500} for index in range(40)
    }
    invalid = (broken_wall, huge, document(extra=1), document(name=""), document(name="a\x00b"))
    for doc in invalid:
        response = save(client, plan_id, doc)
        assert code(response) == (422, "INVALID_REQUEST")
        # 不把提交的内容带回
        assert len(response.content) < 300
    assert client.put(path("not-a-uuid"), json={"document": document()}).status_code == 422
    assert client.get("/api/v1/plan-web/plans").json()["total"] == 0


def test_list_is_paged_by_latest_save_and_limited_to_50(env) -> None:
    client = login(env)
    ids = [str(uuid4()) for _ in range(50)]
    for index, plan_id in enumerate(ids):
        assert save(client, plan_id, document(f"方案 {index}")).status_code == 200
    assert code(save(client, str(uuid4()))) == (422, "PLAN_LIMIT_REACHED")
    # 已有方案仍能保存，并排到最前
    assert save(client, ids[0], document("最新"), 1).status_code == 200
    first = client.get("/api/v1/plan-web/plans").json()
    assert (first["total"], first["page_size"], len(first["items"])) == (50, 12, 12)
    names = [item["document"]["name"] for item in first["items"]]
    assert names[:3] == ["最新", "方案 49", "方案 48"]
    last = client.get("/api/v1/plan-web/plans", params={"page": 5}).json()
    assert [item["document"]["name"] for item in last["items"]] == ["方案 2", "方案 1"]
    client.delete(path(ids[5]))
    assert save(client, str(uuid4())).status_code == 200


def test_merge_moves_plans_even_beyond_the_limit(env) -> None:
    website, plan_id = login(env), str(uuid4())
    save(website, plan_id)
    add_user(env, "mini", openid="o1")
    with env.db() as db:
        for _ in range(50):
            db.add(
                UserPlan(
                    id=str(uuid4()), user_id="mini", structure_snapshot_id=SNAPSHOT, name="旧方案",
                    document=document(), version=1,
                )
            )
        db.commit()
        UserService(db).bind_wechat_phone("mini", PHONE)
    # 合并后旧会话保存得到 401；重新登录后用原 ID 继续保存
    assert code(save(website, plan_id, document("合并后"), 1)) == (401, "SESSION_EXPIRED")
    again = login(env)
    assert again.get("/api/v1/plan-web/plans").json()["total"] == 51
    assert save(again, plan_id, document("合并后"), 1).json()["version"] == 2


def test_save_racing_with_account_removal_returns_401(env, monkeypatch) -> None:
    from app.domains.plan_web import plans

    client, plan_id = login(env), str(uuid4())
    add_user(env, "mini", openid="o1")
    original = plans.UserPlanService._lock_account

    def merge_first(self) -> None:
        with env.db() as db:
            UserService(db).bind_wechat_phone("mini", PHONE)
        original(self)

    monkeypatch.setattr(plans.UserPlanService, "_lock_account", merge_first)
    assert code(save(client, plan_id)) == (401, "SESSION_EXPIRED")
    with env.db() as db:
        assert db.scalars(select(UserPlan)).all() == []


@pytest.mark.parametrize("openid", [None, "o1"])
def test_account_deletion_removes_all_plans(env, openid) -> None:
    if openid:
        add_user(env, "mini", openid=openid, phone=PHONE)
    client, stranger = login(env), login(env, OTHER_PHONE)
    save(client, str(uuid4()))
    kept = str(uuid4())
    save(stranger, kept)
    send(env, client, purpose="delete_account")
    response = client.request(
        "DELETE", "/api/v1/plan-web/me", json={"phone": PHONE, "code": env.sms.codes[PHONE]}
    )
    assert response.status_code == 204
    with env.db() as db:
        assert [plan.id for plan in db.scalars(select(UserPlan))] == [kept]
        assert PlanWebAccountService(db, env.settings).delete_account("missing") is False
