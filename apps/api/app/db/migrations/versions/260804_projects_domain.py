"""create project management and project product library tables

Revision ID: 260804_projects_domain
Revises: 260803_floorplan_wall_lineage
Create Date: 2026-08-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260804_projects_domain"
down_revision: str | None = "260803_floorplan_wall_lineage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "projects_projects",
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("client_name", sa.String(length=128), nullable=False),
        sa.Column("address", sa.String(length=255), nullable=False),
        sa.Column("designer_name", sa.String(length=128), nullable=False),
        sa.Column("phone", sa.String(length=32), nullable=False),
        sa.Column("remark", sa.Text(), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "code", name="uq_projects_tenant_code"),
    )
    op.create_index(
        "ix_projects_projects_tenant_id",
        "projects_projects",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_projects_tenant_updated",
        "projects_projects",
        ["tenant_id", "updated_at"],
        unique=False,
    )
    op.create_table(
        "projects_project_products",
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("product_id", sa.String(length=36), nullable=False),
        sa.Column("project_product_code", sa.String(length=64), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects_projects.id"]),
        sa.ForeignKeyConstraint(["product_id"], ["materials_products.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_projects_project_products_tenant_id",
        "projects_project_products",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_project_products_tenant_project",
        "projects_project_products",
        ["tenant_id", "project_id"],
        unique=False,
    )
    op.create_index(
        "uq_project_products_active_product",
        "projects_project_products",
        ["tenant_id", "project_id", "product_id"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
        sqlite_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "uq_project_products_active_code",
        "projects_project_products",
        ["tenant_id", "project_id", "project_product_code"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL AND project_product_code <> ''"),
        sqlite_where=sa.text("deleted_at IS NULL AND project_product_code <> ''"),
    )


def downgrade() -> None:
    op.drop_index("uq_project_products_active_code", table_name="projects_project_products")
    op.drop_index("uq_project_products_active_product", table_name="projects_project_products")
    op.drop_index("ix_project_products_tenant_project", table_name="projects_project_products")
    op.drop_index(
        "ix_projects_project_products_tenant_id",
        table_name="projects_project_products",
    )
    op.drop_table("projects_project_products")
    op.drop_index("ix_projects_tenant_updated", table_name="projects_projects")
    op.drop_index("ix_projects_projects_tenant_id", table_name="projects_projects")
    op.drop_table("projects_projects")
