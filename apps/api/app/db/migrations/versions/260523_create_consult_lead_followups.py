"""create consult lead followups

Revision ID: 260523_lead_followups
Revises: 260518_render_job_queued
Create Date: 2026-05-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260523_lead_followups"
down_revision: str | None = "260518_render_job_queued"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "consult_lead_followups",
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("lead_id", sa.String(length=36), nullable=False),
        sa.Column("operator_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["lead_id"], ["consult_leads.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_consult_lead_followups_tenant_lead_created",
        "consult_lead_followups",
        ["tenant_id", "lead_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_consult_lead_followups_tenant_lead_created",
        table_name="consult_lead_followups",
    )
    op.drop_table("consult_lead_followups")
