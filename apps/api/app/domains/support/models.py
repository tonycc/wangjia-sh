from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.domains.identity.base import TenantScopedBase


class SupportTicket(TenantScopedBase):
    __tablename__ = "support_tickets"

    submitter_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("identity_users.id"), nullable=False
    )
    submitter_display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    roles: Mapped[list] = mapped_column(JSON, nullable=False)
    subject: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'replied', 'closed')",
            name="ck_support_tickets_status",
        ),
        Index("ix_support_tickets_tenant_submitter", "tenant_id", "submitter_user_id"),
        Index("ix_support_tickets_tenant_updated", "tenant_id", "updated_at"),
    )


class SupportMessage(TenantScopedBase):
    __tablename__ = "support_messages"

    ticket_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("support_tickets.id"), nullable=False
    )
    author_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("identity_users.id"), nullable=False
    )
    author_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    author_display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "author_kind IN ('user', 'staff')",
            name="ck_support_messages_author_kind",
        ),
        Index("ix_support_messages_ticket", "ticket_id", "created_at"),
    )
