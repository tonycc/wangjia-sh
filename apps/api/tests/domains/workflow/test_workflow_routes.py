"""工作流路由：权限依赖、错误码映射与审批动作响应。"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db.session import get_db_session
from app.domains.identity.dependencies import require_subject
from app.domains.workflow.handlers import MATERIAL_PRODUCT_LISTING
from app.domains.workflow.models import WorkflowTask
from app.main import app
from tests.domains.workflow.conftest import Env

BIZ = MATERIAL_PRODUCT_LISTING


@pytest.fixture
def api(session_factory, handler):
    db = session_factory()
    env = Env(db, handler)
    ops_role = env.role("project-ops")
    actors = {
        "admin": env.user("企业管理员", env.role("tenant-admin")),
        "applicant": env.user("运营甲", ops_role),
        "ops": env.user("运营乙", ops_role),
    }
    db.commit()
    state = {"subject": actors["admin"]}

    def override_db():
        session = session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_subject] = lambda: state["subject"]
    client = TestClient(app)

    def act_as(name: str) -> None:
        state["subject"] = actors[name]

    client.act_as = act_as
    client.env = env
    client.actors = actors
    yield client
    app.dependency_overrides.clear()
    db.close()


def _submit(api, targets):
    instance = api.env.submit(api.actors["applicant"], targets)
    api.env.db.commit()
    task = api.env.db.scalar(select(WorkflowTask).where(WorkflowTask.instance_id == instance.id))
    return instance.id, task.id


def test_definition_routes_require_config_permission(api):
    api.act_as("admin")
    listing = api.get("/api/v1/workflows/definitions", params={"biz_type": BIZ})
    assert listing.status_code == 200, listing.text
    assert listing.json()["master_enabled"] is True
    default_id = listing.json()["items"][0]["id"]
    assert listing.json()["items"][0]["scope"] is None

    response = api.get(f"/api/v1/workflows/definitions/{default_id}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["version"] == 1 and body["enabled"] is True and body["master_enabled"] is True

    response = api.put(
        f"/api/v1/workflows/definitions/{default_id}", json={"enabled": True, "nodes": []}
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "WORKFLOW_NODES_REQUIRED"

    response = api.get("/api/v1/workflows/definitions", params={"biz_type": "unknown_type"})
    assert response.json()["detail"]["code"] == "WORKFLOW_BIZ_TYPE_UNKNOWN"
    response = api.get("/api/v1/workflows/definitions/not-exists")
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "WORKFLOW_DEFINITION_NOT_FOUND"

    api.act_as("ops")
    assert api.get("/api/v1/workflows/definitions").status_code == 403
    assert api.get(f"/api/v1/workflows/definitions/{default_id}").status_code == 403
    assert api.get("/api/v1/workflows/instances/in-flight").status_code == 403


def test_approve_route_partial_and_conflict(api):
    instance_id, task_id = _submit(api, ["P1", "P2"])
    api.act_as("ops")
    listing = api.get("/api/v1/workflows/tasks", params={"tab": "pending"}).json()
    assert listing["tab_counts"]["pending"] == 1
    assert listing["items"][0]["current_task_id"] == task_id

    response = api.post(
        f"/api/v1/workflows/tasks/{task_id}/approve",
        json={"rejected_items": [{"target_id": "P2", "reason": "缺图"}]},
    )
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["status"] == "partially_approved"
    assert detail["counts"] == {
        "total": 2,
        "pending": 0,
        "approved": 1,
        "rejected": 1,
        "withdrawn": 0,
    }

    response = api.post(f"/api/v1/workflows/tasks/{task_id}/approve", json={})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "TASK_ALREADY_HANDLED"

    response = api.post(f"/api/v1/workflows/instances/{instance_id}/withdraw", json={})
    assert response.status_code == 409


def test_withdraw_and_batch_routes(api):
    first_instance, first_task = _submit(api, ["P1"])
    _, second_task = _submit(api, ["P2"])

    api.act_as("applicant")
    response = api.post(f"/api/v1/workflows/instances/{first_instance}/withdraw", json={})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "withdrawn"

    api.act_as("ops")
    response = api.post(
        "/api/v1/workflows/tasks/batch-action",
        json={"task_ids": [first_task, second_task], "action": "reject", "comment": "资料不全"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["succeeded"] == [second_task]
    assert [f["code"] for f in body["failed"]] == ["TASK_ALREADY_HANDLED"]
