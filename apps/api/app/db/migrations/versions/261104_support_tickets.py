"""客服工单与对话消息。

Revision ID: 261104_support_tickets
Revises: 261103_org_project_ops

回滚删除客服消息和工单。已有提问与回复会一并删除。
"""

import sqlalchemy as sa
from alembic import op

revision = "261104_support_tickets"
down_revision = "261103_org_project_ops"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "support_tickets",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("submitter_user_id", sa.String(length=36), nullable=False),
        sa.Column("submitter_display_name", sa.String(length=128), nullable=False),
        sa.Column("roles", sa.JSON(), nullable=False),
        sa.Column("subject", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'replied', 'closed')",
            name="ck_support_tickets_status",
        ),
        sa.ForeignKeyConstraint(["submitter_user_id"], ["identity_users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_support_tickets_tenant_id", "support_tickets", ["tenant_id"])
    op.create_index(
        "ix_support_tickets_tenant_submitter",
        "support_tickets",
        ["tenant_id", "submitter_user_id"],
    )
    op.create_index(
        "ix_support_tickets_tenant_updated",
        "support_tickets",
        ["tenant_id", "updated_at"],
    )
    op.create_table(
        "support_messages",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("ticket_id", sa.String(length=36), nullable=False),
        sa.Column("author_user_id", sa.String(length=36), nullable=False),
        sa.Column("author_kind", sa.String(length=16), nullable=False),
        sa.Column("author_display_name", sa.String(length=128), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "author_kind IN ('user', 'staff')",
            name="ck_support_messages_author_kind",
        ),
        sa.ForeignKeyConstraint(["author_user_id"], ["identity_users.id"]),
        sa.ForeignKeyConstraint(["ticket_id"], ["support_tickets.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_support_messages_tenant_id", "support_messages", ["tenant_id"])
    op.create_index(
        "ix_support_messages_ticket",
        "support_messages",
        ["ticket_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_support_messages_ticket", table_name="support_messages")
    op.drop_index("ix_support_messages_tenant_id", table_name="support_messages")
    op.drop_table("support_messages")
    op.drop_index("ix_support_tickets_tenant_updated", table_name="support_tickets")
    op.drop_index("ix_support_tickets_tenant_submitter", table_name="support_tickets")
    op.drop_index("ix_support_tickets_tenant_id", table_name="support_tickets")
    op.drop_table("support_tickets")
