"""add platform_user_roles binding table

Designates platform administrators. Platform subjects are membership-less, so
their role grants cannot live in tenant_membership_roles; this table is the
only mechanism that grants platform-scope roles to an identity_user.

Revision ID: 260618_platform_user_roles
Revises: 260614_scene_room_id
Create Date: 2026-06-18 00:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "260618_platform_user_roles"
down_revision: str | None = "260614_scene_room_id"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "platform_user_roles",
        sa.Column("identity_user_id", sa.String(length=36), nullable=False),
        sa.Column("role_id", sa.String(length=36), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["identity_user_id"], ["identity_users.id"]),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "identity_user_id", "role_id", name="uq_platform_user_role"
        ),
    )
    op.create_index(
        "ix_platform_user_role_user",
        "platform_user_roles",
        ["identity_user_id"],
    )
    op.create_index(
        "ix_platform_user_role_role",
        "platform_user_roles",
        ["role_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_platform_user_role_role", table_name="platform_user_roles")
    op.drop_index("ix_platform_user_role_user", table_name="platform_user_roles")
    op.drop_table("platform_user_roles")
