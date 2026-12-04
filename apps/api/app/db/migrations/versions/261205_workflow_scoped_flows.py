"""工作流审核增量：供应商独立审批流程与节点指定审批人。

1. ``workflow_definitions`` 增加 ``scope_type`` / ``scope_id``（为空即默认流程），原唯一索引
   ``uq_workflow_definitions_tenant_biz`` 拆为默认流程与独立流程两条部分唯一索引，并加
   范围字段成对出现的 CHECK；存量定义自动成为默认流程，无需回填；
2. 新建 ``workflow_definition_node_approvers``（节点指定审批人）与
   ``workflow_task_assignees``（待办指定审批人）；
3. ``workflow_actions`` 增加 ``detail_json``，记录转交前后的角色与指定人员快照。

回滚先软删全部独立流程，再删除新索引并恢复原唯一索引，最后删除新增列与表。回滚会
丢失独立流程与指定审批人配置；在途实例按快照继续流转，但指定人员限制随之失效。

Revision ID: 261205_workflow_scoped_flows
Revises: 261202_workflow_approval_m0
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "261205_workflow_scoped_flows"
down_revision: str | None = "261202_workflow_approval_m0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DEFAULT_WHERE = "scope_id IS NULL AND deleted_at IS NULL"
_SCOPED_WHERE = "scope_id IS NOT NULL AND deleted_at IS NULL"


def _audit_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    ]


def _partial_unique(name: str, table: str, columns: list[str], where: str) -> None:
    op.create_index(
        name,
        table,
        columns,
        unique=True,
        postgresql_where=sa.text(where),
        sqlite_where=sa.text(where),
    )


def _assignee_table(table: str, parent_column: str, parent_table: str, unique_name: str) -> None:
    op.create_table(
        table,
        *_audit_columns(),
        sa.Column(
            parent_column,
            sa.String(length=36),
            sa.ForeignKey(f"{parent_table}.id"),
            nullable=False,
        ),
        sa.Column(
            "identity_user_id",
            sa.String(length=36),
            sa.ForeignKey("identity_users.id"),
            nullable=False,
        ),
    )
    op.create_index(f"ix_{table}_tenant_id", table, ["tenant_id"])
    _partial_unique(unique_name, table, [parent_column, "identity_user_id"], "deleted_at IS NULL")


def upgrade() -> None:
    # 先删原部分唯一索引，避免 SQLite batch 重建表时丢失其 WHERE 条件
    op.drop_index("uq_workflow_definitions_tenant_biz", table_name="workflow_definitions")
    with op.batch_alter_table("workflow_definitions") as batch:
        batch.add_column(sa.Column("scope_type", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("scope_id", sa.String(length=36), nullable=True))
        batch.create_check_constraint(
            "ck_workflow_definitions_scope", "(scope_type IS NULL) = (scope_id IS NULL)"
        )
    _partial_unique(
        "uq_workflow_definitions_default",
        "workflow_definitions",
        ["tenant_id", "biz_type"],
        _DEFAULT_WHERE,
    )
    _partial_unique(
        "uq_workflow_definitions_scope",
        "workflow_definitions",
        ["tenant_id", "biz_type", "scope_type", "scope_id"],
        _SCOPED_WHERE,
    )

    _assignee_table(
        "workflow_definition_node_approvers",
        "node_id",
        "workflow_definition_nodes",
        "uq_workflow_node_approvers_user",
    )
    _assignee_table(
        "workflow_task_assignees", "task_id", "workflow_tasks", "uq_workflow_task_assignees_user"
    )
    op.create_index(
        "ix_workflow_task_assignees_user",
        "workflow_task_assignees",
        ["tenant_id", "identity_user_id"],
    )

    with op.batch_alter_table("workflow_actions") as batch:
        batch.add_column(sa.Column("detail_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    # 先软删独立流程，否则恢复 (tenant_id, biz_type) 唯一索引会冲突
    op.execute(
        sa.text(
            "UPDATE workflow_definitions SET deleted_at = CURRENT_TIMESTAMP "
            "WHERE scope_id IS NOT NULL AND deleted_at IS NULL"
        )
    )
    with op.batch_alter_table("workflow_actions") as batch:
        batch.drop_column("detail_json")
    op.drop_index("ix_workflow_task_assignees_user", table_name="workflow_task_assignees")
    op.drop_table("workflow_task_assignees")
    op.drop_table("workflow_definition_node_approvers")

    op.drop_index("uq_workflow_definitions_scope", table_name="workflow_definitions")
    op.drop_index("uq_workflow_definitions_default", table_name="workflow_definitions")
    # SQLite 的 batch 模式会重建表，部分索引须在重建之后再创建
    with op.batch_alter_table("workflow_definitions") as batch:
        batch.drop_constraint("ck_workflow_definitions_scope", type_="check")
        batch.drop_column("scope_id")
        batch.drop_column("scope_type")
    _partial_unique(
        "uq_workflow_definitions_tenant_biz",
        "workflow_definitions",
        ["tenant_id", "biz_type"],
        "deleted_at IS NULL",
    )
