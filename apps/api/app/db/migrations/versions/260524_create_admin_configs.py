"""create admin configs

Revision ID: 260524_admin_configs
Revises: 260524_admin_auth_audit
Create Date: 2026-05-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260524_admin_configs"
down_revision: str | None = "260524_admin_auth_audit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "admin_configs",
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value_json", sa.JSON(), nullable=False),
        sa.Column("updated_by_admin_user_id", sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(["updated_by_admin_user_id"], ["admin_users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "key", name="uq_admin_configs_tenant_key"),
    )
    op.create_index("ix_admin_configs_tenant_key", "admin_configs", ["tenant_id", "key"])


def downgrade() -> None:
    op.drop_index("ix_admin_configs_tenant_key", table_name="admin_configs")
    op.drop_table("admin_configs")
