"""工作流审核 M0：通用审批 6 表、物料导入/提审批次 2 表与产品审核状态。

执行顺序严格分三步，防止存量 active 产品触发 CHECK 约束失败：

1. 建 8 张新表，为 materials_products 加 approval_status（server_default 'draft'）、
   import_batch_id、latest_approval_batch_id、latest_reject_reason，此时不加约束；
2. 回填存量产品与补授权限：
   - 全部存量产品（含已下架与已软删）回填 approval_status = 'approved'。旧体系下
     产品创建即视为已审，已下架产品因此留在「已下架」页签可直接恢复上架；软删记录
     若保持 draft，其中 status='active' 的行会违反第 3 步的约束；
   - 注册 material:product:review / workflow:config:manage，授予 project-ops 与
     tenant-admin 系统角色，并为已有 project-ops 租户覆盖补授 material:product:review，
     递增受影响成员的 permission_version；
3. 加 CHECK 约束 ck_products_active_must_approved、ck_products_approval_status 与索引。

回滚删除约束、新增列、新表与本迁移注册的两条权限及其授权。

Revision ID: 261202_workflow_approval_m0
Revises: 261121_quantity_comp_strategy
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "261202_workflow_approval_m0"
down_revision: str | None = "261121_quantity_comp_strategy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MIGRATION_MARKER = "migration:workflow-approval-m0"

# (code, description, category, category_name, category_order, 系统角色)
_PERMISSIONS = (
    ("material:product:review", "产品审核", "material", "物料中心", 50, "project-ops"),
    ("workflow:config:manage", "审批流配置", "system", "系统设置", 60, "tenant-admin"),
)
# 仅 project-ops 是租户可覆盖的系统角色，需要为已有覆盖补授审核权限
_OVERRIDE_GRANTS = (("material:product:review", "project-ops"),)

_PRODUCT_APPROVAL_CHECK = (
    "approval_status IN ('draft', 'pending', 'approved', 'rejected')"
)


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


def _tenant_index(table: str) -> None:
    op.create_index(f"ix_{table}_tenant_id", table, ["tenant_id"])


def _partial_unique(name: str, table: str, columns: list[str], where: str) -> None:
    op.create_index(
        name,
        table,
        columns,
        unique=True,
        postgresql_where=sa.text(where),
        sqlite_where=sa.text(where),
    )


def _create_workflow_tables() -> None:
    op.create_table(
        "workflow_definitions",
        *_audit_columns(),
        sa.Column("biz_type", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    _tenant_index("workflow_definitions")
    _partial_unique(
        "uq_workflow_definitions_tenant_biz",
        "workflow_definitions",
        ["tenant_id", "biz_type"],
        "deleted_at IS NULL",
    )

    op.create_table(
        "workflow_definition_nodes",
        *_audit_columns(),
        sa.Column(
            "definition_id",
            sa.String(length=36),
            sa.ForeignKey("workflow_definitions.id"),
            nullable=False,
        ),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column(
            "approver_role_id", sa.String(length=36), sa.ForeignKey("roles.id"), nullable=False
        ),
        sa.CheckConstraint("step_order >= 1", name="ck_workflow_def_nodes_step_order"),
    )
    _tenant_index("workflow_definition_nodes")
    _partial_unique(
        "uq_workflow_def_nodes_step",
        "workflow_definition_nodes",
        ["definition_id", "step_order"],
        "deleted_at IS NULL",
    )

    op.create_table(
        "workflow_instances",
        *_audit_columns(),
        sa.Column(
            "definition_id",
            sa.String(length=36),
            sa.ForeignKey("workflow_definitions.id"),
            nullable=False,
        ),
        sa.Column("definition_version", sa.Integer(), nullable=False),
        sa.Column("biz_type", sa.String(length=64), nullable=False),
        sa.Column("target_type", sa.String(length=64), nullable=False),
        sa.Column("target_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("current_step_order", sa.Integer(), nullable=False),
        sa.Column("total_steps", sa.Integer(), nullable=False),
        sa.Column(
            "applicant_id",
            sa.String(length=36),
            sa.ForeignKey("identity_users.id"),
            nullable=False,
        ),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reject_reason", sa.Text(), nullable=True),
        sa.Column("payload_snapshot_json", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'partially_approved', 'rejected', 'withdrawn')",
            name="ck_workflow_instances_status",
        ),
        sa.CheckConstraint("total_steps >= 0", name="ck_workflow_instances_total_steps"),
    )
    _tenant_index("workflow_instances")
    op.create_index(
        "ix_workflow_instances_tenant_status",
        "workflow_instances",
        ["tenant_id", "status", "submitted_at"],
    )
    op.create_index(
        "ix_workflow_instances_target",
        "workflow_instances",
        ["tenant_id", "biz_type", "target_type", "target_id"],
    )
    op.create_index(
        "ix_workflow_instances_applicant", "workflow_instances", ["tenant_id", "applicant_id"]
    )

    op.create_table(
        "workflow_instance_items",
        *_audit_columns(),
        sa.Column(
            "instance_id",
            sa.String(length=36),
            sa.ForeignKey("workflow_instances.id"),
            nullable=False,
        ),
        sa.Column("target_type", sa.String(length=64), nullable=False),
        sa.Column("target_id", sa.String(length=36), nullable=False),
        sa.Column("item_status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("reject_reason", sa.Text(), nullable=True),
        sa.Column("handled_step_order", sa.Integer(), nullable=True),
        sa.Column(
            "handled_by", sa.String(length=36), sa.ForeignKey("identity_users.id"), nullable=True
        ),
        sa.Column("handled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.UniqueConstraint(
            "instance_id", "target_type", "target_id", name="uq_workflow_items_inst_target"
        ),
        sa.CheckConstraint(
            "item_status IN ('pending', 'approved', 'rejected', 'withdrawn')",
            name="ck_workflow_items_status",
        ),
    )
    _tenant_index("workflow_instance_items")
    _partial_unique(
        "uq_workflow_items_active_target",
        "workflow_instance_items",
        ["tenant_id", "target_type", "target_id"],
        "item_status = 'pending' AND deleted_at IS NULL",
    )
    op.create_index(
        "ix_workflow_items_inst_status", "workflow_instance_items", ["instance_id", "item_status"]
    )

    op.create_table(
        "workflow_tasks",
        *_audit_columns(),
        sa.Column(
            "instance_id",
            sa.String(length=36),
            sa.ForeignKey("workflow_instances.id"),
            nullable=False,
        ),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("node_name", sa.String(length=64), nullable=False),
        sa.Column(
            "assignee_role_id", sa.String(length=36), sa.ForeignKey("roles.id"), nullable=False
        ),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column(
            "handled_by", sa.String(length=36), sa.ForeignKey("identity_users.id"), nullable=True
        ),
        sa.Column("handled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'cancelled')",
            name="ck_workflow_tasks_status",
        ),
    )
    _tenant_index("workflow_tasks")
    op.create_index(
        "ix_workflow_tasks_role_status",
        "workflow_tasks",
        ["tenant_id", "assignee_role_id", "status", "created_at"],
    )
    op.create_index(
        "ix_workflow_tasks_handler", "workflow_tasks", ["tenant_id", "handled_by", "handled_at"]
    )
    op.create_index("ix_workflow_tasks_instance", "workflow_tasks", ["instance_id", "step_order"])

    op.create_table(
        "workflow_actions",
        *_audit_columns(),
        sa.Column(
            "instance_id",
            sa.String(length=36),
            sa.ForeignKey("workflow_instances.id"),
            nullable=False,
        ),
        sa.Column(
            "task_id", sa.String(length=36), sa.ForeignKey("workflow_tasks.id"), nullable=True
        ),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column(
            "actor_id", sa.String(length=36), sa.ForeignKey("identity_users.id"), nullable=False
        ),
        sa.Column("actor_name_snapshot", sa.String(length=128), nullable=False),
        sa.Column("actor_role_snapshot", sa.String(length=128), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "action IN ('submit', 'resubmit', 'auto_approve', 'approve', 'reject', "
            "'withdraw', 'reassign')",
            name="ck_workflow_actions_action",
        ),
    )
    _tenant_index("workflow_actions")
    op.create_index(
        "ix_workflow_actions_instance", "workflow_actions", ["instance_id", "created_at"]
    )


def _create_material_batch_tables() -> None:
    op.create_table(
        "materials_import_batches",
        *_audit_columns(),
        sa.Column("batch_no", sa.String(length=64), nullable=False),
        sa.Column("source_filename", sa.String(length=255), nullable=False),
        sa.Column(
            "source_party_id",
            sa.String(length=36),
            sa.ForeignKey("brand_parties.id"),
            nullable=True,
        ),
        sa.Column("imported_count", sa.Integer(), nullable=False),
        sa.CheckConstraint("imported_count >= 1", name="ck_material_import_batches_count"),
    )
    _tenant_index("materials_import_batches")
    _partial_unique(
        "uq_material_import_batches_no",
        "materials_import_batches",
        ["tenant_id", "batch_no"],
        "deleted_at IS NULL",
    )
    op.create_index(
        "ix_material_import_batches_party",
        "materials_import_batches",
        ["tenant_id", "source_party_id", "created_at"],
    )

    op.create_table(
        "materials_approval_batches",
        *_audit_columns(),
        sa.Column("batch_no", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("source_kind", sa.String(length=16), nullable=False),
        sa.Column(
            "import_batch_id",
            sa.String(length=36),
            sa.ForeignKey("materials_import_batches.id"),
            nullable=True,
        ),
        sa.Column(
            "source_party_id",
            sa.String(length=36),
            sa.ForeignKey("brand_parties.id"),
            nullable=True,
        ),
        sa.Column(
            "workflow_instance_id",
            sa.String(length=36),
            sa.ForeignKey("workflow_instances.id"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "source_kind IN ('import', 'manual', 'resubmit')",
            name="ck_material_approval_batches_source_kind",
        ),
    )
    _tenant_index("materials_approval_batches")
    _partial_unique(
        "uq_material_approval_batches_no",
        "materials_approval_batches",
        ["tenant_id", "batch_no"],
        "deleted_at IS NULL",
    )
    op.create_index(
        "ix_material_approval_batches_party",
        "materials_approval_batches",
        ["tenant_id", "source_party_id", "created_at"],
    )
    op.create_index(
        "ix_material_approval_batches_instance",
        "materials_approval_batches",
        ["workflow_instance_id"],
    )


def _add_product_columns() -> None:
    with op.batch_alter_table("materials_products") as batch:
        batch.add_column(
            sa.Column(
                "approval_status",
                sa.String(length=16),
                nullable=False,
                server_default="draft",
            )
        )
        batch.add_column(sa.Column("import_batch_id", sa.String(length=36), nullable=True))
        batch.add_column(
            sa.Column("latest_approval_batch_id", sa.String(length=36), nullable=True)
        )
        batch.add_column(sa.Column("latest_reject_reason", sa.Text(), nullable=True))
        batch.create_foreign_key(
            "fk_products_import_batch",
            "materials_import_batches",
            ["import_batch_id"],
            ["id"],
        )
        batch.create_foreign_key(
            "fk_products_latest_approval_batch",
            "materials_approval_batches",
            ["latest_approval_batch_id"],
            ["id"],
        )


def _backfill_products() -> None:
    op.execute(sa.text("UPDATE materials_products SET approval_status = 'approved'"))


def _add_product_constraints() -> None:
    with op.batch_alter_table("materials_products") as batch:
        batch.create_check_constraint(
            "ck_products_active_must_approved",
            "status <> 'active' OR approval_status = 'approved'",
        )
        batch.create_check_constraint("ck_products_approval_status", _PRODUCT_APPROVAL_CHECK)
    op.create_index(
        "ix_products_tenant_approval", "materials_products", ["tenant_id", "approval_status"]
    )
    op.create_index(
        "ix_products_tenant_import_batch", "materials_products", ["tenant_id", "import_batch_id"]
    )


def _audit() -> tuple[sa.ColumnClause, ...]:
    return (
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
        sa.column("created_by", sa.String),
        sa.column("updated_by", sa.String),
        sa.column("deleted_at", sa.DateTime(timezone=True)),
        sa.column("version", sa.Integer),
    )


def _iam_tables() -> dict[str, sa.TableClause]:
    return {
        "permissions": sa.table(
            "permissions",
            sa.column("id", sa.String),
            sa.column("code", sa.String),
            sa.column("scope", sa.String),
            sa.column("description", sa.Text),
            sa.column("category", sa.String),
            sa.column("category_name", sa.String),
            sa.column("category_order", sa.Integer),
            *_audit(),
        ),
        "roles": sa.table(
            "roles",
            sa.column("id", sa.String),
            sa.column("code", sa.String),
            sa.column("tenant_id", sa.String),
            sa.column("deleted_at", sa.DateTime(timezone=True)),
        ),
        "role_permissions": sa.table(
            "role_permissions",
            sa.column("id", sa.String),
            sa.column("role_id", sa.String),
            sa.column("permission_id", sa.String),
            *_audit(),
        ),
        "overrides": sa.table(
            "tenant_system_role_overrides",
            sa.column("id", sa.String),
            sa.column("role_id", sa.String),
            sa.column("deleted_at", sa.DateTime(timezone=True)),
        ),
        "override_permissions": sa.table(
            "tenant_system_role_override_permissions",
            sa.column("id", sa.String),
            sa.column("override_id", sa.String),
            sa.column("permission_id", sa.String),
            *_audit(),
        ),
        "membership_roles": sa.table(
            "tenant_membership_roles",
            sa.column("membership_id", sa.String),
            sa.column("role_id", sa.String),
            sa.column("deleted_at", sa.DateTime(timezone=True)),
        ),
        "memberships": sa.table(
            "tenant_memberships",
            sa.column("id", sa.String),
            sa.column("permission_version", sa.Integer),
        ),
    }


def _ensure_permission(
    bind: sa.Connection,
    permissions: sa.TableClause,
    *,
    code: str,
    description: str,
    category: str,
    category_name: str,
    category_order: int,
) -> str:
    existing = bind.scalar(sa.select(permissions.c.id).where(permissions.c.code == code))
    if existing is not None:
        bind.execute(
            permissions.update()
            .where(permissions.c.id == existing)
            .values(
                scope="tenant",
                description=description,
                category=category,
                category_name=category_name,
                category_order=category_order,
                deleted_at=None,
            )
        )
        return str(existing)
    now = datetime.now(UTC)
    permission_id = str(uuid4())
    bind.execute(
        permissions.insert().values(
            id=permission_id,
            code=code,
            scope="tenant",
            description=description,
            category=category,
            category_name=category_name,
            category_order=category_order,
            created_at=now,
            updated_at=now,
            created_by=_MIGRATION_MARKER,
            updated_by=None,
            deleted_at=None,
            version=1,
        )
    )
    return permission_id


def _grant(
    bind: sa.Connection,
    bindings: sa.TableClause,
    owner_column: str,
    owner_id: str,
    permission_id: str,
) -> bool:
    """幂等授权；返回本次是否新增或恢复了授权。"""
    existing = bind.execute(
        sa.select(bindings.c.id, bindings.c.deleted_at).where(
            bindings.c[owner_column] == owner_id,
            bindings.c.permission_id == permission_id,
        )
    ).first()
    now = datetime.now(UTC)
    if existing is None:
        bind.execute(
            bindings.insert().values(
                id=str(uuid4()),
                **{owner_column: owner_id},
                permission_id=permission_id,
                created_at=now,
                updated_at=now,
                created_by=_MIGRATION_MARKER,
                updated_by=None,
                deleted_at=None,
                version=1,
            )
        )
        return True
    if existing.deleted_at is not None:
        bind.execute(
            bindings.update()
            .where(bindings.c.id == existing.id)
            .values(deleted_at=None, updated_at=now, updated_by=_MIGRATION_MARKER)
        )
        return True
    return False


def _system_role_id(bind: sa.Connection, roles: sa.TableClause, code: str) -> str | None:
    role_id = bind.scalar(
        sa.select(roles.c.id).where(
            roles.c.code == code,
            roles.c.tenant_id.is_(None),
            roles.c.deleted_at.is_(None),
        )
    )
    return None if role_id is None else str(role_id)


def _bump_members(bind: sa.Connection, tables: dict[str, sa.TableClause], role_ids: set[str]) -> None:
    if not role_ids:
        return
    membership_roles = tables["membership_roles"]
    memberships = tables["memberships"]
    member_ids = bind.scalars(
        sa.select(membership_roles.c.membership_id).where(
            membership_roles.c.role_id.in_(role_ids),
            membership_roles.c.deleted_at.is_(None),
        )
    ).all()
    if not member_ids:
        return
    bind.execute(
        memberships.update()
        .where(memberships.c.id.in_(set(member_ids)))
        .values(permission_version=memberships.c.permission_version + 1)
    )


def _grant_permissions() -> None:
    bind = op.get_bind()
    tables = _iam_tables()
    changed_roles: set[str] = set()
    permission_ids: dict[str, str] = {}
    for code, description, category, category_name, order, role_code in _PERMISSIONS:
        permission_id = _ensure_permission(
            bind,
            tables["permissions"],
            code=code,
            description=description,
            category=category,
            category_name=category_name,
            category_order=order,
        )
        permission_ids[code] = permission_id
        role_id = _system_role_id(bind, tables["roles"], role_code)
        if role_id is not None and _grant(
            bind, tables["role_permissions"], "role_id", role_id, permission_id
        ):
            changed_roles.add(role_id)

    overrides = tables["overrides"]
    for code, role_code in _OVERRIDE_GRANTS:
        role_id = _system_role_id(bind, tables["roles"], role_code)
        if role_id is None:
            continue
        override_ids = bind.scalars(
            sa.select(overrides.c.id).where(
                overrides.c.role_id == role_id,
                overrides.c.deleted_at.is_(None),
            )
        ).all()
        for override_id in override_ids:
            if _grant(
                bind,
                tables["override_permissions"],
                "override_id",
                str(override_id),
                permission_ids[code],
            ):
                changed_roles.add(role_id)
    _bump_members(bind, tables, changed_roles)


def _revoke_permissions() -> None:
    bind = op.get_bind()
    tables = _iam_tables()
    permissions = tables["permissions"]
    role_permissions = tables["role_permissions"]
    codes = [entry[0] for entry in _PERMISSIONS]
    permission_ids = [
        str(value)
        for value in bind.scalars(
            sa.select(permissions.c.id).where(permissions.c.code.in_(codes))
        ).all()
    ]
    if not permission_ids:
        return
    role_ids = {
        str(value)
        for value in bind.scalars(
            sa.select(role_permissions.c.role_id).where(
                role_permissions.c.permission_id.in_(permission_ids),
                role_permissions.c.deleted_at.is_(None),
            )
        ).all()
    }
    _bump_members(bind, tables, role_ids)
    bind.execute(
        role_permissions.delete().where(role_permissions.c.permission_id.in_(permission_ids))
    )
    override_permissions = tables["override_permissions"]
    bind.execute(
        override_permissions.delete().where(
            override_permissions.c.permission_id.in_(permission_ids)
        )
    )
    bind.execute(permissions.delete().where(permissions.c.id.in_(permission_ids)))


def upgrade() -> None:
    # Step 1：建表与加列（暂不加 CHECK 约束）
    _create_workflow_tables()
    _create_material_batch_tables()
    _add_product_columns()
    # Step 2：存量数据回填与权限补授
    _backfill_products()
    _grant_permissions()
    # Step 3：回填完成后再加约束与索引
    _add_product_constraints()


def downgrade() -> None:
    _revoke_permissions()
    op.drop_index("ix_products_tenant_import_batch", table_name="materials_products")
    op.drop_index("ix_products_tenant_approval", table_name="materials_products")
    with op.batch_alter_table("materials_products") as batch:
        batch.drop_constraint("ck_products_approval_status", type_="check")
        batch.drop_constraint("ck_products_active_must_approved", type_="check")
        batch.drop_constraint("fk_products_latest_approval_batch", type_="foreignkey")
        batch.drop_constraint("fk_products_import_batch", type_="foreignkey")
        batch.drop_column("latest_reject_reason")
        batch.drop_column("latest_approval_batch_id")
        batch.drop_column("import_batch_id")
        batch.drop_column("approval_status")
    for table in (
        "materials_approval_batches",
        "materials_import_batches",
        "workflow_actions",
        "workflow_tasks",
        "workflow_instance_items",
        "workflow_instances",
        "workflow_definition_nodes",
        "workflow_definitions",
    ):
        op.drop_table(table)
