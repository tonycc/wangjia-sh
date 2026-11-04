"""组织架构、租户基础信息，以及运营管理员改名为项目运营。

总公司就是租户本身，不另建节点。分公司挂在总公司下，项目公司只挂在分公司下。
已有运营管理员改为项目运营，并归到总公司，避免改名后看不到原有项目。
尚未指定公司的历史项目保持未分配，只有总公司范围能看到。

Revision ID: 261103_org_project_ops
Revises: 261103_supplier_profile
"""

import sqlalchemy as sa
from alembic import op

revision = "261103_org_project_ops"
down_revision = "261103_supplier_profile"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("contact_name", sa.String(length=128), nullable=True))
    op.add_column("tenants", sa.Column("phone", sa.String(length=32), nullable=True))
    op.add_column("tenants", sa.Column("address", sa.String(length=255), nullable=True))
    op.create_table(
        "identity_organizations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("parent_id", sa.String(length=36), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("remark", sa.Text(), nullable=True),
        sa.CheckConstraint("kind IN ('branch', 'project')", name="ck_organizations_kind"),
        sa.CheckConstraint("status IN ('active', 'disabled')", name="ck_organizations_status"),
        sa.CheckConstraint(
            "(kind = 'branch' AND parent_id IS NULL) OR (kind = 'project' AND parent_id IS NOT NULL)",
            name="ck_organizations_parent",
        ),
        sa.ForeignKeyConstraint(["parent_id"], ["identity_organizations.id"]),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_organizations_tenant", "identity_organizations", ["tenant_id", "parent_id"])
    op.add_column(
        "tenant_memberships",
        sa.Column("headquarters", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "tenant_memberships",
        sa.Column("organization_id", sa.String(length=36), nullable=True),
    )
    op.create_index("ix_membership_organization", "tenant_memberships", ["organization_id"])
    op.create_foreign_key(
        "fk_membership_organization",
        "tenant_memberships",
        "identity_organizations",
        ["organization_id"],
        ["id"],
    )
    op.add_column(
        "projects_projects",
        sa.Column("headquarters", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "projects_projects",
        sa.Column("organization_id", sa.String(length=36), nullable=True),
    )
    op.create_index(
        "ix_projects_organization",
        "projects_projects",
        ["tenant_id", "organization_id"],
    )
    op.create_foreign_key(
        "fk_projects_organization",
        "projects_projects",
        "identity_organizations",
        ["organization_id"],
        ["id"],
    )
    op.execute(
        """
        UPDATE tenant_memberships
        SET headquarters = true
        WHERE id IN (
            SELECT tenant_membership_roles.membership_id
            FROM tenant_membership_roles
            JOIN roles ON roles.id = tenant_membership_roles.role_id
            WHERE roles.code = 'ops-admin'
              AND roles.tenant_id IS NULL
              AND roles.deleted_at IS NULL
              AND tenant_membership_roles.deleted_at IS NULL
        )
        """
    )
    op.execute(
        """
        UPDATE roles
        SET code = 'project-ops',
            name = '项目运营',
            description = '原运营管理员。项目和算量按所属公司查看，其余业务权限保持不变。'
        WHERE code = 'ops-admin'
          AND tenant_id IS NULL
          AND deleted_at IS NULL
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE roles
        SET code = 'ops-admin',
            name = '运营管理员',
            description = '运营后台全部读写权限'
        WHERE code = 'project-ops'
          AND tenant_id IS NULL
          AND deleted_at IS NULL
        """
    )
    op.drop_constraint("fk_projects_organization", "projects_projects", type_="foreignkey")
    op.drop_index("ix_projects_organization", table_name="projects_projects")
    op.drop_column("projects_projects", "organization_id")
    op.drop_column("projects_projects", "headquarters")
    op.drop_constraint("fk_membership_organization", "tenant_memberships", type_="foreignkey")
    op.drop_index("ix_membership_organization", table_name="tenant_memberships")
    op.drop_column("tenant_memberships", "organization_id")
    op.drop_column("tenant_memberships", "headquarters")
    op.drop_index("ix_organizations_tenant", table_name="identity_organizations")
    op.drop_table("identity_organizations")
    op.drop_column("tenants", "address")
    op.drop_column("tenants", "phone")
    op.drop_column("tenants", "contact_name")
