"""工作流 API 请求与响应模型。"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

InstanceStatus = Literal["pending", "approved", "partially_approved", "rejected", "withdrawn"]
ItemStatus = Literal["pending", "approved", "rejected", "withdrawn"]
TaskStatus = Literal["pending", "approved", "rejected", "cancelled"]
ActionType = Literal[
    "submit", "resubmit", "auto_approve", "approve", "reject", "withdraw", "reassign"
]
TaskTab = Literal["pending", "handled", "all"]

AssigneeMode = Literal["role", "users", "fallback"]
ScopeType = Literal["brand_party"]

MAX_NODES = 10
MAX_NODE_APPROVERS = 20
MAX_BATCH_ACTION_TASKS = 100


# ---------------------------------------------------------------------------
# 流程定义
# ---------------------------------------------------------------------------
class WorkflowNodeInput(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    approver_role_id: str = Field(min_length=1, max_length=36)
    # 可选：在审核角色内再指定审批人；为空表示该角色全部成员可审批
    approver_user_ids: list[str] = Field(default_factory=list, max_length=MAX_NODE_APPROVERS)


class UpdateWorkflowDefinitionRequest(BaseModel):
    # 仅默认流程可修改（免审总开关）；独立流程不传或传 true
    enabled: bool | None = None
    nodes: list[WorkflowNodeInput] = Field(default_factory=list, max_length=MAX_NODES)


class CreateWorkflowDefinitionRequest(BaseModel):
    biz_type: str = Field(min_length=1, max_length=64)
    scope_type: ScopeType
    scope_id: str = Field(min_length=1, max_length=36)
    nodes: list[WorkflowNodeInput] = Field(min_length=1, max_length=MAX_NODES)


class WorkflowUserOption(BaseModel):
    id: str
    name: str


class WorkflowNodeApprover(BaseModel):
    id: str
    name: str
    # false：已离职、成员停用或已移出节点角色
    valid: bool


class WorkflowNodeResponse(BaseModel):
    step_order: int
    name: str
    approver_role_id: str
    approver_role_name: str | None = None
    approver_users: list[WorkflowNodeApprover] = Field(default_factory=list)


class WorkflowRoleOption(BaseModel):
    id: str
    code: str
    name: str
    is_system: bool
    member_count: int
    has_review_permission: bool
    is_supplier_role: bool
    eligible: bool
    # 可被指定为审批人的在职成员
    members: list[WorkflowUserOption] = Field(default_factory=list)


class WorkflowScope(BaseModel):
    type: ScopeType
    id: str
    name: str
    status: Literal["active", "inactive"]


class WorkflowDefinitionResponse(BaseModel):
    id: str
    biz_type: str
    name: str
    description: str | None = None
    version: int
    enabled: bool
    # 默认流程的启用状态，即本业务的免审总开关
    master_enabled: bool
    scope: WorkflowScope | None = None
    nodes: list[WorkflowNodeResponse]
    available_roles: list[WorkflowRoleOption]
    in_flight_count: int
    updated_at: datetime | None = None


class WorkflowDefinitionListItem(BaseModel):
    id: str
    scope: WorkflowScope | None = None
    version: int
    enabled: bool
    node_count: int
    in_flight_count: int
    updated_at: datetime | None = None
    # 需管理员处理的配置问题，如供应商已停用、指定人员已失效
    issues: list[str] = Field(default_factory=list)


class WorkflowDefinitionListResponse(BaseModel):
    biz_type: str
    master_enabled: bool
    items: list[WorkflowDefinitionListItem]


class WorkflowScopeOption(BaseModel):
    id: str
    name: str
    status: Literal["active", "inactive"]
    has_definition: bool


class WorkflowScopeOptionListResponse(BaseModel):
    scope_type: ScopeType
    items: list[WorkflowScopeOption]


# ---------------------------------------------------------------------------
# 实例、明细与待办
# ---------------------------------------------------------------------------
class WorkflowItemCounts(BaseModel):
    total: int = 0
    pending: int = 0
    approved: int = 0
    rejected: int = 0
    withdrawn: int = 0


class WorkflowInstanceSummary(BaseModel):
    id: str
    biz_type: str
    target_type: str
    target_id: str
    title: str
    status: InstanceStatus
    current_step_order: int
    total_steps: int
    current_node_name: str | None = None
    current_task_id: str | None = None
    current_assignee_role_id: str | None = None
    current_assignee_role_name: str | None = None
    # 当前待办的派发方式：整个角色 / 指定人员 / 指定人员已全部失效而放开给整个角色
    assignee_mode: AssigneeMode | None = None
    current_assignee_user_names: list[str] = Field(default_factory=list)
    # 提交时匹配到的独立流程适用对象名称；默认流程为空
    definition_scope_name: str | None = None
    applicant_id: str
    applicant_name: str | None = None
    submitted_at: datetime
    completed_at: datetime | None = None
    reject_reason: str | None = None
    counts: WorkflowItemCounts
    can_review: bool = False
    can_withdraw: bool = False
    summary: dict[str, Any] = Field(default_factory=dict)


class WorkflowTabCounts(BaseModel):
    pending: int = 0
    handled: int = 0
    all: int = 0


class WorkflowTaskListResponse(BaseModel):
    items: list[WorkflowInstanceSummary]
    total: int
    page: int
    page_size: int
    tab_counts: WorkflowTabCounts


class WorkflowInFlightListResponse(BaseModel):
    items: list[WorkflowInstanceSummary]
    total: int
    page: int
    page_size: int


class WorkflowStepProgress(BaseModel):
    step_order: int
    name: str
    approver_role_id: str
    approver_role_name: str | None = None
    approver_user_names: list[str] = Field(default_factory=list)
    state: Literal["done", "current", "upcoming", "skipped"]


class WorkflowItemResponse(BaseModel):
    id: str
    target_type: str
    target_id: str
    item_status: ItemStatus
    reject_reason: str | None = None
    handled_step_order: int | None = None
    handled_by: str | None = None
    handled_by_name: str | None = None
    handled_at: datetime | None = None
    snapshot: dict[str, Any] = Field(default_factory=dict)


class WorkflowActionResponse(BaseModel):
    id: str
    action: ActionType
    task_id: str | None = None
    actor_id: str
    actor_name: str
    actor_role: str | None = None
    comment: str | None = None
    detail: dict[str, Any] | None = None
    created_at: datetime | None = None


class WorkflowTaskResponse(BaseModel):
    id: str
    step_order: int
    node_name: str
    assignee_role_id: str
    assignee_role_name: str | None = None
    assignee_mode: AssigneeMode = "role"
    assignee_user_names: list[str] = Field(default_factory=list)
    status: TaskStatus
    handled_by: str | None = None
    handled_by_name: str | None = None
    handled_at: datetime | None = None
    comment: str | None = None


class WorkflowInstanceDetail(WorkflowInstanceSummary):
    definition_version: int
    steps: list[WorkflowStepProgress]
    tasks: list[WorkflowTaskResponse]
    actions: list[WorkflowActionResponse]
    items: list[WorkflowItemResponse]


# ---------------------------------------------------------------------------
# 审批动作
# ---------------------------------------------------------------------------
class RejectedItemInput(BaseModel):
    target_id: str = Field(min_length=1, max_length=36)
    reason: str = Field(max_length=1000)


class ApproveTaskRequest(BaseModel):
    comment: str | None = Field(default=None, max_length=1000)
    rejected_items: list[RejectedItemInput] = Field(default_factory=list, max_length=1000)


class RejectTaskRequest(BaseModel):
    comment: str = Field(max_length=1000)


class ReassignTaskRequest(BaseModel):
    assignee_role_id: str = Field(min_length=1, max_length=36)
    # 可选：在接收角色内再指定审批人；为空表示整个角色
    assignee_user_ids: list[str] = Field(default_factory=list, max_length=MAX_NODE_APPROVERS)
    comment: str = Field(max_length=1000)


class WithdrawInstanceRequest(BaseModel):
    comment: str | None = Field(default=None, max_length=1000)


class BatchTaskActionRequest(BaseModel):
    task_ids: list[str] = Field(min_length=1, max_length=MAX_BATCH_ACTION_TASKS)
    action: Literal["approve", "reject"]
    comment: str | None = Field(default=None, max_length=1000)


class BatchTaskActionFailure(BaseModel):
    task_id: str
    code: str
    message: str


class BatchTaskActionResponse(BaseModel):
    succeeded: list[str]
    failed: list[BatchTaskActionFailure]
