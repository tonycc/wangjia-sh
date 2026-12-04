"""通用审批工作流表结构（8 张表，零业务字段与跨域外键）。

流程定义的配置版本号直接复用基类 ``version`` 字段：每次修改节点或开关时递增，
提审时固化到 ``workflow_instances.definition_version``。

每个租户每种业务有 1 条默认流程（``scope_id`` 为空）与 0~N 条按适用范围（如供应商）
匹配的独立流程；范围只存通用的 ``scope_type`` / ``scope_id``，不建跨域外键。
"""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.domains.identity.base import TenantScopedBase

INSTANCE_STATUSES = ("pending", "approved", "partially_approved", "rejected", "withdrawn")
ITEM_STATUSES = ("pending", "approved", "rejected", "withdrawn")
# 任务级 cancelled 用于撤回或转交时关闭仍在途的待办
TASK_STATUSES = ("pending", "approved", "rejected", "cancelled")
ACTION_TYPES = (
    "submit",
    "resubmit",
    "auto_approve",
    "approve",
    "reject",
    "withdraw",
    "reassign",
)


def _in_clause(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({quoted})"


DEFAULT_SCOPE_WHERE = "scope_id IS NULL AND deleted_at IS NULL"
SCOPED_WHERE = "scope_id IS NOT NULL AND deleted_at IS NULL"


class WorkflowDefinition(TenantScopedBase):
    """租户级审批流定义：每个 biz_type 1 条默认流程 + 每个适用范围最多 1 条独立流程。

    默认流程的 ``enabled`` 是该业务的免审总开关；独立流程的 ``enabled`` 固定为 true。
    """

    __tablename__ = "workflow_definitions"

    biz_type: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    # 适用范围：为空表示默认流程；当前仅支持 brand_party（供应商）
    scope_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    scope_id: Mapped[str | None] = mapped_column(String(36), nullable=True)

    __table_args__ = (
        Index(
            "uq_workflow_definitions_default",
            "tenant_id",
            "biz_type",
            unique=True,
            postgresql_where=text(DEFAULT_SCOPE_WHERE),
            sqlite_where=text(DEFAULT_SCOPE_WHERE),
        ),
        Index(
            "uq_workflow_definitions_scope",
            "tenant_id",
            "biz_type",
            "scope_type",
            "scope_id",
            unique=True,
            postgresql_where=text(SCOPED_WHERE),
            sqlite_where=text(SCOPED_WHERE),
        ),
        CheckConstraint(
            "(scope_type IS NULL) = (scope_id IS NULL)", name="ck_workflow_definitions_scope"
        ),
    )


class WorkflowDefinitionNode(TenantScopedBase):
    """串行审批节点模板，同级或签：命中角色的任一有效成员通过即流转。"""

    __tablename__ = "workflow_definition_nodes"

    definition_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_definitions.id"), nullable=False
    )
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    approver_role_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("roles.id"), nullable=False
    )

    __table_args__ = (
        Index(
            "uq_workflow_def_nodes_step",
            "definition_id",
            "step_order",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        CheckConstraint("step_order >= 1", name="ck_workflow_def_nodes_step_order"),
    )


class WorkflowDefinitionNodeApprover(TenantScopedBase):
    """节点指定审批人：必须是节点角色成员；无记录表示该角色全部成员可审批。"""

    __tablename__ = "workflow_definition_node_approvers"

    node_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_definition_nodes.id"), nullable=False
    )
    identity_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("identity_users.id"), nullable=False
    )

    __table_args__ = (
        Index(
            "uq_workflow_node_approvers_user",
            "node_id",
            "identity_user_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )


class WorkflowInstance(TenantScopedBase):
    """审批实例：一张业务单据（如产品提审批次）的一次审批流转。

    不冗余存储明细计数，通过/驳回/待审数一律按 workflow_instance_items 聚合。
    """

    __tablename__ = "workflow_instances"

    definition_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_definitions.id"), nullable=False
    )
    definition_version: Mapped[int] = mapped_column(Integer, nullable=False)
    biz_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[str] = mapped_column(String(36), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", server_default="pending"
    )
    current_step_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    total_steps: Mapped[int] = mapped_column(Integer, nullable=False)
    applicant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("identity_users.id"), nullable=False
    )
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 提审瞬间固化的节点链与业务摘要，流程配置变更不影响在途实例
    payload_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)

    __table_args__ = (
        Index("ix_workflow_instances_tenant_status", "tenant_id", "status", "submitted_at"),
        Index(
            "ix_workflow_instances_target",
            "tenant_id",
            "biz_type",
            "target_type",
            "target_id",
        ),
        Index("ix_workflow_instances_applicant", "tenant_id", "applicant_id"),
        CheckConstraint(
            _in_clause("status", INSTANCE_STATUSES), name="ck_workflow_instances_status"
        ),
        CheckConstraint("total_steps >= 0", name="ck_workflow_instances_total_steps"),
    )


class WorkflowInstanceItem(TenantScopedBase):
    """审批明细：实例覆盖的每个业务对象及其独立审核结论（单一事实来源）。"""

    __tablename__ = "workflow_instance_items"

    instance_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_instances.id"), nullable=False
    )
    target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[str] = mapped_column(String(36), nullable=False)
    item_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending"
    )
    reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    handled_step_order: Mapped[int | None] = mapped_column(Integer, nullable=True)
    handled_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("identity_users.id"), nullable=True
    )
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)

    __table_args__ = (
        # 同一业务对象同时只能处于一张在途审批单内
        Index(
            "uq_workflow_items_active_target",
            "tenant_id",
            "target_type",
            "target_id",
            unique=True,
            postgresql_where=text("item_status = 'pending' AND deleted_at IS NULL"),
            sqlite_where=text("item_status = 'pending' AND deleted_at IS NULL"),
        ),
        UniqueConstraint(
            "instance_id", "target_type", "target_id", name="uq_workflow_items_inst_target"
        ),
        Index("ix_workflow_items_inst_status", "instance_id", "item_status"),
        CheckConstraint(_in_clause("item_status", ITEM_STATUSES), name="ck_workflow_items_status"),
    )


class WorkflowTask(TenantScopedBase):
    """节点待办：分派给角色，管理员可转交到其他有效审核角色。"""

    __tablename__ = "workflow_tasks"

    instance_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_instances.id"), nullable=False
    )
    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    node_name: Mapped[str] = mapped_column(String(64), nullable=False)
    assignee_role_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("roles.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending"
    )
    handled_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("identity_users.id"), nullable=True
    )
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index(
            "ix_workflow_tasks_role_status",
            "tenant_id",
            "assignee_role_id",
            "status",
            "created_at",
        ),
        Index("ix_workflow_tasks_handler", "tenant_id", "handled_by", "handled_at"),
        Index("ix_workflow_tasks_instance", "instance_id", "step_order"),
        CheckConstraint(_in_clause("status", TASK_STATUSES), name="ck_workflow_tasks_status"),
    )


class WorkflowTaskAssignee(TenantScopedBase):
    """待办指定审批人：无记录或全部失效时，该任务对整个审核角色开放。"""

    __tablename__ = "workflow_task_assignees"

    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_tasks.id"), nullable=False
    )
    identity_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("identity_users.id"), nullable=False
    )

    __table_args__ = (
        Index(
            "uq_workflow_task_assignees_user",
            "task_id",
            "identity_user_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index("ix_workflow_task_assignees_user", "tenant_id", "identity_user_id"),
    )


class WorkflowAction(TenantScopedBase):
    """不可变审计流水：只追加，不更新、不删除。"""

    __tablename__ = "workflow_actions"

    instance_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_instances.id"), nullable=False
    )
    task_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("workflow_tasks.id"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("identity_users.id"), nullable=False
    )
    actor_name_snapshot: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_role_snapshot: Mapped[str | None] = mapped_column(String(128), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 结构化补充信息，如转交前后的角色与指定人员快照
    detail_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    __table_args__ = (
        Index("ix_workflow_actions_instance", "instance_id", "created_at"),
        CheckConstraint(_in_clause("action", ACTION_TYPES), name="ck_workflow_actions_action"),
    )
