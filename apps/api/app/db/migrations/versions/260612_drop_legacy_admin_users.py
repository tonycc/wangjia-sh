"""drop legacy admin_users, admin_sessions, admin_audit_events tables

Revision ID: 260612_drop_legacy_admin
Revises: 260612_username_unique
Create Date: 2026-06-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260612_drop_legacy_admin"
down_revision: str | None = "260612_username_unique"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Drop FK + rename column on admin_configs
    op.drop_constraint(
        "admin_configs_updated_by_admin_user_id_fkey",
        "admin_configs",
        type_="foreignkey",
    )
    op.alter_column(
        "admin_configs",
        "updated_by_admin_user_id",
        new_column_name="updated_by_identity_user_id",
    )

    # 2. Drop dependent tables (order matters: children first)
    op.drop_index("ix_admin_audit_events_action_target", table_name="admin_audit_events")
    op.drop_index("ix_admin_audit_events_tenant_created", table_name="admin_audit_events")
    op.drop_table("admin_audit_events")

    op.drop_index("ix_admin_sessions_admin_user_expires", table_name="admin_sessions")
    op.drop_table("admin_sessions")

    op.drop_index("ix_admin_users_tenant_role", table_name="admin_users")
    op.drop_table("admin_users")


def downgrade() -> None:
    # Recreate admin_users
    op.create_table(
        "admin_users",
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "username", name="uq_admin_users_tenant_username"),
    )
    op.create_index("ix_admin_users_tenant_role", "admin_users", ["tenant_id", "role"])

    # Recreate admin_sessions
    op.create_table(
        "admin_sessions",
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("admin_user_id", sa.String(length=36), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["admin_user_id"], ["admin_users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_admin_sessions_token_hash"),
    )
    op.create_index(
        "ix_admin_sessions_admin_user_expires",
        "admin_sessions",
        ["admin_user_id", "expires_at"],
    )

    # Recreate admin_audit_events
    op.create_table(
        "admin_audit_events",
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("admin_user_id", sa.String(length=36), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("target_type", sa.String(length=64), nullable=False),
        sa.Column("target_id", sa.String(length=128), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["admin_user_id"], ["admin_users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_admin_audit_events_tenant_created",
        "admin_audit_events",
        ["tenant_id", "created_at"],
    )
    op.create_index(
        "ix_admin_audit_events_action_target",
        "admin_audit_events",
        ["action", "target_type", "target_id"],
    )

    # Restore FK on admin_configs
    op.alter_column(
        "admin_configs",
        "updated_by_identity_user_id",
        new_column_name="updated_by_admin_user_id",
    )
    op.create_foreign_key(
        "admin_configs_updated_by_admin_user_id_fkey",
        "admin_configs",
        "admin_users",
        ["updated_by_admin_user_id"],
        ["id"],
    )
