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
    WorkflowDefinitionNodeApprover,
    WorkflowInstance,
    WorkflowInstanceItem,
    WorkflowTask,
    WorkflowTaskAssignee,
)
from app.domains.workflow.schemas import (
    MAX_BATCH_ACTION_TASKS,
    BatchTaskActionFailure,
    BatchTaskActionResponse,
    CreateWorkflowDefinitionRequest,
    UpdateWorkflowDefinitionRequest,
    WorkflowActionResponse,
    WorkflowDefinitionListItem,
    WorkflowDefinitionListResponse,
    WorkflowDefinitionResponse,
    WorkflowInFlightListResponse,
    WorkflowInstanceDetail,
    WorkflowInstanceSummary,
    WorkflowItemCounts,
    WorkflowItemResponse,
    WorkflowNodeApprover,
    WorkflowNodeInput,
    WorkflowNodeResponse,
    WorkflowRoleOption,
    WorkflowScope,
    WorkflowScopeOption,
    WorkflowScopeOptionListResponse,
    WorkflowStepProgress,
    WorkflowTabCounts,
    WorkflowTaskListResponse,
    WorkflowTaskResponse,
    WorkflowUserOption,
)

WORKFLOW_CONFIG_PERMISSION = "workflow:config:manage"
SCOPE_BRAND_PARTY = "brand_party"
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
@dataclass
class _NodeView:
    node: WorkflowDefinitionNode
    role_name: str | None
    approvers: list[WorkflowNodeApprover]
    role_issue: str | None


class WorkflowDefinitionService:
    """默认流程（``scope_id`` 为空）+ 按适用范围匹配的独立流程。"""

    def __init__(self, db: Session) -> None:
        self.db = db

    # -- 查找 ---------------------------------------------------------------
    def _query(self, tenant_id: str, biz_type: str):
        return select(WorkflowDefinition).where(
            WorkflowDefinition.tenant_id == tenant_id,
            WorkflowDefinition.biz_type == biz_type,
            WorkflowDefinition.deleted_at.is_(None),
        )

    def find_default(
        self, tenant_id: str, biz_type: str, *, lock: bool = False
    ) -> WorkflowDefinition | None:
        query = self._query(tenant_id, biz_type).where(WorkflowDefinition.scope_id.is_(None))
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return self.db.scalar(query)

    def find_scoped(
        self, tenant_id: str, biz_type: str, scope_type: str, scope_id: str
    ) -> WorkflowDefinition | None:
        return self.db.scalar(
            self._query(tenant_id, biz_type).where(
                WorkflowDefinition.scope_type == scope_type,
                WorkflowDefinition.scope_id == scope_id,
            )
        )

    def find_by_id(
        self, tenant_id: str, definition_id: str, *, lock: bool = False
    ) -> WorkflowDefinition:
        query = select(WorkflowDefinition).where(
            WorkflowDefinition.id == definition_id,
            WorkflowDefinition.tenant_id == tenant_id,
            WorkflowDefinition.deleted_at.is_(None),
        )
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        definition = self.db.scalar(query)
        if definition is None:
            raise not_found("WORKFLOW_DEFINITION_NOT_FOUND", "审批流程不存在或已删除")
        return definition

    def match_definition(
        self, tenant_id: str, biz_type: str, scope: tuple[str, str] | None
    ) -> tuple[WorkflowDefinition | None, WorkflowDefinition | None]:
        """返回 ``(默认流程, 本次适用流程)``：适用对象有生效的独立流程时用独立流程。"""
        default = self.find_default(tenant_id, biz_type)
        if default is None:
            return None, None
        if scope and scope[1]:
            scoped = self.find_scoped(tenant_id, biz_type, scope[0], scope[1])
            if scoped is not None and self._scope_active(tenant_id, biz_type, *scope):
                return default, scoped
        return default, default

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

    def node_approver_ids(self, node_ids: list[str]) -> dict[str, list[str]]:
        if not node_ids:
            return {}
        approvers: dict[str, list[str]] = defaultdict(list)
        for node_id, user_id in self.db.execute(
            select(
                WorkflowDefinitionNodeApprover.node_id,
                WorkflowDefinitionNodeApprover.identity_user_id,
            )
            .where(
                WorkflowDefinitionNodeApprover.node_id.in_(node_ids),
                WorkflowDefinitionNodeApprover.deleted_at.is_(None),
            )
            .order_by(WorkflowDefinitionNodeApprover.created_at, WorkflowDefinitionNodeApprover.id)
        ).all():
            approvers[str(node_id)].append(str(user_id))
        return approvers

    # -- 适用范围（由业务处理器的可选钩子提供） --------------------------------
    def _scope_active(self, tenant_id: str, biz_type: str, scope_type: str, scope_id: str) -> bool:
        hook = optional_hook(biz_type, "scope_is_active")
        return bool(hook and hook(self.db, tenant_id, scope_type, scope_id))

    def _scope_lookup(self, tenant_id: str, biz_type: str) -> dict[str, WorkflowScope]:
        hook = optional_hook(biz_type, "scope_options")
        if hook is None:
            return {}
        return {
            row["id"]: WorkflowScope(
                type=SCOPE_BRAND_PARTY, id=row["id"], name=row["name"], status=row["status"]
            )
            for row in hook(self.db, tenant_id, SCOPE_BRAND_PARTY)
        }

    @staticmethod
    def _scope_of(
        definition: WorkflowDefinition, lookup: dict[str, WorkflowScope]
    ) -> WorkflowScope | None:
        if definition.scope_id is None:
            return None
        return lookup.get(definition.scope_id) or WorkflowScope(
            type=SCOPE_BRAND_PARTY, id=definition.scope_id, name="（已删除）", status="inactive"
        )

    # -- 读取 ---------------------------------------------------------------
    def list_definitions(self, tenant_id: str, biz_type: str) -> WorkflowDefinitionListResponse:
        config = get_biz_type(biz_type)
        definitions = list(
            self.db.scalars(
                self._query(tenant_id, biz_type).order_by(
                    WorkflowDefinition.scope_id.is_not(None), WorkflowDefinition.created_at
                )
            ).all()
        )
        default = next((item for item in definitions if item.scope_id is None), None)
        if default is None:
            raise not_found(
                "WORKFLOW_DEFINITION_MISSING",
                f"本租户尚未初始化「{config.name}」审批流，请联系平台管理员",
            )
        lookup = self._scope_lookup(tenant_id, biz_type)
        views = self._node_views(tenant_id, config, definitions)
        in_flight = self._in_flight_counts([item.id for item in definitions])
        items = []
        for definition in definitions:
            scope = self._scope_of(definition, lookup)
            items.append(
                WorkflowDefinitionListItem(
                    id=definition.id,
                    scope=scope,
                    version=definition.version,
                    enabled=definition.enabled,
                    node_count=len(views.get(definition.id, [])),
                    in_flight_count=in_flight.get(definition.id, 0),
                    updated_at=definition.updated_at,
                    issues=self._issues(scope, views.get(definition.id, [])),
                )
            )
        # 独立流程按适用对象名称排序，默认流程固定在首位
        items[1:] = sorted(items[1:], key=lambda item: item.scope.name if item.scope else "")
        return WorkflowDefinitionListResponse(
            biz_type=biz_type, master_enabled=default.enabled, items=items
        )

    def get_definition(self, tenant_id: str, definition_id: str) -> WorkflowDefinitionResponse:
        definition = self.find_by_id(tenant_id, definition_id)
        return self._to_response(definition, get_biz_type(definition.biz_type))

    def scope_options(
        self, tenant_id: str, biz_type: str, scope_type: str
    ) -> WorkflowScopeOptionListResponse:
        get_biz_type(biz_type)
        self._require_scope_support(biz_type, scope_type)
        existing = set(
            self.db.scalars(
                select(WorkflowDefinition.scope_id).where(
                    WorkflowDefinition.tenant_id == tenant_id,
                    WorkflowDefinition.biz_type == biz_type,
                    WorkflowDefinition.scope_type == scope_type,
                    WorkflowDefinition.deleted_at.is_(None),
                )
            ).all()
        )
        return WorkflowScopeOptionListResponse(
            scope_type=SCOPE_BRAND_PARTY,
            items=[
                WorkflowScopeOption(
                    id=scope.id,
                    name=scope.name,
                    status=scope.status,
                    has_definition=scope.id in existing,
                )
                for scope in self._scope_lookup(tenant_id, biz_type).values()
            ],
        )

    # -- 写入 ---------------------------------------------------------------
    def create_definition(
        self, tenant_id: str, data: CreateWorkflowDefinitionRequest, subject: CurrentSubject
    ) -> WorkflowDefinitionResponse:
        config = get_biz_type(data.biz_type)
        self._require_scope_support(data.biz_type, data.scope_type)
        if self.find_default(tenant_id, data.biz_type) is None:
            raise not_found(
                "WORKFLOW_DEFINITION_MISSING",
                f"本租户尚未初始化「{config.name}」默认审批流，请联系平台管理员",
            )
        if not self._scope_active(tenant_id, data.biz_type, data.scope_type, data.scope_id):
            raise bad_request("WORKFLOW_SCOPE_INVALID", "所选供应商不存在或已停用")
        if self.find_scoped(tenant_id, data.biz_type, data.scope_type, data.scope_id):
            raise conflict("WORKFLOW_SCOPE_DUPLICATE", "该供应商已有独立审批流程")
        nodes = self._validate_nodes(tenant_id, config, data.nodes)
        definition = WorkflowDefinition(
            id=str(uuid4()),
            tenant_id=tenant_id,
            biz_type=data.biz_type,
            name=config.name,
            enabled=True,
            scope_type=data.scope_type,
            scope_id=data.scope_id,
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        try:
            with self.db.begin_nested():
                self.db.add(definition)
                self.db.flush()
        except IntegrityError as error:
            raise conflict("WORKFLOW_SCOPE_DUPLICATE", "该供应商已有独立审批流程") from error
        self._write_nodes(definition, nodes, subject)
        return self._to_response(definition, config)

    def update_definition(
        self,
        tenant_id: str,
        definition_id: str,
        data: UpdateWorkflowDefinitionRequest,
        subject: CurrentSubject,
    ) -> WorkflowDefinitionResponse:
        # 锁定定义行，避免并发保存丢失版本号或撞上节点唯一约束
        definition = self.find_by_id(tenant_id, definition_id, lock=True)
        config = get_biz_type(definition.biz_type)
        if definition.scope_id is not None:
            if data.enabled is False:
                raise bad_request(
                    "WORKFLOW_SCOPE_SWITCH_UNSUPPORTED",
                    "独立流程不能单独关闭；如需回到默认流程请删除该流程",
                )
            enabled = True
        else:
            enabled = definition.enabled if data.enabled is None else data.enabled
        if enabled and not data.nodes:
            raise bad_request("WORKFLOW_NODES_REQUIRED", "启用审批流时至少需要 1 个审核节点")
        nodes = self._validate_nodes(tenant_id, config, data.nodes)

        definition.enabled = enabled
        definition.version += 1
        definition.updated_by = subject.identity_user_id
        self._delete_nodes(definition, subject)
        self.db.flush()
        self._write_nodes(definition, nodes, subject)
        return self._to_response(definition, config)

    def delete_definition(
        self, tenant_id: str, definition_id: str, subject: CurrentSubject
    ) -> WorkflowDefinitionListResponse:
        definition = self.find_by_id(tenant_id, definition_id, lock=True)
        if definition.scope_id is None:
            raise bad_request("WORKFLOW_DEFAULT_UNDELETABLE", "默认审批流程不能删除")
        # 软删除：在途实例仍引用该定义并按快照继续流转
        self._delete_nodes(definition, subject)
        definition.deleted_at = _now()
        definition.updated_by = subject.identity_user_id
        self.db.flush()
        return self.list_definitions(tenant_id, definition.biz_type)

    # -- 内部工具 -----------------------------------------------------------
    def _require_scope_support(self, biz_type: str, scope_type: str) -> None:
        if scope_type != SCOPE_BRAND_PARTY or optional_hook(biz_type, "scope_options") is None:
            raise bad_request("WORKFLOW_SCOPE_UNSUPPORTED", "该审批业务不支持按此范围配置独立流程")

    def _validate_nodes(
        self, tenant_id: str, config: BizTypeConfig, nodes: list[WorkflowNodeInput]
    ) -> list[tuple[str, Role, list[str]]]:
        names = [_clean(node.name) for node in nodes]
        if any(not name for name in names):
            raise bad_request("WORKFLOW_NODE_NAME_REQUIRED", "审核节点名称不能为空")
        validated = []
        for node, name in zip(nodes, names, strict=True):
            role = access.validate_reviewer_role(
                self.db, tenant_id, node.approver_role_id, config.review_permission
            )
            users = access.validate_approvers(self.db, tenant_id, role, node.approver_user_ids)
            validated.append((name, role, users))
        return validated

    def _delete_nodes(self, definition: WorkflowDefinition, subject: CurrentSubject) -> None:
        now = _now()
        nodes = self.active_nodes(definition.id)
        for node in nodes:
            node.deleted_at = now
            node.updated_by = subject.identity_user_id
        if nodes:
            for approver in self.db.scalars(
                select(WorkflowDefinitionNodeApprover).where(
                    WorkflowDefinitionNodeApprover.node_id.in_([node.id for node in nodes]),
                    WorkflowDefinitionNodeApprover.deleted_at.is_(None),
                )
            ).all():
                approver.deleted_at = now
                approver.updated_by = subject.identity_user_id

    def _write_nodes(
        self,
        definition: WorkflowDefinition,
        nodes: list[tuple[str, Role, list[str]]],
        subject: CurrentSubject,
    ) -> None:
        for index, (name, role, user_ids) in enumerate(nodes, start=1):
            node = WorkflowDefinitionNode(
                id=str(uuid4()),
                tenant_id=definition.tenant_id,
                definition_id=definition.id,
                step_order=index,
                name=name,
                approver_role_id=role.id,
                created_by=subject.identity_user_id,
                updated_by=subject.identity_user_id,
            )
            self.db.add(node)
            for user_id in user_ids:
                self.db.add(
                    WorkflowDefinitionNodeApprover(
                        id=str(uuid4()),
                        tenant_id=definition.tenant_id,
                        node_id=node.id,
                        identity_user_id=user_id,
                        created_by=subject.identity_user_id,
                        updated_by=subject.identity_user_id,
                    )
                )
        self.db.flush()

    def _in_flight_counts(self, definition_ids: list[str]) -> dict[str, int]:
        if not definition_ids:
            return {}
        rows = self.db.execute(
            select(WorkflowInstance.definition_id, func.count(WorkflowInstance.id))
            .where(
                WorkflowInstance.definition_id.in_(definition_ids),
                WorkflowInstance.status == "pending",
                WorkflowInstance.deleted_at.is_(None),
            )
            .group_by(WorkflowInstance.definition_id)
        ).all()
        return {str(definition_id): int(count) for definition_id, count in rows}

    def _role_issue(self, tenant_id: str, role_id: str, config: BizTypeConfig) -> str | None:
        try:
            access.validate_reviewer_role(self.db, tenant_id, role_id, config.review_permission)
        except WorkflowError as error:
            return str(error)
        return None

    def _node_views(
        self, tenant_id: str, config: BizTypeConfig, definitions: list[WorkflowDefinition]
    ) -> dict[str, list[_NodeView]]:
        nodes = list(
            self.db.scalars(
                select(WorkflowDefinitionNode)
                .where(
                    WorkflowDefinitionNode.definition_id.in_([item.id for item in definitions]),
                    WorkflowDefinitionNode.deleted_at.is_(None),
                )
                .order_by(WorkflowDefinitionNode.step_order)
            ).all()
        )
        role_ids = {node.approver_role_id for node in nodes}
        role_names = {
            role.id: role.name
            for role in self.db.scalars(select(Role).where(Role.id.in_(role_ids))).all()
        }
        role_issues = {
            role_id: self._role_issue(tenant_id, role_id, config) for role_id in role_ids
        }
        members = access.role_members(self.db, tenant_id, role_ids)
        approver_ids = self.node_approver_ids([node.id for node in nodes])
        user_names = _user_names(self.db, {uid for ids in approver_ids.values() for uid in ids})
        views: dict[str, list[_NodeView]] = defaultdict(list)
        for node in nodes:
            eligible = {user_id for user_id, _ in members.get(node.approver_role_id, [])}
            views[node.definition_id].append(
                _NodeView(
                    node=node,
                    role_name=role_names.get(node.approver_role_id),
                    approvers=[
                        WorkflowNodeApprover(
                            id=user_id,
                            name=user_names.get(user_id, "未知用户"),
                            valid=user_id in eligible,
                        )
                        for user_id in approver_ids.get(node.id, [])
                    ],
                    role_issue=role_issues.get(node.approver_role_id),
                )
            )
        return views

    @staticmethod
    def _issues(scope: WorkflowScope | None, views: list[_NodeView]) -> list[str]:
        issues = []
        if scope is not None and scope.status != "active":
            issues.append("适用对象已停用或已删除，该流程暂不参与匹配")
        for view in views:
            prefix = f"第 {view.node.step_order} 级"
            if view.role_issue:
                issues.append(f"{prefix}：{view.role_issue}")
            invalid = [item for item in view.approvers if not item.valid]
            if invalid and len(invalid) == len(view.approvers):
                issues.append(f"{prefix}：指定人员已全部失效，当前由整个角色审批")
            elif invalid:
                issues.append(f"{prefix}：{len(invalid)} 名指定人员已失效")
        return issues

    def _to_response(
        self, definition: WorkflowDefinition, config: BizTypeConfig
    ) -> WorkflowDefinitionResponse:
        tenant_id = definition.tenant_id
        roles = access.tenant_roles(self.db, tenant_id)
        members = access.role_members(self.db, tenant_id, [role.id for role in roles])
        options = []
        for role in roles:
            has_permission = access.role_has_permission(
                self.db, role, tenant_id, config.review_permission
            )
            supplier = access.is_supplier_role(role)
            role_members = members.get(role.id, [])
            options.append(
                WorkflowRoleOption(
                    id=role.id,
                    code=role.code,
                    name=role.name,
                    is_system=role.is_system,
                    member_count=len(role_members),
                    has_review_permission=has_permission,
                    is_supplier_role=supplier,
                    eligible=has_permission and not supplier and len(role_members) >= 1,
                    members=[
                        WorkflowUserOption(id=user_id, name=name) for user_id, name in role_members
                    ]
                    if has_permission and not supplier
                    else [],
                )
            )
        default = (
            definition
            if definition.scope_id is None
            else self.find_default(tenant_id, definition.biz_type)
        )
        lookup = self._scope_lookup(tenant_id, definition.biz_type) if definition.scope_id else {}
        return WorkflowDefinitionResponse(
            id=definition.id,
            biz_type=definition.biz_type,
            name=definition.name,
            description=definition.description,
            version=definition.version,
            enabled=definition.enabled,
            master_enabled=bool(default and default.enabled),
            scope=self._scope_of(definition, lookup),
            nodes=[
                WorkflowNodeResponse(
                    step_order=view.node.step_order,
                    name=view.node.name,
                    approver_role_id=view.node.approver_role_id,
                    approver_role_name=view.role_name,
                    approver_users=view.approvers,
                )
                for view in self._node_views(tenant_id, config, [definition]).get(definition.id, [])
            ],
            available_roles=options,
            in_flight_count=self._in_flight_counts([definition.id]).get(definition.id, 0),
            updated_at=definition.updated_at,
        )


def _assignee_label(side: dict[str, Any]) -> str:
    role = side.get("role_name") or "原角色"
    names = side.get("user_names") or []
    if not names:
        return role
    shown = "、".join(names[:3])
    return f"{role}（指定 {shown}{f' 等 {len(names)} 人' if len(names) > 3 else ''}）"


def _user_names(db: Session, user_ids: set[str]) -> dict[str, str]:
    if not user_ids:
        return {}
    return {
        user.id: access.display_name(user)
        for user in db.scalars(select(IdentityUser).where(IdentityUser.id.in_(user_ids))).all()
    }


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
        scope: tuple[str, str] | None = None,
    ) -> WorkflowInstance:
        """由业务域在同一事务内调用，创建审批实例；显式停用流程时自动免审通过。

        ``scope`` 为提交方的适用范围（如 ``("brand_party", 供应商 ID)``）：存在生效的独立
        流程时按独立流程审核，否则按默认流程；默认流程的开关是免审总开关。
        """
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

        default, matched = self.definitions.match_definition(tenant_id, biz_type, scope)
        if default is None or matched is None:
            # Fail-Closed：流程定义缺失绝不静默跳过审核
            raise unavailable(
                "WORKFLOW_DEFINITION_MISSING",
                "审批流尚未初始化，请联系企业管理员在「审批流配置」中保存一次配置",
            )
        # 总开关关闭时一律按默认流程自动免审，独立流程配置保留但不生效
        definition = matched if default.enabled else default
        nodes = self.definitions.active_nodes(definition.id) if default.enabled else []
        if default.enabled and not nodes:
            raise unavailable(
                "WORKFLOW_DEFINITION_INVALID", "审批流已启用但没有审核节点，请联系企业管理员"
            )
        approver_ids = self.definitions.node_approver_ids([node.id for node in nodes])
        approver_names = _user_names(
            self.db, {user_id for ids in approver_ids.values() for user_id in ids}
        )
        scope_snapshot = None
        if definition.scope_id is not None:
            matched_scope = self.definitions._scope_of(
                definition, self.definitions._scope_lookup(tenant_id, biz_type)
            )
            scope_snapshot = matched_scope.model_dump() if matched_scope else None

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
                        "approver_user_ids": approver_ids.get(node.id, []),
                        "approver_user_names": [
                            approver_names.get(user_id, "未知用户")
                            for user_id in approver_ids.get(node.id, [])
                        ],
                    }
                    for node in nodes
                ],
                "scope": scope_snapshot,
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
        self._create_task(
            instance,
            first.step_order,
            first.name,
            first.approver_role_id,
            approver_ids.get(first.id, []),
        )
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
                instance,
                following["step_order"],
                following["name"],
                following["approver_role_id"],
                following.get("approver_user_ids") or [],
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
        assignee_user_ids: list[str] | None = None,
    ) -> WorkflowInstance:
        reason = _clean(comment)
        if not reason:
            raise bad_request("REASSIGN_REASON_REQUIRED", "转交必须填写原因")
        instance, task = self._lock_for_task(tenant_id, task_id)
        config = get_biz_type(instance.biz_type)
        target = access.validate_reviewer_role(
            self.db, tenant_id, assignee_role_id, config.review_permission
        )
        user_ids = access.validate_approvers(self.db, tenant_id, target, assignee_user_ids or [])
        current = list(
            self.db.scalars(
                select(WorkflowTaskAssignee).where(
                    WorkflowTaskAssignee.task_id == task.id,
                    WorkflowTaskAssignee.deleted_at.is_(None),
                )
            ).all()
        )
        current_ids = [row.identity_user_id for row in current]
        if task.assignee_role_id == target.id and set(current_ids) == set(user_ids):
            raise bad_request("REASSIGN_NO_CHANGE", "转交目标与当前审核角色和审批人相同")

        previous = self.db.get(Role, task.assignee_role_id)
        names = _user_names(self.db, set(current_ids) | set(user_ids))
        before = {
            "role_id": task.assignee_role_id,
            "role_name": previous.name if previous else None,
            "user_ids": current_ids,
            "user_names": [names.get(user_id, "未知用户") for user_id in current_ids],
        }
        after = {
            "role_id": target.id,
            "role_name": target.name,
            "user_ids": user_ids,
            "user_names": [names.get(user_id, "未知用户") for user_id in user_ids],
        }
        now = _now()
        for row in current:
            row.deleted_at = now
            row.updated_by = subject.identity_user_id
        self.db.flush()
        task.assignee_role_id = target.id
        task.updated_by = subject.identity_user_id
        self._add_assignees(task, user_ids, subject.identity_user_id)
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
            comment=f"{_assignee_label(before)} → {_assignee_label(after)}：{reason}",
            detail={"from": before, "to": after},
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
        if not access.tasks_open_to_user(self.db, tenant_id, [task.id], subject.identity_user_id):
            raise forbidden("WORKFLOW_TASK_NOT_ASSIGNED", "当前节点已指定其他审批人")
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
        self,
        instance: WorkflowInstance,
        step_order: int,
        node_name: str,
        role_id: str,
        user_ids: list[str],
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
        if user_ids:
            self.db.flush()
            self._add_assignees(task, user_ids, instance.updated_by)
        return task

    def _add_assignees(self, task: WorkflowTask, user_ids: list[str], actor_id: str | None) -> None:
        for user_id in dict.fromkeys(user_ids):
            self.db.add(
                WorkflowTaskAssignee(
                    id=str(uuid4()),
                    tenant_id=task.tenant_id,
                    task_id=task.id,
                    identity_user_id=user_id,
                    created_by=actor_id,
                    updated_by=actor_id,
                )
            )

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
        detail: dict[str, Any] | None = None,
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
                detail_json=detail,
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
            subquery = target_filter(self.db, tenant_id, active_filters) if target_filter else None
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
            access.task_open_to_user(tenant_id, subject.identity_user_id),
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
        assignees = access.task_assignee_states(self.db, tenant_id, tasks)
        user_names = self._user_names(
            {task.handled_by for task in tasks if task.handled_by}
            | {item.handled_by for item in items if item.handled_by}
        )
        return WorkflowInstanceDetail(
            **summary.model_dump(),
            definition_version=instance.definition_version,
            steps=self._steps(instance, tasks, role_names, assignees),
            tasks=[
                WorkflowTaskResponse(
                    id=task.id,
                    step_order=task.step_order,
                    node_name=task.node_name,
                    assignee_role_id=task.assignee_role_id,
                    assignee_role_name=role_names.get(task.assignee_role_id),
                    # 已结束的待办不再按当前成员关系推断失效，只区分是否指定过人员
                    assignee_mode=assignees[task.id][0]
                    if task.status == "pending"
                    else ("users" if assignees[task.id][1] else "role"),
                    assignee_user_names=assignees[task.id][1],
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
                    detail=action.detail_json,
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
        tenant_id = instances[0].tenant_id
        assignees = access.task_assignee_states(self.db, tenant_id, list(current_tasks.values()))
        open_task_ids = (
            access.tasks_open_to_user(
                self.db,
                tenant_id,
                [task.id for task in current_tasks.values() if task.assignee_role_id in role_ids],
                subject.identity_user_id,
            )
            if can_review_any
            else set()
        )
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
                and task.id in open_task_ids
                and review_permissions[instance.biz_type] in subject.permissions
            )
            mode, assignee_names = assignees.get(task.id, ("role", [])) if task else (None, [])
            scope = (instance.payload_snapshot_json or {}).get("scope") or {}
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
                    assignee_mode=mode,
                    current_assignee_user_names=assignee_names,
                    definition_scope_name=scope.get("name"),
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
        assignees: dict[str, tuple[str, list[str]]],
    ) -> list[WorkflowStepProgress]:
        # 已生成待办的节点以最新待办为准（可能被转交），未到达的节点用提交时快照
        latest_role = {task.step_order: task.assignee_role_id for task in tasks}
        latest_users = {task.step_order: assignees[task.id][1] for task in tasks}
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
                    approver_user_names=latest_users.get(
                        order, node.get("approver_user_names") or []
                    ),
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
