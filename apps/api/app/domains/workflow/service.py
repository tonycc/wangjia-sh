"""通用审批引擎：流程定义配置、实例流转与查询。

所有写操作只 flush 不 commit，由请求级会话统一提交，保证审批状态与业务回调同事务。
修改在途实例的动作统一先锁定 ``workflow_instances`` 行，再校验状态。
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import exists, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domains.identity.dependencies import CurrentSubject
from app.domains.identity.models import IdentityUser, Role
from app.domains.workflow import access
from app.domains.workflow.errors import (
    WorkflowError,
    bad_request,
    conflict,
    forbidden,
    not_found,
    unavailable,
)
from app.domains.workflow.handlers import (
    BizTypeConfig,
    get_biz_type,
    get_handler,
    optional_hook,
)
from app.domains.workflow.models import (
    WorkflowAction,
    WorkflowDefinition,
    WorkflowDefinitionNode,
    WorkflowInstance,
    WorkflowInstanceItem,
    WorkflowTask,
)
from app.domains.workflow.schemas import (
    MAX_BATCH_ACTION_TASKS,
    BatchTaskActionFailure,
    BatchTaskActionResponse,
    UpdateWorkflowDefinitionRequest,
    WorkflowActionResponse,
    WorkflowDefinitionResponse,
    WorkflowInFlightListResponse,
    WorkflowInstanceDetail,
    WorkflowInstanceSummary,
    WorkflowItemCounts,
    WorkflowItemResponse,
    WorkflowNodeResponse,
    WorkflowRoleOption,
    WorkflowStepProgress,
    WorkflowTabCounts,
    WorkflowTaskListResponse,
    WorkflowTaskResponse,
)

WORKFLOW_CONFIG_PERMISSION = "workflow:config:manage"
MAX_INSTANCE_ITEMS = 1000


def _now() -> datetime:
    return datetime.now(UTC)


def _clean(text: str | None) -> str:
    return (text or "").strip()


@dataclass(frozen=True)
class WorkflowItemInput:
    target_type: str
    target_id: str
    snapshot: dict[str, Any] = field(default_factory=dict)


# ===========================================================================
# 流程定义
# ===========================================================================
class WorkflowDefinitionService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def find_definition(
        self, tenant_id: str, biz_type: str, *, lock: bool = False
    ) -> WorkflowDefinition | None:
        query = select(WorkflowDefinition).where(
            WorkflowDefinition.tenant_id == tenant_id,
            WorkflowDefinition.biz_type == biz_type,
            WorkflowDefinition.deleted_at.is_(None),
        )
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return self.db.scalar(query)

    def active_nodes(self, definition_id: str) -> list[WorkflowDefinitionNode]:
        return list(
            self.db.scalars(
                select(WorkflowDefinitionNode)
                .where(
                    WorkflowDefinitionNode.definition_id == definition_id,
                    WorkflowDefinitionNode.deleted_at.is_(None),
                )
                .order_by(WorkflowDefinitionNode.step_order)
            ).all()
        )

    def get_definition(self, tenant_id: str, biz_type: str) -> WorkflowDefinitionResponse:
        config = get_biz_type(biz_type)
        definition = self.find_definition(tenant_id, biz_type)
        if definition is None:
            raise not_found(
                "WORKFLOW_DEFINITION_MISSING",
                f"本租户尚未初始化「{config.name}」审批流，请保存一次配置",
            )
        return self._to_response(definition, config)

    def update_definition(
        self,
        tenant_id: str,
        biz_type: str,
        data: UpdateWorkflowDefinitionRequest,
        subject: CurrentSubject,
    ) -> WorkflowDefinitionResponse:
        config = get_biz_type(biz_type)
        if data.enabled and not data.nodes:
            raise bad_request("WORKFLOW_NODES_REQUIRED", "启用审批流时至少需要 1 个审核节点")
        names = [_clean(node.name) for node in data.nodes]
        if any(not name for name in names):
            raise bad_request("WORKFLOW_NODE_NAME_REQUIRED", "审核节点名称不能为空")
        for node in data.nodes:
            access.validate_reviewer_role(
                self.db, tenant_id, node.approver_role_id, config.review_permission
            )

        # 锁定定义行，避免并发保存丢失版本号或撞上节点唯一约束
        definition = self.find_definition(tenant_id, biz_type, lock=True)
        created = definition is None
        if definition is None:
            definition = WorkflowDefinition(
                id=str(uuid4()),
                tenant_id=tenant_id,
                biz_type=biz_type,
                name=config.name,
                enabled=data.enabled,
                created_by=subject.identity_user_id,
                updated_by=subject.identity_user_id,
            )
            self.db.add(definition)
        else:
            definition.enabled = data.enabled
            definition.version += 1
            definition.updated_by = subject.identity_user_id
            now = _now()
            for node in self.active_nodes(definition.id):
                node.deleted_at = now
                node.updated_by = subject.identity_user_id
        if created:
            try:
                with self.db.begin_nested():
                    self.db.flush()
            except IntegrityError as error:
                raise conflict(
                    "WORKFLOW_DEFINITION_CONFLICT", "审批流配置已被他人同时保存，请刷新后重试"
                ) from error
        else:
            self.db.flush()
        for index, (node, name) in enumerate(zip(data.nodes, names, strict=True), start=1):
            self.db.add(
                WorkflowDefinitionNode(
                    id=str(uuid4()),
                    tenant_id=tenant_id,
                    definition_id=definition.id,
                    step_order=index,
                    name=name,
                    approver_role_id=node.approver_role_id,
                    created_by=subject.identity_user_id,
                    updated_by=subject.identity_user_id,
                )
            )
        self.db.flush()
        return self._to_response(definition, config)

    def _to_response(
        self, definition: WorkflowDefinition, config: BizTypeConfig
    ) -> WorkflowDefinitionResponse:
        tenant_id = definition.tenant_id
        roles = access.tenant_roles(self.db, tenant_id)
        role_names = {role.id: role.name for role in roles}
        counts = access.role_member_counts(self.db, tenant_id, [role.id for role in roles])
        options = []
        for role in roles:
            has_permission = access.role_has_permission(
                self.db, role, tenant_id, config.review_permission
            )
            supplier = access.is_supplier_role(role)
            member_count = counts.get(role.id, 0)
            options.append(
                WorkflowRoleOption(
                    id=role.id,
                    code=role.code,
                    name=role.name,
                    is_system=role.is_system,
                    member_count=member_count,
                    has_review_permission=has_permission,
                    is_supplier_role=supplier,
                    eligible=has_permission and not supplier and member_count >= 1,
                )
            )
        in_flight = self.db.scalar(
            select(func.count(WorkflowInstance.id)).where(
                WorkflowInstance.tenant_id == tenant_id,
                WorkflowInstance.biz_type == definition.biz_type,
                WorkflowInstance.status == "pending",
                WorkflowInstance.deleted_at.is_(None),
            )
        )
        return WorkflowDefinitionResponse(
            id=definition.id,
            biz_type=definition.biz_type,
            name=definition.name,
            description=definition.description,
            version=definition.version,
            enabled=definition.enabled,
            nodes=[
                WorkflowNodeResponse(
                    step_order=node.step_order,
                    name=node.name,
                    approver_role_id=node.approver_role_id,
                    approver_role_name=role_names.get(node.approver_role_id),
                )
                for node in self.active_nodes(definition.id)
            ],
            available_roles=options,
            in_flight_count=int(in_flight or 0),
            updated_at=definition.updated_at,
        )


# ===========================================================================
# 实例流转
# ===========================================================================
@dataclass
class _Reviewer:
    subject: CurrentSubject
    user: IdentityUser | None
    roles: list[Role]

    @property
    def name(self) -> str:
        return access.display_name(self.user)


class WorkflowExecutionService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.definitions = WorkflowDefinitionService(db)

    # -- 提交 ---------------------------------------------------------------
    def start_instance(
        self,
        *,
        tenant_id: str,
        biz_type: str,
        target_type: str,
        target_id: str,
        title: str,
        items: list[WorkflowItemInput],
        applicant_id: str,
        action: str = "submit",
        summary: dict[str, Any] | None = None,
    ) -> WorkflowInstance:
        """由业务域在同一事务内调用，创建审批实例；显式停用流程时自动免审通过。"""
        get_biz_type(biz_type)
        handler = get_handler(biz_type)
        if action not in ("submit", "resubmit"):
            raise bad_request("WORKFLOW_ACTION_INVALID", "提交动作只能是 submit 或 resubmit")
        if not items:
            raise bad_request("WORKFLOW_ITEMS_REQUIRED", "提交审核至少需要 1 个审核对象")
        if len(items) > MAX_INSTANCE_ITEMS:
            raise bad_request(
                "WORKFLOW_TOO_MANY_ITEMS", f"单次提交审核最多 {MAX_INSTANCE_ITEMS} 个审核对象"
            )
        keys = [(item.target_type, item.target_id) for item in items]
        if len(set(keys)) != len(keys):
            raise bad_request("WORKFLOW_DUPLICATE_ITEMS", "提交审核的对象不能重复")

        definition = self.definitions.find_definition(tenant_id, biz_type)
        if definition is None:
            # Fail-Closed：流程定义缺失绝不静默跳过审核
            raise unavailable(
                "WORKFLOW_DEFINITION_MISSING",
                "审批流尚未初始化，请联系企业管理员在「审批流配置」中保存一次配置",
            )
        nodes = self.definitions.active_nodes(definition.id) if definition.enabled else []
        if definition.enabled and not nodes:
            raise unavailable(
                "WORKFLOW_DEFINITION_INVALID", "审批流已启用但没有审核节点，请联系企业管理员"
            )

        applicant = self.db.get(IdentityUser, applicant_id)
        now = _now()
        instance = WorkflowInstance(
            id=str(uuid4()),
            tenant_id=tenant_id,
            definition_id=definition.id,
            definition_version=definition.version,
            biz_type=biz_type,
            target_type=target_type,
            target_id=target_id,
            title=_clean(title)[:255] or "未命名审批",
            status="pending",
            current_step_order=1 if nodes else 0,
            total_steps=len(nodes),
            applicant_id=applicant_id,
            submitted_at=now,
            payload_snapshot_json={
                "nodes": [
                    {
                        "step_order": node.step_order,
                        "name": node.name,
                        "approver_role_id": node.approver_role_id,
                    }
                    for node in nodes
                ],
                "summary": summary or {},
            },
            created_by=applicant_id,
            updated_by=applicant_id,
        )
        self.db.add(instance)
        instance_items = [
            WorkflowInstanceItem(
                id=str(uuid4()),
                tenant_id=tenant_id,
                instance_id=instance.id,
                target_type=item.target_type,
                target_id=item.target_id,
                item_status="pending",
                snapshot_json=item.snapshot,
                created_by=applicant_id,
                updated_by=applicant_id,
            )
            for item in items
        ]
        try:
            with self.db.begin_nested():
                self.db.add_all(instance_items)
                self.db.flush()
        except IntegrityError as error:
            raise conflict(
                "WORKFLOW_TARGET_ALREADY_IN_REVIEW",
                "部分审核对象已在其他审批单中审核，请刷新后重试",
            ) from error

        self._record(instance, action, applicant_id, access.display_name(applicant))
        if not nodes:
            # 管理员显式停用审批流：自动免审
            self._record(instance, "auto_approve", applicant_id, access.display_name(applicant))
            self._finalize(instance, handler, instance_items, applicant_id, step_order=0)
            return instance

        first = nodes[0]
        self._create_task(instance, first.step_order, first.name, first.approver_role_id)
        self.db.flush()
        return instance

    # -- 审批 ---------------------------------------------------------------
    def approve_task(
        self,
        tenant_id: str,
        task_id: str,
        subject: CurrentSubject,
        *,
        comment: str | None = None,
        rejected_items: list[tuple[str, str]] | None = None,
    ) -> WorkflowInstance:
        instance, task = self._lock_for_task(tenant_id, task_id)
        config = get_biz_type(instance.biz_type)
        handler = get_handler(instance.biz_type)
        reviewer = self._authorize_review(tenant_id, subject, task, config)

        pending = self._items(instance.id, "pending")
        by_target = {item.target_id: item for item in pending}
        rejections: dict[str, str] = {}
        for target_id, reason in rejected_items or []:
            if target_id in rejections:
                raise bad_request("WORKFLOW_DUPLICATE_ITEMS", "驳回明细不能重复")
            if target_id not in by_target:
                raise bad_request("WORKFLOW_ITEM_NOT_IN_REVIEW", "驳回的对象不在本批次待审明细中")
            if not _clean(reason):
                raise bad_request("REJECT_REASON_REQUIRED", "驳回的每个对象都必须填写原因")
            rejections[target_id] = _clean(reason)
        if pending and len(rejections) == len(pending):
            raise bad_request("ALL_ITEMS_REJECTED_USE_REJECT", "全部明细都被驳回时请使用整批驳回")

        now = _now()
        if rejections:
            rejected = [by_target[target_id] for target_id in rejections]
            for item in rejected:
                self._close_item(
                    item,
                    "rejected",
                    subject.identity_user_id,
                    task.step_order,
                    now,
                    reason=rejections[item.target_id],
                )
            handler.on_items_rejected(self.db, instance, rejected)

        self._close_task(task, "approved", subject.identity_user_id, now, comment)
        self._record(
            instance,
            "approve",
            subject.identity_user_id,
            reviewer.name,
            task=task,
            comment=_clean(comment) or None,
        )
        remaining = [item for item in pending if item.target_id not in rejections]
        nodes = instance.payload_snapshot_json.get("nodes", [])
        if task.step_order < instance.total_steps:
            following = nodes[task.step_order]
            instance.current_step_order = following["step_order"]
            instance.updated_by = subject.identity_user_id
            self._create_task(
                instance, following["step_order"], following["name"], following["approver_role_id"]
            )
        else:
            self._finalize(
                instance, handler, remaining, subject.identity_user_id, step_order=task.step_order
            )
        self.db.flush()
        return instance

    def reject_task(
        self, tenant_id: str, task_id: str, subject: CurrentSubject, *, comment: str
    ) -> WorkflowInstance:
        reason = _clean(comment)
        if not reason:
            raise bad_request("REJECT_REASON_REQUIRED", "整批驳回必须填写驳回原因")
        instance, task = self._lock_for_task(tenant_id, task_id)
        config = get_biz_type(instance.biz_type)
        handler = get_handler(instance.biz_type)
        reviewer = self._authorize_review(tenant_id, subject, task, config)

        now = _now()
        pending = self._items(instance.id, "pending")
        for item in pending:
            self._close_item(
                item, "rejected", subject.identity_user_id, task.step_order, now, reason=reason
            )
        if pending:
            handler.on_items_rejected(self.db, instance, pending)
        self._close_task(task, "rejected", subject.identity_user_id, now, reason)
        self._record(
            instance, "reject", subject.identity_user_id, reviewer.name, task=task, comment=reason
        )
        self._complete(instance, "rejected", subject.identity_user_id, now, reject_reason=reason)
        self.db.flush()
        return instance

    def withdraw_instance(
        self,
        tenant_id: str,
        instance_id: str,
        subject: CurrentSubject,
        *,
        comment: str | None = None,
    ) -> WorkflowInstance:
        instance = self._lock_instance(tenant_id, instance_id)
        if instance.status != "pending":
            raise conflict("WORKFLOW_INSTANCE_NOT_PENDING", "审批单已结束，不能撤回")
        is_admin = WORKFLOW_CONFIG_PERMISSION in subject.permissions
        if instance.applicant_id != subject.identity_user_id and not is_admin:
            raise forbidden("WORKFLOW_WITHDRAW_FORBIDDEN", "只有发起人或企业管理员可以撤回审批单")
        handler = get_handler(instance.biz_type)

        now = _now()
        pending = self._items(instance.id, "pending")
        for item in pending:
            self._close_item(item, "withdrawn", subject.identity_user_id, None, now)
        if pending:
            handler.on_batch_withdrawn(self.db, instance, pending)
        for task in self._tasks(instance.id, "pending"):
            self._close_task(task, "cancelled", None, now, None)
        user = self.db.get(IdentityUser, subject.identity_user_id)
        self._record(
            instance,
            "withdraw",
            subject.identity_user_id,
            access.display_name(user),
            comment=_clean(comment) or None,
        )
        self._complete(instance, "withdrawn", subject.identity_user_id, now)
        self.db.flush()
        return instance

    def reassign_task(
        self,
        tenant_id: str,
        task_id: str,
        subject: CurrentSubject,
        *,
        assignee_role_id: str,
        comment: str,
    ) -> WorkflowInstance:
        reason = _clean(comment)
        if not reason:
            raise bad_request("REASSIGN_REASON_REQUIRED", "转交必须填写原因")
        instance, task = self._lock_for_task(tenant_id, task_id)
        config = get_biz_type(instance.biz_type)
        if task.assignee_role_id == assignee_role_id:
            raise bad_request("REASSIGN_SAME_ROLE", "转交目标与当前审核角色相同")
        target = access.validate_reviewer_role(
            self.db, tenant_id, assignee_role_id, config.review_permission
        )
        previous = self.db.get(Role, task.assignee_role_id)
        task.assignee_role_id = target.id
        task.updated_by = subject.identity_user_id
        user = self.db.get(IdentityUser, subject.identity_user_id)
        self._record(
            instance,
            "reassign",
            subject.identity_user_id,
            access.display_name(user),
            task=task,
            role_name="、".join(
                role.name for role in access.membership_roles(self.db, subject.membership_id)
            )
            or None,
            comment=f"{previous.name if previous else '原角色'} → {target.name}：{reason}",
        )
        self.db.flush()
        return instance

    def batch_action(
        self,
        tenant_id: str,
        subject: CurrentSubject,
        *,
        task_ids: list[str],
        action: str,
        comment: str | None,
    ) -> BatchTaskActionResponse:
        unique_ids = list(dict.fromkeys(task_ids))[:MAX_BATCH_ACTION_TASKS]
        tasks = {
            task.id: task
            for task in self.db.scalars(
                select(WorkflowTask).where(
                    WorkflowTask.id.in_(unique_ids),
                    WorkflowTask.tenant_id == tenant_id,
                    WorkflowTask.deleted_at.is_(None),
                )
            ).all()
        }
        failed = [
            BatchTaskActionFailure(
                task_id=task_id, code="WORKFLOW_TASK_NOT_FOUND", message="待办不存在"
            )
            for task_id in unique_ids
            if task_id not in tasks
        ]
        # 按 instance_id 升序逐一加锁，避免并发批量操作互相死锁
        ordered = sorted(tasks.values(), key=lambda task: (task.instance_id, task.id))
        succeeded: list[str] = []
        for task in ordered:
            try:
                with self.db.begin_nested():
                    if action == "approve":
                        self.approve_task(tenant_id, task.id, subject, comment=comment)
                    else:
                        self.reject_task(tenant_id, task.id, subject, comment=comment or "")
                succeeded.append(task.id)
            except WorkflowError as error:
                failed.append(
                    BatchTaskActionFailure(task_id=task.id, code=error.code, message=str(error))
                )
        return BatchTaskActionResponse(succeeded=succeeded, failed=failed)

    # -- 内部工具 -----------------------------------------------------------
    def _lock_instance(self, tenant_id: str, instance_id: str) -> WorkflowInstance:
        instance = self.db.scalar(
            select(WorkflowInstance)
            .where(
                WorkflowInstance.id == instance_id,
                WorkflowInstance.tenant_id == tenant_id,
                WorkflowInstance.deleted_at.is_(None),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if instance is None:
            raise not_found("WORKFLOW_INSTANCE_NOT_FOUND", "审批单不存在")
        return instance

    def _lock_for_task(self, tenant_id: str, task_id: str) -> tuple[WorkflowInstance, WorkflowTask]:
        instance_id = self.db.scalar(
            select(WorkflowTask.instance_id).where(
                WorkflowTask.id == task_id,
                WorkflowTask.tenant_id == tenant_id,
                WorkflowTask.deleted_at.is_(None),
            )
        )
        if instance_id is None:
            raise not_found("WORKFLOW_TASK_NOT_FOUND", "待办不存在")
        instance = self._lock_instance(tenant_id, instance_id)
        task = self.db.scalar(
            select(WorkflowTask)
            .where(WorkflowTask.id == task_id)
            .execution_options(populate_existing=True)
        )
        if (
            task is None
            or instance.status != "pending"
            or task.status != "pending"
            or task.step_order != instance.current_step_order
        ):
            raise conflict("TASK_ALREADY_HANDLED", "该待办已被处理或审批单已结束，请刷新后重试")
        return instance, task

    def _authorize_review(
        self,
        tenant_id: str,
        subject: CurrentSubject,
        task: WorkflowTask,
        config: BizTypeConfig,
    ) -> _Reviewer:
        access.require_review_module(self.db, tenant_id, config.review_module)
        roles = access.membership_roles(self.db, subject.membership_id)
        if access.is_supplier_subject(self.db, tenant_id, subject.identity_user_id, roles):
            raise forbidden("SUPPLIER_CANNOT_APPROVE", "供应商账号不能参与审批")
        if config.review_permission not in subject.permissions:
            raise forbidden("PERMISSION_DENIED", f"缺少审核权限 {config.review_permission}")
        if task.assignee_role_id not in {role.id for role in roles}:
            raise forbidden("TASK_ROLE_FORBIDDEN", "当前节点不属于你所在的审核角色")
        return _Reviewer(
            subject=subject,
            user=self.db.get(IdentityUser, subject.identity_user_id),
            roles=roles,
        )

    def _items(self, instance_id: str, item_status: str) -> list[WorkflowInstanceItem]:
        return list(
            self.db.scalars(
                select(WorkflowInstanceItem)
                .where(
                    WorkflowInstanceItem.instance_id == instance_id,
                    WorkflowInstanceItem.item_status == item_status,
                    WorkflowInstanceItem.deleted_at.is_(None),
                )
                .order_by(WorkflowInstanceItem.created_at, WorkflowInstanceItem.id)
            ).all()
        )

    def _tasks(self, instance_id: str, task_status: str) -> list[WorkflowTask]:
        return list(
            self.db.scalars(
                select(WorkflowTask).where(
                    WorkflowTask.instance_id == instance_id,
                    WorkflowTask.status == task_status,
                    WorkflowTask.deleted_at.is_(None),
                )
            ).all()
        )

    def _create_task(
        self, instance: WorkflowInstance, step_order: int, node_name: str, role_id: str
    ) -> WorkflowTask:
        task = WorkflowTask(
            id=str(uuid4()),
            tenant_id=instance.tenant_id,
            instance_id=instance.id,
            step_order=step_order,
            node_name=node_name,
            assignee_role_id=role_id,
            status="pending",
        )
        self.db.add(task)
        return task

    def _close_item(
        self,
        item: WorkflowInstanceItem,
        item_status: str,
        actor_id: str | None,
        step_order: int | None,
        now: datetime,
        *,
        reason: str | None = None,
    ) -> None:
        item.item_status = item_status
        item.reject_reason = reason
        item.handled_step_order = step_order
        item.handled_by = actor_id
        item.handled_at = now
        item.updated_by = actor_id

    def _close_task(
        self,
        task: WorkflowTask,
        task_status: str,
        actor_id: str | None,
        now: datetime,
        comment: str | None,
    ) -> None:
        task.status = task_status
        task.handled_by = actor_id
        task.handled_at = now
        task.comment = _clean(comment) or None
        task.updated_by = actor_id

    def _complete(
        self,
        instance: WorkflowInstance,
        instance_status: str,
        actor_id: str,
        now: datetime,
        *,
        reject_reason: str | None = None,
    ) -> None:
        instance.status = instance_status
        instance.completed_at = now
        instance.updated_by = actor_id
        if reject_reason is not None:
            instance.reject_reason = reject_reason

    def _finalize(
        self,
        instance: WorkflowInstance,
        handler,
        remaining: list[WorkflowInstanceItem],
        actor_id: str,
        *,
        step_order: int,
    ) -> None:
        """终审：复检阻断项并自动单条驳回，其余明细通过，确定实例终态。"""
        now = _now()
        blockers = (
            handler.final_approval_blockers(self.db, instance, remaining) if remaining else {}
        )
        blocked = [item for item in remaining if item.target_id in blockers]
        approved = [item for item in remaining if item.target_id not in blockers]
        for item in blocked:
            self._close_item(
                item, "rejected", actor_id, step_order, now, reason=blockers[item.target_id]
            )
        if blocked:
            handler.on_items_rejected(self.db, instance, blocked)
        for item in approved:
            self._close_item(item, "approved", actor_id, step_order, now)
        if approved:
            handler.on_batch_approved(self.db, instance, approved)
        self.db.flush()

        has_rejected = self.db.scalar(
            select(
                exists().where(
                    WorkflowInstanceItem.instance_id == instance.id,
                    WorkflowInstanceItem.item_status == "rejected",
                    WorkflowInstanceItem.deleted_at.is_(None),
                )
            )
        )
        if not approved:
            self._complete(
                instance,
                "rejected",
                actor_id,
                now,
                reject_reason=blockers[blocked[0].target_id] if blocked else None,
            )
        elif has_rejected:
            self._complete(instance, "partially_approved", actor_id, now)
        else:
            self._complete(instance, "approved", actor_id, now)

    def _record(
        self,
        instance: WorkflowInstance,
        action: str,
        actor_id: str,
        actor_name: str,
        *,
        task: WorkflowTask | None = None,
        role_name: str | None = None,
        comment: str | None = None,
    ) -> None:
        if role_name is None and task is not None:
            role = self.db.get(Role, task.assignee_role_id)
            role_name = role.name if role else None
        self.db.add(
            WorkflowAction(
                id=str(uuid4()),
                tenant_id=instance.tenant_id,
                instance_id=instance.id,
                task_id=task.id if task else None,
                action=action,
                actor_id=actor_id,
                actor_name_snapshot=actor_name[:128],
                actor_role_snapshot=role_name[:128] if role_name else None,
                comment=comment,
                created_by=actor_id,
                updated_by=actor_id,
            )
        )
        # 同一事务内多条流水依次写入，保证时间轴顺序稳定
        self.db.flush()


# ===========================================================================
# 查询
# ===========================================================================
class WorkflowQueryService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def list_tasks(
        self,
        tenant_id: str,
        subject: CurrentSubject,
        *,
        biz_type: str,
        tab: str,
        keyword: str | None,
        page: int,
        page_size: int,
        filters: dict[str, str] | None = None,
    ) -> WorkflowTaskListResponse:
        config = get_biz_type(biz_type)
        access.require_review_module(self.db, tenant_id, config.review_module)
        if config.review_permission not in subject.permissions:
            raise forbidden("PERMISSION_DENIED", f"缺少审核权限 {config.review_permission}")
        roles = access.membership_roles(self.db, subject.membership_id)
        role_ids = [role.id for role in roles]
        supplier = access.is_supplier_subject(self.db, tenant_id, subject.identity_user_id, roles)

        base = [
            WorkflowInstance.tenant_id == tenant_id,
            WorkflowInstance.biz_type == biz_type,
            WorkflowInstance.deleted_at.is_(None),
        ]
        if _clean(keyword):
            base.append(WorkflowInstance.title.ilike(f"%{_clean(keyword)}%"))
        active_filters = {key: value for key, value in (filters or {}).items() if value}
        if active_filters:
            target_filter = optional_hook(biz_type, "target_filter")
            subquery = (
                target_filter(self.db, tenant_id, active_filters) if target_filter else None
            )
            if subquery is None:
                raise bad_request(
                    "WORKFLOW_FILTER_UNSUPPORTED", "该审批业务类型不支持按来源或供应商筛选"
                )
            base.append(WorkflowInstance.target_id.in_(subquery))
        pending_clause = exists().where(
            WorkflowTask.instance_id == WorkflowInstance.id,
            WorkflowTask.status == "pending",
            WorkflowTask.assignee_role_id.in_(role_ids or [""]),
            WorkflowTask.deleted_at.is_(None),
        )
        handled_clause = exists().where(
            WorkflowTask.instance_id == WorkflowInstance.id,
            WorkflowTask.handled_by == subject.identity_user_id,
            WorkflowTask.deleted_at.is_(None),
        )
        tab_filters = {
            "pending": [WorkflowInstance.status == "pending", pending_clause],
            "handled": [handled_clause],
            "all": [],
        }
        if supplier:
            tab_filters["pending"] = [WorkflowInstance.id.is_(None)]

        def count(filters) -> int:
            return int(
                self.db.scalar(select(func.count(WorkflowInstance.id)).where(*base, *filters)) or 0
            )

        tab_counts = WorkflowTabCounts(
            **{name: count(filters) for name, filters in tab_filters.items()}
        )
        instances = list(
            self.db.scalars(
                select(WorkflowInstance)
                .where(*base, *tab_filters[tab])
                .order_by(WorkflowInstance.submitted_at.desc(), WorkflowInstance.id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            ).all()
        )
        summaries = self._summaries(instances, subject, role_ids, can_review_any=not supplier)
        return WorkflowTaskListResponse(
            items=summaries,
            total=getattr(tab_counts, tab),
            page=page,
            page_size=page_size,
            tab_counts=tab_counts,
        )

    def list_in_flight(
        self,
        tenant_id: str,
        subject: CurrentSubject,
        *,
        biz_type: str,
        keyword: str | None,
        page: int,
        page_size: int,
    ) -> WorkflowInFlightListResponse:
        get_biz_type(biz_type)
        filters = [
            WorkflowInstance.tenant_id == tenant_id,
            WorkflowInstance.biz_type == biz_type,
            WorkflowInstance.status == "pending",
            WorkflowInstance.deleted_at.is_(None),
        ]
        if _clean(keyword):
            filters.append(WorkflowInstance.title.ilike(f"%{_clean(keyword)}%"))
        total = int(self.db.scalar(select(func.count(WorkflowInstance.id)).where(*filters)) or 0)
        instances = list(
            self.db.scalars(
                select(WorkflowInstance)
                .where(*filters)
                .order_by(WorkflowInstance.submitted_at, WorkflowInstance.id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            ).all()
        )
        return WorkflowInFlightListResponse(
            items=self._summaries(instances, subject, [], can_review_any=False),
            total=total,
            page=page,
            page_size=page_size,
        )

    def get_instance(
        self,
        tenant_id: str,
        instance_id: str,
        subject: CurrentSubject,
        *,
        item_status: str | None = None,
        keyword: str | None = None,
    ) -> WorkflowInstanceDetail:
        instance = self.db.scalar(
            select(WorkflowInstance).where(
                WorkflowInstance.id == instance_id,
                WorkflowInstance.tenant_id == tenant_id,
                WorkflowInstance.deleted_at.is_(None),
            )
        )
        if instance is None:
            raise not_found("WORKFLOW_INSTANCE_NOT_FOUND", "审批单不存在")
        config = get_biz_type(instance.biz_type)
        can_view = (
            instance.applicant_id == subject.identity_user_id
            or config.review_permission in subject.permissions
            or WORKFLOW_CONFIG_PERMISSION in subject.permissions
        )
        if not can_view:
            business_view = optional_hook(instance.biz_type, "can_view")
            can_view = bool(business_view and business_view(self.db, instance, subject))
        if not can_view:
            raise forbidden("WORKFLOW_INSTANCE_ACCESS_DENIED", "无权查看该审批单")
        roles = access.membership_roles(self.db, subject.membership_id)
        supplier = access.is_supplier_subject(self.db, tenant_id, subject.identity_user_id, roles)
        summary = self._summaries(
            [instance], subject, [role.id for role in roles], can_review_any=not supplier
        )[0]

        tasks = list(
            self.db.scalars(
                select(WorkflowTask)
                .where(WorkflowTask.instance_id == instance.id, WorkflowTask.deleted_at.is_(None))
                .order_by(WorkflowTask.step_order, WorkflowTask.created_at)
            ).all()
        )
        actions = list(
            self.db.scalars(
                select(WorkflowAction)
                .where(
                    WorkflowAction.instance_id == instance.id,
                    WorkflowAction.deleted_at.is_(None),
                )
                .order_by(WorkflowAction.created_at, WorkflowAction.id)
            ).all()
        )
        item_query = select(WorkflowInstanceItem).where(
            WorkflowInstanceItem.instance_id == instance.id,
            WorkflowInstanceItem.deleted_at.is_(None),
        )
        if item_status:
            item_query = item_query.where(WorkflowInstanceItem.item_status == item_status)
        items = list(
            self.db.scalars(
                item_query.order_by(WorkflowInstanceItem.created_at, WorkflowInstanceItem.id)
            ).all()
        )
        needle = _clean(keyword).lower()
        if needle:
            items = [
                item
                for item in items
                if needle in item.target_id.lower()
                or any(
                    needle in str(value).lower() for value in (item.snapshot_json or {}).values()
                )
            ]

        enrich = optional_hook(instance.biz_type, "enrich_items")
        live: dict[str, dict] = enrich(self.db, instance, items) if enrich and items else {}

        role_names = self._role_names(
            {task.assignee_role_id for task in tasks}
            | {node["approver_role_id"] for node in instance.payload_snapshot_json.get("nodes", [])}
        )
        user_names = self._user_names(
            {task.handled_by for task in tasks if task.handled_by}
            | {item.handled_by for item in items if item.handled_by}
        )
        return WorkflowInstanceDetail(
            **summary.model_dump(),
            definition_version=instance.definition_version,
            steps=self._steps(instance, tasks, role_names),
            tasks=[
                WorkflowTaskResponse(
                    id=task.id,
                    step_order=task.step_order,
                    node_name=task.node_name,
                    assignee_role_id=task.assignee_role_id,
                    assignee_role_name=role_names.get(task.assignee_role_id),
                    status=task.status,
                    handled_by=task.handled_by,
                    handled_by_name=user_names.get(task.handled_by) if task.handled_by else None,
                    handled_at=task.handled_at,
                    comment=task.comment,
                )
                for task in tasks
            ],
            actions=[
                WorkflowActionResponse(
                    id=action.id,
                    action=action.action,
                    task_id=action.task_id,
                    actor_id=action.actor_id,
                    actor_name=action.actor_name_snapshot,
                    actor_role=action.actor_role_snapshot,
                    comment=action.comment,
                    created_at=action.created_at,
                )
                for action in actions
            ],
            items=[
                WorkflowItemResponse(
                    id=item.id,
                    target_type=item.target_type,
                    target_id=item.target_id,
                    item_status=item.item_status,
                    reject_reason=item.reject_reason,
                    handled_step_order=item.handled_step_order,
                    handled_by=item.handled_by,
                    handled_by_name=user_names.get(item.handled_by) if item.handled_by else None,
                    handled_at=item.handled_at,
                    snapshot={**(item.snapshot_json or {}), **live.get(item.target_id, {})},
                )
                for item in items
            ],
        )

    # -- 内部工具 -----------------------------------------------------------
    def _summaries(
        self,
        instances: list[WorkflowInstance],
        subject: CurrentSubject,
        role_ids: list[str],
        *,
        can_review_any: bool,
    ) -> list[WorkflowInstanceSummary]:
        if not instances:
            return []
        ids = [instance.id for instance in instances]
        counts: dict[str, WorkflowItemCounts] = defaultdict(WorkflowItemCounts)
        for instance_id, item_status, total in self.db.execute(
            select(
                WorkflowInstanceItem.instance_id,
                WorkflowInstanceItem.item_status,
                func.count(WorkflowInstanceItem.id),
            )
            .where(
                WorkflowInstanceItem.instance_id.in_(ids),
                WorkflowInstanceItem.deleted_at.is_(None),
            )
            .group_by(WorkflowInstanceItem.instance_id, WorkflowInstanceItem.item_status)
        ).all():
            bucket = counts[instance_id]
            setattr(bucket, item_status, getattr(bucket, item_status) + int(total))
            bucket.total += int(total)
        current_tasks = {
            task.instance_id: task
            for task in self.db.scalars(
                select(WorkflowTask).where(
                    WorkflowTask.instance_id.in_(ids),
                    WorkflowTask.status == "pending",
                    WorkflowTask.deleted_at.is_(None),
                )
            ).all()
        }
        role_names = self._role_names({task.assignee_role_id for task in current_tasks.values()})
        applicant_names = self._user_names({instance.applicant_id for instance in instances})
        is_admin = WORKFLOW_CONFIG_PERMISSION in subject.permissions
        review_permissions = {
            instance.biz_type: get_biz_type(instance.biz_type).review_permission
            for instance in instances
        }
        summaries = []
        for instance in instances:
            task = current_tasks.get(instance.id)
            can_review = (
                can_review_any
                and task is not None
                and task.assignee_role_id in role_ids
                and review_permissions[instance.biz_type] in subject.permissions
            )
            summaries.append(
                WorkflowInstanceSummary(
                    id=instance.id,
                    biz_type=instance.biz_type,
                    target_type=instance.target_type,
                    target_id=instance.target_id,
                    title=instance.title,
                    status=instance.status,
                    current_step_order=instance.current_step_order,
                    total_steps=instance.total_steps,
                    current_node_name=task.node_name if task else None,
                    current_task_id=task.id if task else None,
                    current_assignee_role_id=task.assignee_role_id if task else None,
                    current_assignee_role_name=role_names.get(task.assignee_role_id)
                    if task
                    else None,
                    applicant_id=instance.applicant_id,
                    applicant_name=applicant_names.get(instance.applicant_id),
                    submitted_at=instance.submitted_at,
                    completed_at=instance.completed_at,
                    reject_reason=instance.reject_reason,
                    counts=counts[instance.id],
                    can_review=can_review,
                    can_withdraw=instance.status == "pending"
                    and (instance.applicant_id == subject.identity_user_id or is_admin),
                    summary=(instance.payload_snapshot_json or {}).get("summary") or {},
                )
            )
        return summaries

    def _steps(
        self,
        instance: WorkflowInstance,
        tasks: list[WorkflowTask],
        role_names: dict[str, str],
    ) -> list[WorkflowStepProgress]:
        latest_role = {task.step_order: task.assignee_role_id for task in tasks}
        steps = []
        for node in instance.payload_snapshot_json.get("nodes", []):
            order = node["step_order"]
            if instance.status in ("approved", "partially_approved"):
                state = "done"
            elif instance.status == "pending":
                state = (
                    "done"
                    if order < instance.current_step_order
                    else "current"
                    if order == instance.current_step_order
                    else "upcoming"
                )
            elif instance.status == "rejected":
                state = "done" if order <= instance.current_step_order else "skipped"
            else:
                state = "done" if order < instance.current_step_order else "skipped"
            role_id = latest_role.get(order, node["approver_role_id"])
            steps.append(
                WorkflowStepProgress(
                    step_order=order,
                    name=node["name"],
                    approver_role_id=role_id,
                    approver_role_name=role_names.get(role_id),
                    state=state,
                )
            )
        return steps

    def _role_names(self, role_ids: set[str]) -> dict[str, str]:
        if not role_ids:
            return {}
        return {
            role.id: role.name
            for role in self.db.scalars(select(Role).where(Role.id.in_(role_ids))).all()
        }

    def _user_names(self, user_ids: set[str]) -> dict[str, str]:
        if not user_ids:
            return {}
        return {
            user.id: access.display_name(user)
            for user in self.db.scalars(
                select(IdentityUser).where(IdentityUser.id.in_(user_ids))
            ).all()
        }
