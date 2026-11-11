"""把系统角色 tenant-admin 的显示名改为企业管理员。

角色代码不变。已有数据库里的「租户管理员」或「公司管理员」都会改成「企业管理员」。

Revision ID: 261105_enterprise_admin_name
Revises: 261104_role_overrides
"""

from alembic import op

revision = "261105_enterprise_admin_name"
down_revision = "261104_role_overrides"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE roles
        SET name = '企业管理员',
            description = '管理本企业的成员与角色'
        WHERE code = 'tenant-admin'
          AND tenant_id IS NULL
          AND deleted_at IS NULL
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE roles
        SET name = '租户管理员',
            description = '租户内的组织管理员，只管成员与角色'
        WHERE code = 'tenant-admin'
          AND tenant_id IS NULL
          AND deleted_at IS NULL
        """
    )
