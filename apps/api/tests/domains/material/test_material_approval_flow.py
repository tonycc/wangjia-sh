"""M2 产品上架审批全链路：草稿、导入批次、按批次提审、审批回写、写入口守卫与下游过滤。"""

from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db.session import get_db_session
from app.domains.brand_party.models import BrandPartyAccount
from app.domains.identity.dependencies import require_subject
from app.domains.material.models import MaterialBrand, MaterialProduct
from app.domains.material.validity import current_business_date
from app.domains.material.workflow_handler import EXPIRED_REJECT_REASON
from app.domains.workflow.models import WorkflowDefinition, WorkflowTask
from app.main import app
from tests.domains.workflow.conftest import TENANT_ID, Env, session_factory  # noqa: F401

FUTURE = (current_business_date() + timedelta(days=90)).isoformat()


@pytest.fixture
def api(session_factory):  # noqa: F811
    db = session_factory()
    env = Env(db, handler=None)
    ops_role = env.role("project-ops")
    supplier_role = env.role("brand-party")
    actors = {
        "admin": env.user("企业管理员", env.role("tenant-admin")),
        "ops": env.user("运营甲", ops_role),
        "reviewer": env.user("运营乙", ops_role),
        "supplier": env.user("供应商甲", supplier_role, supplier=True),
    }
    party_id = db.scalar(
        select(BrandPartyAccount.brand_party_id).where(
            BrandPartyAccount.identity_user_id == actors["supplier"].identity_user_id
        )
    )
    # 同一供应商的第二个账号，以及另一家供应商
    colleague = env.user("供应商甲同事", supplier_role)
    db.add(
        BrandPartyAccount(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            brand_party_id=party_id,
            identity_user_id=colleague.identity_user_id,
        )
    )
    actors["colleague"] = colleague
    actors["other_supplier"] = env.user("供应商乙", supplier_role, supplier=True)
    db.add(
        MaterialBrand(
            id=str(uuid4()),
            tenant_id=TENANT_ID,
            code="brand-a",
            name="甲品牌",
            brand_party_id=party_id,
            status="active",
        )
    )
    db.commit()
    state = {"subject": actors["ops"]}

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

    def act_as(name: str) -> TestClient:
        state["subject"] = actors[name]
        return client

    client.act_as = act_as
    client.db = db
    client.party_id = party_id
    yield client
    app.dependency_overrides.clear()
    db.close()


def _products(api) -> dict[str, MaterialProduct]:
    api.db.expire_all()
    return {
        product.name: product
        for product in api.db.scalars(
            select(MaterialProduct).where(MaterialProduct.deleted_at.is_(None))
        ).all()
    }


def _create(api, name: str, *, valid_until: str | None = FUTURE) -> str:
    parent = api.post("/api/v1/supply/materials/categories", json={"name": f"{name}大类"})
    child = api.post(
        "/api/v1/supply/materials/categories",
        json={"name": f"{name}小类", "parent_id": parent.json()["id"]},
    )
    response = api.post(
        "/api/v1/supply/materials/products",
        json={
            "name": name,
            "category_id": child.json()["id"],
            "price": "10.00",
            "valid_until": valid_until,
            "initial_sku": {"name": name, "unit": "piece"},
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["approval_status"] == "draft"
    assert response.json()["status"] == "discontinued"
    return response.json()["id"]


def _submit(api, **payload):
    return api.post("/api/v1/supply/materials/approval-batches/submit", json=payload)


def _task_id(api, instance_id: str) -> str:
    api.db.expire_all()
    return api.db.scalar(
        select(WorkflowTask.id).where(
            WorkflowTask.instance_id == instance_id, WorkflowTask.status == "pending"
        )
    )


def _supplier_import(api, rows: list[dict]) -> dict:
    response = api.act_as("supplier").post(
        "/api/v1/supply/materials/products/import",
        json={"items": rows, "source_filename": "甲品牌12月新品.xlsx"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _row(row_no: int, name: str, valid_until: str = FUTURE) -> dict:
    return {
        "row_no": row_no,
        "name": name,
        "brand_name": "甲品牌",
        "unit": "piece",
        "price": "99",
        "valid_until": valid_until,
    }


# ---------------------------------------------------------------------------
# 导入批次 → 整批提审 → 审批上架 → 供应商只读
# ---------------------------------------------------------------------------
def test_supplier_import_submit_approve_and_readonly(api):
    result = _supplier_import(api, [_row(1, "灯A"), _row(2, "灯B")])
    assert result["created"] == 2
    assert result["import_batch_no"].startswith("IMP-")
    products = _products(api)
    assert {p.approval_status for p in products.values()} == {"draft"}
    assert {p.import_batch_id for p in products.values()} == {result["import_batch_id"]}

    batches = api.get("/api/v1/supply/materials/import-batches", params={"has_drafts": True})
    assert [(b["batch_no"], b["draft_count"]) for b in batches.json()] == [
        (result["import_batch_no"], 2)
    ]
    assert batches.json()[0]["source_filename"] == "甲品牌12月新品.xlsx"
    # 另一家供应商看不到这个导入批次
    assert api.act_as("other_supplier").get("/api/v1/supply/materials/import-batches").json() == []

    response = _submit(api.act_as("supplier"), import_batch_id=result["import_batch_id"])
    assert response.status_code == 201, response.text
    batch = response.json()
    assert batch["status"] == "pending"
    assert batch["source_kind"] == "import"
    assert batch["title"] == "甲品牌12月新品（2 款）"
    assert batch["counts"]["pending"] == 2
    lamp_a = _products(api)["灯A"]
    assert lamp_a.approval_status == "pending"
    assert lamp_a.latest_approval_batch_id == batch["id"]

    # 待审期间全员锁定
    for name in ("supplier", "ops"):
        locked = api.act_as(name).patch(
            f"/api/v1/supply/materials/products/{lamp_a.id}", json={"name": "改名"}
        )
        assert locked.status_code == 409
        assert locked.json()["detail"]["code"] == "PRODUCT_UNDER_REVIEW"

    # 同供应商同事可查看详情，另一家供应商不可以
    instance_id = batch["workflow_instance_id"]
    assert (
        api.act_as("colleague").get(f"/api/v1/workflows/instances/{instance_id}").status_code == 200
    )
    denied = api.act_as("other_supplier").get(f"/api/v1/workflows/instances/{instance_id}")
    assert denied.status_code == 403

    approved = api.act_as("reviewer").post(
        f"/api/v1/workflows/tasks/{_task_id(api, instance_id)}/approve", json={}
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    item = approved.json()["items"][0]
    assert item["snapshot"]["brand_name"] == "甲品牌"
    assert item["snapshot"]["approval_status"] == "approved"
    assert "image_url" in item["snapshot"]
    assert "is_delivery_standard" in item["snapshot"]
    assert "is_centralized" in item["snapshot"]
    assert "remark" in item["snapshot"]
    assert {(p.approval_status, p.status) for p in _products(api).values()} == {
        ("approved", "active")
    }

    # 已审产品：供应商只读，运营方可维护
    supplier = api.act_as("supplier")
    readonly = [
        supplier.patch(f"/api/v1/supply/materials/products/{lamp_a.id}", json={"name": "x"}),
        supplier.delete(f"/api/v1/supply/materials/products/{lamp_a.id}"),
        supplier.post(
            "/api/v1/supply/materials/skus",
            json={"product_id": lamp_a.id, "name": "新规格", "unit": "piece"},
        ),
    ]
    assert [r.json()["detail"]["code"] for r in readonly] == [
        "PRODUCT_APPROVED_SUPPLIER_READONLY"
    ] * 3
    edited = api.act_as("ops").patch(
        f"/api/v1/supply/materials/products/{lamp_a.id}", json={"name": "灯A-运营修正"}
    )
    assert edited.status_code == 200, edited.text

    search = api.act_as("ops").get("/api/v1/supply/materials", params={"keyword": "灯"})
    assert search.json()["total"] == 2
    # 草稿已全部提审，导入批次不再出现在「有草稿」筛选中
    assert (
        api.act_as("supplier")
        .get("/api/v1/supply/materials/import-batches", params={"has_drafts": True})
        .json()
        == []
    )


def test_import_without_success_creates_no_batch(api):
    result = _supplier_import(api, [{"row_no": 1, "name": "", "unit": "piece"}])
    assert result["created"] == 0
    assert result["import_batch_id"] is None
    assert api.get("/api/v1/supply/materials/import-batches").json() == []


# ---------------------------------------------------------------------------
# 部分驳回、已驳回页签与整改重提
# ---------------------------------------------------------------------------
def test_partial_rejection_rejected_tab_and_resubmit(api):
    ids = [_create(api, name) for name in ("砖1", "砖2", "砖3")]
    batch = _submit(api, product_ids=ids).json()
    assert batch["source_kind"] == "manual"
    instance_id = batch["workflow_instance_id"]

    response = api.act_as("reviewer").post(
        f"/api/v1/workflows/tasks/{_task_id(api, instance_id)}/approve",
        json={"rejected_items": [{"target_id": ids[2], "reason": "缺少检测报告"}]},
    )
    assert response.json()["status"] == "partially_approved"
    rejected = _products(api)["砖3"]
    assert (rejected.approval_status, rejected.latest_reject_reason) == ("rejected", "缺少检测报告")

    ops = api.act_as("ops")
    tab = ops.get("/api/v1/supply/materials/approval-batches", params={"status": "rejected"})
    assert [(b["id"], b["open_rejected_count"]) for b in tab.json()["items"]] == [(batch["id"], 1)]
    assert tab.json()["items"][0]["latest_reject_reason"] == "缺少检测报告"

    # 驳回产品可整改后重提，旧批次自动退出已驳回页签
    fixed = ops.patch(f"/api/v1/supply/materials/products/{ids[2]}", json={"remark": "已补报告"})
    assert fixed.status_code == 200
    again = _submit(ops, product_ids=[ids[2]]).json()
    assert again["source_kind"] == "resubmit"
    tab = ops.get("/api/v1/supply/materials/approval-batches", params={"status": "rejected"})
    assert tab.json()["items"] == []
    pending = ops.get("/api/v1/supply/materials/approval-batches", params={"status": "pending"})
    assert [b["id"] for b in pending.json()["items"]] == [again["id"]]
    assert _products(api)["砖3"].latest_reject_reason is None


def test_whole_batch_reject_then_withdraw_rules(api):
    first = _submit(api, product_ids=[_create(api, "板1")]).json()
    api.act_as("reviewer").post(
        f"/api/v1/workflows/tasks/{_task_id(api, first['workflow_instance_id'])}/reject",
        json={"comment": "资料不全"},
    )
    assert _products(api)["板1"].approval_status == "rejected"

    second = _submit(api.act_as("ops"), product_ids=[_create(api, "板2")]).json()
    withdrawn = api.post(
        f"/api/v1/workflows/instances/{second['workflow_instance_id']}/withdraw", json={}
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert _products(api)["板2"].approval_status == "draft"


# ---------------------------------------------------------------------------
# 提审前置校验、Fail-Closed 与停用免审
# ---------------------------------------------------------------------------
def test_submit_validations(api):
    draft_id = _create(api, "柜1")
    expired_id = _create(api, "柜2")
    api.db.get(MaterialProduct, expired_id).valid_until = current_business_date() - timedelta(
        days=1
    )
    api.db.commit()

    expired = _submit(api, product_ids=[draft_id, expired_id])
    assert expired.status_code == 400
    assert expired.json()["detail"]["code"] == "PRODUCT_EXPIRED_CANNOT_SUBMIT"
    assert [p["product_id"] for p in expired.json()["detail"]["products"]] == [expired_id]

    missing = _submit(api, product_ids=[draft_id, "no-such-product"])
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "PRODUCT_NOT_FOUND"

    assert _submit(api, product_ids=[draft_id]).status_code == 201
    again = _submit(api, product_ids=[draft_id])
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "PRODUCT_NOT_SUBMITTABLE"

    assert _submit(api).status_code == 422
    assert _submit(api, product_ids=[draft_id], import_batch_id="x").status_code == 422
    # 供应商不能提交其他供应商或运营方的产品
    ops_product = _create(api.act_as("ops"), "柜3")
    foreign = _submit(api.act_as("supplier"), product_ids=[ops_product])
    assert foreign.status_code == 404


def test_missing_definition_fails_closed(api):
    product_id = _create(api, "窗1")
    definition = api.db.scalar(select(WorkflowDefinition))
    definition.deleted_at = definition.created_at
    api.db.commit()
    response = _submit(api, product_ids=[product_id])
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "WORKFLOW_DEFINITION_MISSING"
    # 整个提交回滚，产品仍是草稿
    product = _products(api)["窗1"]
    assert (product.approval_status, product.latest_approval_batch_id) == ("draft", None)


def test_disabled_workflow_auto_lists(api):
    product_id = _create(api, "门1")
    admin = api.act_as("admin")
    default_id = admin.get("/api/v1/workflows/definitions").json()["items"][0]["id"]
    disabled = admin.put(
        f"/api/v1/workflows/definitions/{default_id}",
        json={"enabled": False, "nodes": []},
    )
    assert disabled.status_code == 200, disabled.text
    batch = _submit(api.act_as("ops"), product_ids=[product_id]).json()
    assert batch["status"] == "approved"
    product = _products(api)["门1"]
    assert (product.approval_status, product.status) == ("approved", "active")


def test_final_approval_auto_rejects_expired(api):
    ids = [_create(api, "漆1"), _create(api, "漆2")]
    batch = _submit(api, product_ids=ids).json()
    api.db.get(MaterialProduct, ids[1]).valid_until = current_business_date() - timedelta(days=1)
    api.db.commit()
    response = api.act_as("reviewer").post(
        f"/api/v1/workflows/tasks/{_task_id(api, batch['workflow_instance_id'])}/approve", json={}
    )
    assert response.json()["status"] == "partially_approved"
    products = _products(api)
    assert products["漆1"].status == "active"
    assert products["漆2"].approval_status == "rejected"
    assert products["漆2"].latest_reject_reason == EXPIRED_REJECT_REASON


# ---------------------------------------------------------------------------
# 上下架、批量操作守卫、下游过滤与审核工作台筛选
# ---------------------------------------------------------------------------
def test_listing_rules_for_operator(api):
    draft_id = _create(api, "台1")
    not_approved = api.patch(
        f"/api/v1/supply/materials/products/{draft_id}", json={"status": "active"}
    )
    assert not_approved.status_code == 409
    assert not_approved.json()["detail"]["code"] == "PRODUCT_NOT_APPROVED"

    approved_id = _create(api, "台2")
    _submit(api, product_ids=[approved_id])
    batch = api.get("/api/v1/supply/materials/approval-batches", params={"status": "pending"})
    api.act_as("reviewer").post(
        f"/api/v1/workflows/tasks/"
        f"{_task_id(api, batch.json()['items'][0]['workflow_instance_id'])}/approve",
        json={},
    )
    ops = api.act_as("ops")
    path = f"/api/v1/supply/materials/products/{approved_id}"
    assert ops.patch(path, json={"status": "discontinued"}).json()["status"] == "discontinued"
    api.db.get(MaterialProduct, approved_id).valid_until = current_business_date() - timedelta(
        days=1
    )
    api.db.commit()
    expired = ops.patch(path, json={"status": "active"})
    assert expired.json()["detail"]["code"] == "PRODUCT_EXPIRED_CANNOT_LIST"
    relisted = ops.patch(path, json={"status": "active", "valid_until": FUTURE})
    assert relisted.json()["status"] == "active"


def test_batch_category_skips_products_under_review(api):
    ids = [_create(api, "架1"), _create(api, "架2")]
    _submit(api, product_ids=[ids[0]])
    parent = api.post("/api/v1/supply/materials/categories", json={"name": "新大类"})
    child = api.post(
        "/api/v1/supply/materials/categories",
        json={"name": "新小类", "parent_id": parent.json()["id"]},
    ).json()
    result = api.post(
        "/api/v1/supply/materials/products/batch-category",
        json={"product_ids": ids, "category_id": child["id"]},
    ).json()
    assert result["updated"] == 1
    skipped = [row for row in result["results"] if row["status"] == "failed"]
    assert [(row["product_id"], row["error_code"]) for row in skipped] == [
        (ids[0], "PRODUCT_UNDER_REVIEW")
    ]


def test_search_and_detail_hide_unapproved_products(api):
    product_id = _create(api, "隐藏龙头")
    sku_id = api.get("/api/v1/supply/materials/skus", params={"product_id": product_id}).json()[0][
        "id"
    ]
    for status in (None, "discontinued", "active"):
        params = {"keyword": "隐藏龙头"} | ({"status": status} if status else {})
        assert api.get("/api/v1/supply/materials", params=params).json()["total"] == 0
    assert api.get(f"/api/v1/supply/materials/{sku_id}").status_code == 404
    listed = api.get(
        "/api/v1/supply/materials/products", params={"approval_status": "draft"}
    ).json()
    assert [p["id"] for p in listed] == [product_id]


def test_review_workbench_filters_by_source(api):
    imported = _supplier_import(api, [_row(1, "源导入")])
    _submit(api.act_as("supplier"), import_batch_id=imported["import_batch_id"])
    _submit(api.act_as("ops"), product_ids=[_create(api, "源手工")])

    reviewer = api.act_as("reviewer")
    by_kind = reviewer.get("/api/v1/workflows/tasks", params={"source_kind": "import"}).json()
    assert [row["summary"]["source_kind"] for row in by_kind["items"]] == ["import"]
    by_party = reviewer.get(
        "/api/v1/workflows/tasks", params={"source_party_id": api.party_id}
    ).json()
    assert [row["summary"]["source_party_id"] for row in by_party["items"]] == [api.party_id]
    assert reviewer.get("/api/v1/workflows/tasks").json()["tab_counts"]["pending"] == 2

    # 供应商只能看到本供应商发起的提审批次
    own = api.act_as("supplier").get("/api/v1/supply/materials/approval-batches").json()
    assert [b["source_kind"] for b in own["items"]] == ["import"]
    assert own["items"][0]["source_party_id"] == api.party_id
    assert (
        api.act_as("other_supplier")
        .get("/api/v1/supply/materials/approval-batches")
        .json()["total"]
        == 0
    )


# ---------------------------------------------------------------------------
# 供应商独立审批流程（真实物料处理器 + HTTP 路由）
# ---------------------------------------------------------------------------
def test_supplier_flow_routes_supplier_batches_to_designated_reviewer(api):
    admin = api.act_as("admin")
    options = admin.get("/api/v1/workflows/definitions/scope-options").json()["items"]
    party = next(item for item in options if item["id"] == api.party_id)
    assert party["has_definition"] is False and party["status"] == "active"

    default = admin.get("/api/v1/workflows/definitions").json()["items"][0]
    detail = admin.get(f"/api/v1/workflows/definitions/{default['id']}").json()
    ops_role = next(role for role in detail["available_roles"] if role["code"] == "project-ops")
    reviewer_id = next(m["id"] for m in ops_role["members"] if m["name"] == "运营乙")

    invalid = admin.post(
        "/api/v1/workflows/definitions",
        json={
            "biz_type": "material_product_listing",
            "scope_type": "brand_party",
            "scope_id": api.party_id,
            "nodes": [
                {"name": "x", "approver_role_id": ops_role["id"], "approver_user_ids": ["nobody"]}
            ],
        },
    )
    assert invalid.status_code == 400
    assert invalid.json()["detail"]["code"] == "WORKFLOW_APPROVER_INVALID"
    assert invalid.json()["detail"]["users"][0]["user_id"] == "nobody"

    created = admin.post(
        "/api/v1/workflows/definitions",
        json={
            "biz_type": "material_product_listing",
            "scope_type": "brand_party",
            "scope_id": api.party_id,
            "nodes": [
                {
                    "name": "对接运营审核",
                    "approver_role_id": ops_role["id"],
                    "approver_user_ids": [reviewer_id],
                }
            ],
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["scope"]["id"] == api.party_id
    assert created.json()["nodes"][0]["approver_users"] == [
        {"id": reviewer_id, "name": "运营乙", "valid": True}
    ]

    result = _supplier_import(api, [_row(1, "柜A")])
    batch = _submit(api.act_as("supplier"), import_batch_id=result["import_batch_id"]).json()
    instance_id = batch["workflow_instance_id"]
    task_id = _task_id(api, instance_id)

    # 同角色但未被指定的运营甲看不到也不能审
    ops = api.act_as("ops")
    assert ops.get("/api/v1/workflows/tasks").json()["tab_counts"]["pending"] == 0
    denied = ops.post(f"/api/v1/workflows/tasks/{task_id}/approve", json={})
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "WORKFLOW_TASK_NOT_ASSIGNED"

    reviewer = api.act_as("reviewer")
    listed = reviewer.get("/api/v1/workflows/tasks").json()
    assert listed["tab_counts"]["pending"] == 1
    row = listed["items"][0]
    assert (row["assignee_mode"], row["current_assignee_user_names"]) == ("users", ["运营乙"])
    assert row["definition_scope_name"] == "供应商甲品牌"
    approved = reviewer.post(f"/api/v1/workflows/tasks/{task_id}/approve", json={})
    assert approved.json()["status"] == "approved"

    # 运营方自己提交的批次仍走默认流程，整个运营角色可审
    own = _submit(api.act_as("ops"), product_ids=[_create(api.act_as("ops"), "窗A")]).json()
    own_instance = api.act_as("admin").get(
        f"/api/v1/workflows/instances/{own['workflow_instance_id']}"
    )
    assert own_instance.json()["definition_scope_name"] is None
    assert own_instance.json()["assignee_mode"] == "role"

    removed = admin.delete(f"/api/v1/workflows/definitions/{created.json()['id']}")
    assert removed.status_code == 200
    assert [item["scope"] for item in removed.json()["items"]] == [None]
