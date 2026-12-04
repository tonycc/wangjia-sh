"""供应商独立审批流程与节点指定审批人：匹配、派发、鉴权、失效兜底、总开关与转交。"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.domains.identity.models import TenantMembership, TenantMembershipRole
from app.domains.workflow.errors import WorkflowError
from app.domains.workflow.handlers import MATERIAL_PRODUCT_LISTING
from app.domains.workflow.models import WorkflowAction, WorkflowTask
from app.domains.workflow.schemas import (
    CreateWorkflowDefinitionRequest,
    UpdateWorkflowDefinitionRequest,
    WorkflowNodeInput,
)
from app.domains.workflow.service import (
    WorkflowDefinitionService,
    WorkflowExecutionService,
    WorkflowItemInput,
    WorkflowQueryService,
)
from tests.domains.workflow.conftest import REVIEW, TENANT_ID

BIZ = MATERIAL_PRODUCT_LISTING
SCOPE = "brand_party"


def _expect(code: str, fn, *args, **kwargs) -> WorkflowError:
    with pytest.raises(WorkflowError) as info:
        fn(*args, **kwargs)
    assert info.value.code == code, str(info.value)
    return info.value


@pytest.fixture
def suppliers(handler):
    """给假处理器挂上适用范围钩子：甲、乙两家供应商，状态可在用例中修改。"""
    parties = {
        "party-a": {"id": "party-a", "name": "甲供应商", "status": "active"},
        "party-b": {"id": "party-b", "name": "乙供应商", "status": "active"},
    }
    handler.scope_options = lambda db, tenant_id, scope_type: list(parties.values())
    handler.scope_is_active = lambda db, tenant_id, scope_type, scope_id: (
        parties.get(scope_id, {}).get("status") == "active"
    )
    return parties


@pytest.fixture
def actors(env, suppliers):
    ops_role = env.role("project-ops")
    qc_role = env.custom_role("品控组", [REVIEW])
    return {
        "admin": env.user("企业管理员", env.role("tenant-admin")),
        "applicant": env.user("运营甲", ops_role),
        "ops": env.user("运营乙", ops_role),
        "qc_zhang": env.user("品控张三", qc_role),
        "qc_li": env.user("品控李四", qc_role),
        "qc_wang": env.user("品控王五", qc_role),
        "ops_role": ops_role,
        "qc_role": qc_role,
    }


def _node(name: str, role, *users) -> WorkflowNodeInput:
    return WorkflowNodeInput(
        name=name,
        approver_role_id=role.id,
        approver_user_ids=[user.identity_user_id for user in users],
    )


def _create_scoped(env, actors, scope_id: str = "party-a", nodes=None):
    nodes = nodes or [
        _node("运营初审", actors["ops_role"]),
        _node("品控终审", actors["qc_role"], actors["qc_zhang"], actors["qc_li"]),
    ]
    return WorkflowDefinitionService(env.db).create_definition(
        TENANT_ID,
        CreateWorkflowDefinitionRequest(
            biz_type=BIZ, scope_type=SCOPE, scope_id=scope_id, nodes=nodes
        ),
        actors["admin"],
    )


def _submit(env, applicant, scope_id: str | None, targets=("P1",)):
    return WorkflowExecutionService(env.db).start_instance(
        tenant_id=TENANT_ID,
        biz_type=BIZ,
        target_type="material_approval_batch",
        target_id=str(uuid4()),
        title="批次",
        items=[WorkflowItemInput("material_product", target, {}) for target in targets],
        applicant_id=applicant.identity_user_id,
        scope=(SCOPE, scope_id) if scope_id else None,
    )


def _task(env, instance) -> WorkflowTask:
    return env.db.scalar(
        select(WorkflowTask).where(
            WorkflowTask.instance_id == instance.id, WorkflowTask.status == "pending"
        )
    )


def _pending_count(env, subject) -> int:
    return (
        WorkflowQueryService(env.db)
        .list_tasks(
            TENANT_ID, subject, biz_type=BIZ, tab="pending", keyword=None, page=1, page_size=20
        )
        .tab_counts.pending
    )


def _drop_role(env, subject, role) -> None:
    link = env.db.scalar(
        select(TenantMembershipRole).where(
            TenantMembershipRole.membership_id == subject.membership_id,
            TenantMembershipRole.role_id == role.id,
        )
    )
    link.deleted_at = datetime.now(UTC)
    env.db.flush()


# ---------------------------------------------------------------------------
# 流程匹配
# ---------------------------------------------------------------------------
def test_supplier_flow_matches_only_its_supplier(env, actors):
    scoped = _create_scoped(env, actors)
    assert scoped.scope.name == "甲供应商"
    assert [len(node.approver_users) for node in scoped.nodes] == [0, 2]
    default_id = WorkflowDefinitionService(env.db).find_default(TENANT_ID, BIZ).id

    from_a = _submit(env, actors["applicant"], "party-a", ["A1"])
    from_b = _submit(env, actors["applicant"], "party-b", ["B1"])
    from_ops = _submit(env, actors["applicant"], None, ["O1"])
    assert (from_a.definition_id, from_a.total_steps) == (scoped.id, 2)
    assert from_a.payload_snapshot_json["scope"]["name"] == "甲供应商"
    assert from_b.definition_id == default_id and from_b.total_steps == 1
    assert from_ops.definition_id == default_id
    assert from_ops.payload_snapshot_json["scope"] is None

    listing = WorkflowDefinitionService(env.db).list_definitions(TENANT_ID, BIZ)
    assert [(item.scope.name if item.scope else None) for item in listing.items] == [
        None,
        "甲供应商",
    ]
    counts = {item.id: item.in_flight_count for item in listing.items}
    assert counts == {default_id: 2, scoped.id: 1}


def test_inactive_supplier_falls_back_to_default(env, actors, suppliers):
    scoped = _create_scoped(env, actors)
    suppliers["party-a"]["status"] = "inactive"
    instance = _submit(env, actors["applicant"], "party-a")
    assert instance.definition_id != scoped.id
    listing = WorkflowDefinitionService(env.db).list_definitions(TENANT_ID, BIZ)
    assert any("暂不参与匹配" in issue for issue in listing.items[1].issues)
    _expect("WORKFLOW_SCOPE_INVALID", _create_scoped, env, actors, "party-a")


def test_master_switch_auto_approves_supplier_flows_too(env, actors, handler):
    _create_scoped(env, actors)
    service = WorkflowDefinitionService(env.db)
    default = service.find_default(TENANT_ID, BIZ)
    service.update_definition(
        TENANT_ID, default.id, UpdateWorkflowDefinitionRequest(enabled=False), actors["admin"]
    )
    instance = _submit(env, actors["applicant"], "party-a")
    assert instance.status == "approved"
    assert instance.definition_id == default.id


# ---------------------------------------------------------------------------
# 指定审批人
# ---------------------------------------------------------------------------
def test_designated_users_gate_level_two(env, actors):
    _create_scoped(env, actors)
    instance = _submit(env, actors["applicant"], "party-a")
    service = WorkflowExecutionService(env.db)
    # 第 1 级未指定人员：整个运营角色可审
    service.approve_task(TENANT_ID, _task(env, instance).id, actors["ops"])

    task = _task(env, instance)
    assert task.step_order == 2
    assert _pending_count(env, actors["qc_wang"]) == 0
    assert _pending_count(env, actors["qc_zhang"]) == 1
    _expect(
        "WORKFLOW_TASK_NOT_ASSIGNED", service.approve_task, TENANT_ID, task.id, actors["qc_wang"]
    )

    query = WorkflowQueryService(env.db)
    detail = query.get_instance(TENANT_ID, instance.id, actors["qc_wang"])
    assert detail.can_review is False
    assert detail.assignee_mode == "users"
    assert detail.current_assignee_user_names == ["品控张三", "品控李四"]
    assert detail.steps[1].approver_user_names == ["品控张三", "品控李四"]
    assert query.get_instance(TENANT_ID, instance.id, actors["qc_li"]).can_review is True

    service.approve_task(TENANT_ID, task.id, actors["qc_li"])
    assert instance.status == "approved"


def test_user_removed_from_role_loses_access_even_if_listed(env, actors):
    _create_scoped(
        env,
        actors,
        nodes=[_node("品控审核", actors["qc_role"], actors["qc_zhang"], actors["qc_li"])],
    )
    instance = _submit(env, actors["applicant"], "party-a")
    task = _task(env, instance)
    _drop_role(env, actors["qc_zhang"], actors["qc_role"])

    service = WorkflowExecutionService(env.db)
    _expect("TASK_ROLE_FORBIDDEN", service.approve_task, TENANT_ID, task.id, actors["qc_zhang"])
    # 李四仍有效：未被指定的王五依旧不可审
    _expect(
        "WORKFLOW_TASK_NOT_ASSIGNED", service.approve_task, TENANT_ID, task.id, actors["qc_wang"]
    )
    detail = WorkflowQueryService(env.db).get_instance(TENANT_ID, instance.id, actors["admin"])
    assert detail.assignee_mode == "users"


def test_all_designated_users_invalid_opens_task_to_role(env, actors):
    _create_scoped(env, actors, nodes=[_node("品控审核", actors["qc_role"], actors["qc_zhang"])])
    instance = _submit(env, actors["applicant"], "party-a")
    task = _task(env, instance)
    membership = env.db.get(TenantMembership, actors["qc_zhang"].membership_id)
    membership.status = "disabled"
    env.db.flush()

    detail = WorkflowQueryService(env.db).get_instance(TENANT_ID, instance.id, actors["qc_wang"])
    assert detail.assignee_mode == "fallback"
    assert detail.can_review is True
    assert _pending_count(env, actors["qc_wang"]) == 1
    listing = WorkflowDefinitionService(env.db).list_definitions(TENANT_ID, BIZ)
    assert "第 1 级：指定人员已全部失效，当前由整个角色审批" in listing.items[1].issues

    WorkflowExecutionService(env.db).approve_task(TENANT_ID, task.id, actors["qc_wang"])
    assert instance.status == "approved"


# ---------------------------------------------------------------------------
# 配置校验与删除
# ---------------------------------------------------------------------------
def test_definition_validation_rules(env, actors):
    scoped = _create_scoped(env, actors)
    service = WorkflowDefinitionService(env.db)
    _expect("WORKFLOW_SCOPE_DUPLICATE", _create_scoped, env, actors, "party-a")

    error = _expect(
        "WORKFLOW_APPROVER_INVALID",
        _create_scoped,
        env,
        actors,
        "party-b",
        [_node("品控审核", actors["qc_role"], actors["ops"])],
    )
    assert error.detail["users"][0]["name"] == "运营乙"
    assert "品控组" in error.detail["users"][0]["reason"]

    _expect(
        "WORKFLOW_SCOPE_SWITCH_UNSUPPORTED",
        service.update_definition,
        TENANT_ID,
        scoped.id,
        UpdateWorkflowDefinitionRequest(enabled=False, nodes=[]),
        actors["admin"],
    )
    default = service.find_default(TENANT_ID, BIZ)
    _expect(
        "WORKFLOW_DEFAULT_UNDELETABLE",
        service.delete_definition,
        TENANT_ID,
        default.id,
        actors["admin"],
    )

    options = service.scope_options(TENANT_ID, BIZ, SCOPE)
    assert {(item.name, item.has_definition) for item in options.items} == {
        ("甲供应商", True),
        ("乙供应商", False),
    }


def test_deleting_supplier_flow_keeps_in_flight_and_reverts_new_submissions(env, actors):
    scoped = _create_scoped(env, actors)
    in_flight = _submit(env, actors["applicant"], "party-a")
    service = WorkflowDefinitionService(env.db)
    listing = service.delete_definition(TENANT_ID, scoped.id, actors["admin"])
    assert len(listing.items) == 1

    after = _submit(env, actors["applicant"], "party-a", ["P2"])
    assert after.definition_id == listing.items[0].id
    # 在途批次按快照继续走完 2 级
    execution = WorkflowExecutionService(env.db)
    execution.approve_task(TENANT_ID, _task(env, in_flight).id, actors["ops"])
    execution.approve_task(TENANT_ID, _task(env, in_flight).id, actors["qc_zhang"])
    assert in_flight.status == "approved"
    # 可重新为该供应商建流程
    assert _create_scoped(env, actors).scope.id == "party-a"


# ---------------------------------------------------------------------------
# 转交
# ---------------------------------------------------------------------------
def test_reassign_within_role_to_other_users(env, actors):
    _create_scoped(env, actors, nodes=[_node("品控审核", actors["qc_role"], actors["qc_zhang"])])
    instance = _submit(env, actors["applicant"], "party-a")
    task = _task(env, instance)
    service = WorkflowExecutionService(env.db)
    admin = actors["admin"]

    _expect(
        "REASSIGN_NO_CHANGE",
        service.reassign_task,
        TENANT_ID,
        task.id,
        admin,
        assignee_role_id=actors["qc_role"].id,
        assignee_user_ids=[actors["qc_zhang"].identity_user_id],
        comment="x",
    )
    service.reassign_task(
        TENANT_ID,
        task.id,
        admin,
        assignee_role_id=actors["qc_role"].id,
        assignee_user_ids=[actors["qc_wang"].identity_user_id],
        comment="张三休假",
    )
    _expect(
        "WORKFLOW_TASK_NOT_ASSIGNED", service.approve_task, TENANT_ID, task.id, actors["qc_zhang"]
    )
    action = env.db.scalar(select(WorkflowAction).where(WorkflowAction.action == "reassign"))
    assert action.comment == "品控组（指定 品控张三） → 品控组（指定 品控王五）：张三休假"
    assert action.detail_json["to"]["user_names"] == ["品控王五"]

    # 改回整个角色
    service.reassign_task(
        TENANT_ID, task.id, admin, assignee_role_id=actors["qc_role"].id, comment="放开"
    )
    service.approve_task(TENANT_ID, task.id, actors["qc_li"])
    assert instance.status == "approved"
