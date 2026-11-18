"""项目关联设计供应商。

已有项目默认不关联。回滚去掉这一列。

Revision ID: 261117_project_design_supplier
Revises: 261116_supplier_account_admin
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "261117_project_design_supplier"
down_revision: str | None = "261116_supplier_account_admin"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "projects_projects",
        sa.Column("design_supplier_id", sa.String(length=36), nullable=True),
    )
    op.create_index(
        "ix_projects_design_supplier",
        "projects_projects",
        ["tenant_id", "design_supplier_id"],
    )
    op.create_foreign_key(
        "fk_projects_design_supplier",
        "projects_projects",
        "brand_parties",
        ["design_supplier_id"],
        ["id"],
    )


def downgrade() -> None:
    op.drop_constraint("fk_projects_design_supplier", "projects_projects", type_="foreignkey")
    op.drop_index("ix_projects_design_supplier", table_name="projects_projects")
    op.drop_column("projects_projects", "design_supplier_id")
