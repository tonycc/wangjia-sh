"""租户对项目运营和供应商的权限覆盖。

Revision ID: 261104_role_overrides
Revises: 261104_support_tickets

回滚删除覆盖表。已保存的本租户权限选择会丢失，这些角色恢复为全局模板。
"""

import sqlalchemy as sa
from alembic import op

revision = "261104_role_overrides"
down_revision = "261104_support_tickets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenant_system_role_overrides",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("role_id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"]),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_tenant_system_role_override_tenant",
        "tenant_system_role_overrides",
        ["tenant_id"],
    )
    op.create_index(
        "uq_tenant_system_role_override",
        "tenant_system_role_overrides",
        ["tenant_id", "role_id"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
        sqlite_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "tenant_system_role_override_permissions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("override_id", sa.String(length=36), nullable=False),
        sa.Column("permission_id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["override_id"], ["tenant_system_role_overrides.id"]),
        sa.ForeignKeyConstraint(["permission_id"], ["permissions.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "override_id",
            "permission_id",
            name="uq_tenant_system_role_override_permission",
        ),
    )


def downgrade() -> None:
    op.drop_table("tenant_system_role_override_permissions")
    op.drop_index(
        "uq_tenant_system_role_override",
        table_name="tenant_system_role_overrides",
    )
    op.drop_index(
        "ix_tenant_system_role_override_tenant",
        table_name="tenant_system_role_overrides",
    )
    op.drop_table("tenant_system_role_overrides")
