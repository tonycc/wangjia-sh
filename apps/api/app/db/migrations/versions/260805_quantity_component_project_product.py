"""associate quantity components with project products

Revision ID: 260805_qty_project_product
Revises: 260804_projects_domain
Create Date: 2026-08-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260805_qty_project_product"
down_revision: str | None = "260804_projects_domain"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("quantities_components") as batch_op:
        batch_op.add_column(
            sa.Column("project_product_id", sa.String(length=36), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_quantities_components_project_product",
            "projects_project_products",
            ["project_product_id"],
            ["id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("quantities_components") as batch_op:
        batch_op.drop_constraint(
            "fk_quantities_components_project_product",
            type_="foreignkey",
        )
        batch_op.drop_column("project_product_id")
