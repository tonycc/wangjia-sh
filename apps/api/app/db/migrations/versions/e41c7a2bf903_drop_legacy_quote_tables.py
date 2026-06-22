"""drop legacy quote tables

Revision ID: e41c7a2bf903
Revises: d12afcb6a410
Create Date: 2026-06-22 03:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e41c7a2bf903"
down_revision: str | None = "d12afcb6a410"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_table("quotes_bom_items")
    op.drop_table("quotes_scenes")
    op.drop_table("quotes_imports")
    op.drop_table("quotes_exports")
    op.drop_table("quotes_projects")


def downgrade() -> None:
    op.create_table(
        "quotes_projects",
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=256), nullable=False),
        sa.Column("client_name", sa.String(length=256), nullable=False),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        *_audited_columns(),
        sa.UniqueConstraint("tenant_id", "code", name="uq_quotes_projects_tenant_code"),
    )
    op.create_table(
        "quotes_exports",
        sa.Column("quote_project_id", sa.String(length=36), nullable=False),
        sa.Column("format", sa.String(length=16), nullable=False),
        sa.Column("template", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("file_object_id", sa.String(length=256)),
        sa.Column("error_message", sa.Text()),
        sa.Column("celery_task_id", sa.String(length=128)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        *_audited_columns(),
        sa.ForeignKeyConstraint(["quote_project_id"], ["quotes_projects.id"]),
    )
    op.create_table(
        "quotes_imports",
        sa.Column("quote_project_id", sa.String(length=36), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("protocol_version", sa.String(length=16), nullable=False),
        sa.Column("plugin_version", sa.String(length=32), nullable=False),
        sa.Column("su_version", sa.String(length=32), nullable=False),
        *_audited_columns(),
        sa.ForeignKeyConstraint(["quote_project_id"], ["quotes_projects.id"]),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_quotes_imports_tenant_idemkey"),
    )
    op.create_table(
        "quotes_scenes",
        sa.Column("import_id", sa.String(length=36), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=256), nullable=False),
        sa.Column("area_m2", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        *_audited_columns(),
        sa.ForeignKeyConstraint(["import_id"], ["quotes_imports.id"]),
    )
    op.create_table(
        "quotes_bom_items",
        sa.Column("scene_id", sa.String(length=36), nullable=False),
        sa.Column("import_id", sa.String(length=36), nullable=False),
        sa.Column("surface_type", sa.String(length=32), nullable=False),
        sa.Column("material_tag", sa.String(length=128), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column("unit", sa.String(length=16), nullable=False),
        sa.Column("mapped_sku_id", sa.String(length=36)),
        sa.Column("sku_code_snapshot", sa.String(length=64)),
        sa.Column("sku_name_snapshot", sa.String(length=256)),
        sa.Column("brand_name_snapshot", sa.String(length=128)),
        sa.Column("unit_price_snapshot", sa.Numeric(precision=12, scale=2)),
        sa.Column("price_list_id_snapshot", sa.String(length=36)),
        sa.Column("notes", sa.Text()),
        *_audited_columns(),
        sa.ForeignKeyConstraint(["scene_id"], ["quotes_scenes.id"]),
        sa.ForeignKeyConstraint(["import_id"], ["quotes_imports.id"]),
    )


def _audited_columns() -> tuple[sa.Column, ...]:
    return (
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36)),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("version", sa.Integer(), nullable=False),
    )
