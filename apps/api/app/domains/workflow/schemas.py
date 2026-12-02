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

MAX_NODES = 10
MAX_BATCH_ACTION_TASKS = 100


# ---------------------------------------------------------------------------
# 流程定义
# ---------------------------------------------------------------------------
class WorkflowNodeInput(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    approver_role_id: str = Field(min_length=1, max_length=36)


class UpdateWorkflowDefinitionRequest(BaseModel):
    enabled: bool
    nodes: list[WorkflowNodeInput] = Field(default_factory=list, max_length=MAX_NODES)


class WorkflowNodeResponse(BaseModel):
    step_order: int
    name: str
    approver_role_id: str
    approver_role_name: str | None = None


class WorkflowRoleOption(BaseModel):
    id: str
    code: str
    name: str
    is_system: bool
    member_count: int
    has_review_permission: bool
    is_supplier_role: bool
    eligible: bool


class WorkflowDefinitionResponse(BaseModel):
    id: str
    biz_type: str
    name: str
    description: str | None = None
    version: int
    enabled: bool
    nodes: list[WorkflowNodeResponse]
    available_roles: list[WorkflowRoleOption]
    in_flight_count: int
    updated_at: datetime | None = None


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
    created_at: datetime | None = None


class WorkflowTaskResponse(BaseModel):
    id: str
    step_order: int
    node_name: str
    assignee_role_id: str
    assignee_role_name: str | None = None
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
