"""M1 通用审批引擎：配置校验、多级流转、部分通过、驳回、撤回、转交、免审与 Fail-Closed。"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.domains.identity.identity_service import IdentityService
from app.domains.identity.models import TenantModuleAccess
from app.domains.workflow.errors import WorkflowError
from app.domains.workflow.handlers import MATERIAL_PRODUCT_LISTING
from app.domains.workflow.models import (
    WorkflowAction,
    WorkflowDefinition,
    WorkflowDefinitionNode,
    WorkflowTask,
)
from app.domains.workflow.schemas import UpdateWorkflowDefinitionRequest, WorkflowNodeInput
from app.domains.workflow.service import (
    WorkflowDefinitionService,
    WorkflowExecutionService,
    WorkflowQueryService,
)
from tests.domains.workflow.conftest import CONFIG, REVIEW, TENANT_ID

BIZ = MATERIAL_PRODUCT_LISTING


def _expect(code: str, fn, *args, **kwargs) -> WorkflowError:
    with pytest.raises(WorkflowError) as info:
        fn(*args, **kwargs)
    assert info.value.code == code, str(info.value)
    return info.value


def _default_id(env) -> str:
    return WorkflowDefinitionService(env.db).find_default(TENANT_ID, BIZ).id


def _configure(env, admin, *roles, enabled: bool = True):
    return WorkflowDefinitionService(env.db).update_definition(
        TENANT_ID,
        _default_id(env),
        UpdateWorkflowDefinitionRequest(
            enabled=enabled,
            nodes=[
                WorkflowNodeInput(name=f"第{i}级审核", approver_role_id=role.id)
                for i, role in enumerate(roles, start=1)
            ],
        ),
        admin,
    )


def _current_task(env, instance) -> WorkflowTask:
    return env.db.scalar(
        select(WorkflowTask).where(
            WorkflowTask.instance_id == instance.id, WorkflowTask.status == "pending"
        )
    )


@pytest.fixture
def actors(env):
    ops_role = env.role("project-ops")
    return {
        "admin": env.user("企业管理员", env.role("tenant-admin")),
        "applicant": env.user("运营甲", ops_role),
        "ops": env.user("运营乙", ops_role),
        "ops_role": ops_role,
    }


# ---------------------------------------------------------------------------
# 流程定义
# ---------------------------------------------------------------------------
def test_default_definition_seeded_with_project_ops(env, actors):
    response = WorkflowDefinitionService(env.db).get_definition(TENANT_ID, _default_id(env))
    assert response.enabled is True
    assert response.version == 1
    assert [(n.step_order, n.name, n.approver_role_id) for n in response.nodes] == [
        (1, "运营审核", actors["ops_role"].id)
    ]
    options = {role.code: role for role in response.available_roles}
    assert options["project-ops"].eligible is True
    assert options["project-ops"].member_count == 2
    assert options["brand-party"].is_supplier_role is True
    assert options["brand-party"].eligible is False


def test_update_definition_rejects_ineligible_roles(env, actors):
    admin = actors["admin"]
    no_permission = env.custom_role("设计师", ["material:read"])
    env.user("设计师甲", no_permission)
    empty = env.custom_role("空审核组", [REVIEW])
    supplier_only = env.custom_role("供应商审核组", [REVIEW])
    env.user("供应商账号", supplier_only, supplier=True)

    _expect("WORKFLOW_ROLE_SUPPLIER_FORBIDDEN", _configure, env, admin, env.role("brand-party"))
    _expect("WORKFLOW_ROLE_LACKS_PERMISSION", _configure, env, admin, no_permission)
    _expect("WORKFLOW_ROLE_HAS_NO_MEMBERS", _configure, env, admin, empty)
    # 绑定供应商主体的账号不计入有效审核成员
    _expect("WORKFLOW_ROLE_HAS_NO_MEMBERS", _configure, env, admin, supplier_only)
    _expect("WORKFLOW_NODES_REQUIRED", _configure, env, admin)
    error = _expect("WORKFLOW_ROLE_NOT_FOUND", _configure, env, admin, type("R", (), {"id": "x"}))
    assert error.status_code == 404


def test_update_definition_bumps_version_and_replaces_nodes(env, actors):
    reviewers = env.custom_role("品控组", [REVIEW])
    env.user("品控甲", reviewers)
    response = _configure(env, actors["admin"], actors["ops_role"], reviewers)
    assert response.version == 2
    assert [n.approver_role_id for n in response.nodes] == [actors["ops_role"].id, reviewers.id]
    deleted = env.db.scalars(
        select(WorkflowDefinitionNode).where(WorkflowDefinitionNode.deleted_at.is_not(None))
    ).all()
    assert len(deleted) == 1

    disabled = _configure(env, actors["admin"], enabled=False)
    assert disabled.version == 3
    assert disabled.enabled is False
    assert disabled.nodes == []


# ---------------------------------------------------------------------------
# 提交：Fail-Closed 与显式停用免审
# ---------------------------------------------------------------------------
def test_missing_definition_fails_closed(env, actors):
    definition = env.db.scalar(select(WorkflowDefinition))
    definition.deleted_at = datetime.now(UTC)
    env.db.flush()
    error = _expect("WORKFLOW_DEFINITION_MISSING", env.submit, actors["applicant"], ["P1"])
    assert error.status_code == 503
    assert env.handler.calls == []


def test_disabled_definition_auto_approves(env, actors):
    _configure(env, actors["admin"], enabled=False)
    instance = env.submit(actors["applicant"], ["P1", "P2"])
    assert instance.status == "approved"
    assert instance.total_steps == 0
    assert env.items(instance) == {"P1": "approved", "P2": "approved"}
    assert env.handler.calls == [("approved", ["P1", "P2"])]
    actions = env.db.scalars(
        select(WorkflowAction.action).where(WorkflowAction.instance_id == instance.id)
    ).all()
    assert sorted(actions) == ["auto_approve", "submit"]


def test_target_cannot_be_in_two_pending_instances(env, actors):
    first = env.submit(actors["applicant"], ["P1"])
    error = _expect("WORKFLOW_TARGET_ALREADY_IN_REVIEW", env.submit, actors["applicant"], ["P1"])
    assert error.status_code == 409
    WorkflowExecutionService(env.db).reject_task(
        TENANT_ID, _current_task(env, first).id, actors["ops"], comment="图片不清晰"
    )
    again = env.submit(actors["applicant"], ["P1"])
    assert again.status == "pending"


# ---------------------------------------------------------------------------
# 多级流转与部分通过
# ---------------------------------------------------------------------------
def test_multi_level_partial_approval(env, actors):
    qc_role = env.custom_role("品控组", [REVIEW])
    qc = env.user("品控甲", qc_role)
    _configure(env, actors["admin"], actors["ops_role"], qc_role)
    instance = env.submit(actors["applicant"], ["P1", "P2", "P3"])
    service = WorkflowExecutionService(env.db)

    # 1 级只驳回 P3，其余流转到 2 级
    service.approve_task(
        TENANT_ID,
        _current_task(env, instance).id,
        actors["ops"],
        rejected_items=[("P3", "价格缺失")],
    )
    assert instance.status == "pending"
    assert instance.current_step_order == 2
    assert env.items(instance) == {"P1": "pending", "P2": "pending", "P3": "rejected"}
    assert env.handler.calls == [("rejected", ["P3"])]

    # 1 级审核人不能处理 2 级任务
    step2 = _current_task(env, instance)
    assert step2.assignee_role_id == qc_role.id
    _expect("TASK_ROLE_FORBIDDEN", service.approve_task, TENANT_ID, step2.id, actors["ops"])

    service.approve_task(TENANT_ID, step2.id, qc, comment="通过")
    assert instance.status == "partially_approved"
    assert env.items(instance) == {"P1": "approved", "P2": "approved", "P3": "rejected"}
    assert env.handler.calls[-1] == ("approved", ["P1", "P2"])

    detail = WorkflowQueryService(env.db).get_instance(TENANT_ID, instance.id, actors["admin"])
    assert [s.state for s in detail.steps] == ["done", "done"]
    assert detail.counts.approved == 2 and detail.counts.rejected == 1
    assert [a.action for a in detail.actions] == ["submit", "approve", "approve"]


def test_approve_validates_rejected_items(env, actors):
    instance = env.submit(actors["applicant"], ["P1", "P2"])
    task_id = _current_task(env, instance).id
    service = WorkflowExecutionService(env.db)
    ops = actors["ops"]
    _expect(
        "REJECT_REASON_REQUIRED",
        service.approve_task,
        TENANT_ID,
        task_id,
        ops,
        rejected_items=[("P1", "  ")],
    )
    _expect(
        "WORKFLOW_ITEM_NOT_IN_REVIEW",
        service.approve_task,
        TENANT_ID,
        task_id,
        ops,
        rejected_items=[("P9", "x")],
    )
    _expect(
        "ALL_ITEMS_REJECTED_USE_REJECT",
        service.approve_task,
        TENANT_ID,
        task_id,
        ops,
        rejected_items=[("P1", "a"), ("P2", "b")],
    )
    assert instance.status == "pending"


def test_final_approval_auto_rejects_blocked_items(env, actors):
    env.handler.blockers = {"P2": "产品已过期"}
    instance = env.submit(actors["applicant"], ["P1", "P2"])
    WorkflowExecutionService(env.db).approve_task(
        TENANT_ID, _current_task(env, instance).id, actors["ops"]
    )
    assert instance.status == "partially_approved"
    assert env.items(instance) == {"P1": "approved", "P2": "rejected"}
    assert env.handler.calls == [("rejected", ["P2"]), ("approved", ["P1"])]


def test_final_approval_all_blocked_becomes_rejected(env, actors):
    env.handler.blockers = {"P1": "产品已过期"}
    instance = env.submit(actors["applicant"], ["P1"])
    WorkflowExecutionService(env.db).approve_task(
        TENANT_ID, _current_task(env, instance).id, actors["ops"]
    )
    assert instance.status == "rejected"
    assert instance.reject_reason == "产品已过期"


def test_whole_batch_reject_requires_reason(env, actors):
    instance = env.submit(actors["applicant"], ["P1", "P2"])
    task_id = _current_task(env, instance).id
    service = WorkflowExecutionService(env.db)
    _expect(
        "REJECT_REASON_REQUIRED",
        service.reject_task,
        TENANT_ID,
        task_id,
        actors["ops"],
        comment=" ",
    )
    service.reject_task(TENANT_ID, task_id, actors["ops"], comment="资料不全")
    assert instance.status == "rejected"
    assert instance.reject_reason == "资料不全"
    assert env.items(instance) == {"P1": "rejected", "P2": "rejected"}


# ---------------------------------------------------------------------------
# 审核人资格
# ---------------------------------------------------------------------------
def test_self_approval_is_allowed(env, actors):
    applicant = actors["applicant"]
    instance = env.submit(applicant, ["P1"])
    WorkflowExecutionService(env.db).approve_task(
        TENANT_ID, _current_task(env, instance).id, applicant
    )
    assert instance.status == "approved"


def test_supplier_account_cannot_approve(env, actors):
    supplier = env.user("供应商运营", actors["ops_role"], supplier=True)
    instance = env.submit(actors["applicant"], ["P1"])
    error = _expect(
        "SUPPLIER_CANNOT_APPROVE",
        WorkflowExecutionService(env.db).approve_task,
        TENANT_ID,
        _current_task(env, instance).id,
        supplier,
    )
    assert error.status_code == 403
    listing = WorkflowQueryService(env.db).list_tasks(
        TENANT_ID, supplier, biz_type=BIZ, tab="pending", keyword=None, page=1, page_size=20
    )
    assert listing.tab_counts.pending == 0


# ---------------------------------------------------------------------------
# 撤回、并发锁语义与转交
# ---------------------------------------------------------------------------
def test_withdraw_by_applicant_then_approve_conflicts(env, actors):
    instance = env.submit(actors["applicant"], ["P1", "P2"])
    task_id = _current_task(env, instance).id
    service = WorkflowExecutionService(env.db)
    _expect(
        "WORKFLOW_WITHDRAW_FORBIDDEN",
        service.withdraw_instance,
        TENANT_ID,
        instance.id,
        actors["ops"],
    )

    service.withdraw_instance(TENANT_ID, instance.id, actors["applicant"], comment="补充图片")
    assert instance.status == "withdrawn"
    assert env.items(instance) == {"P1": "withdrawn", "P2": "withdrawn"}
    assert env.db.get(WorkflowTask, task_id).status == "cancelled"
    assert env.handler.calls == [("withdrawn", ["P1", "P2"])]
    error = _expect("TASK_ALREADY_HANDLED", service.approve_task, TENANT_ID, task_id, actors["ops"])
    assert error.status_code == 409


def test_approve_then_withdraw_conflicts(env, actors):
    instance = env.submit(actors["applicant"], ["P1"])
    service = WorkflowExecutionService(env.db)
    service.approve_task(TENANT_ID, _current_task(env, instance).id, actors["ops"])
    error = _expect(
        "WORKFLOW_INSTANCE_NOT_PENDING",
        service.withdraw_instance,
        TENANT_ID,
        instance.id,
        actors["applicant"],
    )
    assert error.status_code == 409


def test_admin_can_withdraw_others_instance(env, actors):
    instance = env.submit(actors["applicant"], ["P1"])
    assert CONFIG in actors["admin"].permissions
    WorkflowExecutionService(env.db).withdraw_instance(TENANT_ID, instance.id, actors["admin"])
    assert instance.status == "withdrawn"


def test_reassign_moves_task_to_target_role(env, actors):
    qc_role = env.custom_role("品控组", [REVIEW])
    qc = env.user("品控甲", qc_role)
    no_permission = env.custom_role("设计师", ["material:read"])
    env.user("设计师甲", no_permission)
    instance = env.submit(actors["applicant"], ["P1"])
    task = _current_task(env, instance)
    service = WorkflowExecutionService(env.db)
    admin = actors["admin"]

    _expect(
        "REASSIGN_REASON_REQUIRED",
        service.reassign_task,
        TENANT_ID,
        task.id,
        admin,
        assignee_role_id=qc_role.id,
        comment="",
    )
    _expect(
        "REASSIGN_NO_CHANGE",
        service.reassign_task,
        TENANT_ID,
        task.id,
        admin,
        assignee_role_id=actors["ops_role"].id,
        comment="x",
    )
    _expect(
        "WORKFLOW_ROLE_LACKS_PERMISSION",
        service.reassign_task,
        TENANT_ID,
        task.id,
        admin,
        assignee_role_id=no_permission.id,
        comment="x",
    )

    service.reassign_task(
        TENANT_ID, task.id, admin, assignee_role_id=qc_role.id, comment="运营组休假"
    )
    _expect("TASK_ROLE_FORBIDDEN", service.approve_task, TENANT_ID, task.id, actors["ops"])
    service.approve_task(TENANT_ID, task.id, qc)
    assert instance.status == "approved"
    reassign = env.db.scalar(select(WorkflowAction).where(WorkflowAction.action == "reassign"))
    # 时间轴记录管理员自己的角色，目标角色写在说明里
    assert reassign.actor_role_snapshot == env.role("tenant-admin").name
    assert "→ 品控组" in reassign.comment
    assert "运营组休假" in reassign.comment


def test_in_flight_instances_keep_definition_snapshot(env, actors):
    instance = env.submit(actors["applicant"], ["P1"])
    qc_role = env.custom_role("品控组", [REVIEW])
    env.user("品控甲", qc_role)
    _configure(env, actors["admin"], qc_role, actors["ops_role"])
    # 在途实例仍按提交时的 1 级流程终审
    WorkflowExecutionService(env.db).approve_task(
        TENANT_ID, _current_task(env, instance).id, actors["ops"]
    )
    assert instance.definition_version == 1
    assert instance.status == "approved"


# ---------------------------------------------------------------------------
# 批量操作与查询
# ---------------------------------------------------------------------------
def test_batch_action_reports_partial_failures(env, actors):
    first = env.submit(actors["applicant"], ["P1"], title="批次一")
    second = env.submit(actors["applicant"], ["P2"], title="批次二")
    first_task = _current_task(env, first).id
    second_task = _current_task(env, second).id
    service = WorkflowExecutionService(env.db)
    service.approve_task(TENANT_ID, first_task, actors["ops"])

    result = service.batch_action(
        TENANT_ID,
        actors["ops"],
        task_ids=[first_task, second_task, "missing"],
        action="approve",
        comment=None,
    )
    assert result.succeeded == [second_task]
    assert {(f.task_id, f.code) for f in result.failed} == {
        ("missing", "WORKFLOW_TASK_NOT_FOUND"),
        (first_task, "TASK_ALREADY_HANDLED"),
    }
    assert second.status == "approved"


def test_task_list_tabs_and_permissions(env, actors):
    env.submit(actors["applicant"], ["P1"], title="灯具批次")
    done = env.submit(actors["applicant"], ["P2"], title="地板批次")
    query = WorkflowQueryService(env.db)
    WorkflowExecutionService(env.db).approve_task(
        TENANT_ID, _current_task(env, done).id, actors["ops"]
    )

    listing = query.list_tasks(
        TENANT_ID, actors["ops"], biz_type=BIZ, tab="pending", keyword=None, page=1, page_size=20
    )
    assert listing.tab_counts.model_dump() == {"pending": 1, "handled": 1, "all": 2}
    assert [row.title for row in listing.items] == ["灯具批次"]
    assert listing.items[0].can_review is True
    assert listing.items[0].can_withdraw is False

    searched = query.list_tasks(
        TENANT_ID, actors["ops"], biz_type=BIZ, tab="all", keyword="地板", page=1, page_size=20
    )
    assert [row.status for row in searched.items] == ["approved"]

    _expect(
        "PERMISSION_DENIED",
        query.list_tasks,
        TENANT_ID,
        actors["admin"],
        biz_type=BIZ,
        tab="pending",
        keyword=None,
        page=1,
        page_size=20,
    )
    in_flight = query.list_in_flight(
        TENANT_ID, actors["admin"], biz_type=BIZ, keyword=None, page=1, page_size=20
    )
    assert in_flight.total == 1
    assert in_flight.items[0].can_withdraw is True


def test_instance_detail_access_and_item_filter(env, actors):
    instance = env.submit(actors["applicant"], ["P1", "P2"])
    WorkflowExecutionService(env.db).approve_task(
        TENANT_ID, _current_task(env, instance).id, actors["ops"], rejected_items=[("P2", "缺图")]
    )
    query = WorkflowQueryService(env.db)
    outsider = env.user("设计师甲", env.custom_role("设计师", ["material:read"]))
    _expect("WORKFLOW_INSTANCE_ACCESS_DENIED", query.get_instance, TENANT_ID, instance.id, outsider)

    detail = query.get_instance(TENANT_ID, instance.id, actors["applicant"], item_status="rejected")
    assert [(i.target_id, i.reject_reason) for i in detail.items] == [("P2", "缺图")]
    assert detail.items[0].handled_by_name == "运营乙"
    searched = query.get_instance(TENANT_ID, instance.id, actors["applicant"], keyword="产品P1")
    assert [i.target_id for i in searched.items] == ["P1"]


def test_create_tenant_seeds_default_definition(env):
    info = IdentityService(env.db).create_tenant(
        code="new-tenant", name="新租户", description=None, modules_enabled=[]
    )
    definition = env.db.scalar(
        select(WorkflowDefinition).where(WorkflowDefinition.tenant_id == info.id)
    )
    assert definition is not None and definition.enabled is True


def test_review_requires_material_module(env, actors):
    instance = env.submit(actors["applicant"], ["P1"])
    access_row = env.db.scalar(
        select(TenantModuleAccess).where(
            TenantModuleAccess.tenant_id == TENANT_ID, TenantModuleAccess.module_code == "material"
        )
    )
    access_row.enabled = False
    env.db.flush()
    service = WorkflowExecutionService(env.db)
    task_id = _current_task(env, instance).id
    error = _expect("MODULE_DISABLED", service.approve_task, TENANT_ID, task_id, actors["ops"])
    assert error.status_code == 403
    _expect(
        "MODULE_DISABLED",
        WorkflowQueryService(env.db).list_tasks,
        TENANT_ID,
        actors["ops"],
        biz_type=BIZ,
        tab="pending",
        keyword=None,
        page=1,
        page_size=20,
    )
    # 审批流配置与撤回不受业务模块限制
    service.withdraw_instance(TENANT_ID, instance.id, actors["applicant"])
    assert instance.status == "withdrawn"
