from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.identity.base import now_utc
from app.domains.identity.dependencies import CurrentSubject
from app.domains.identity.models import IdentityUser, Role
from app.domains.support.models import SupportMessage, SupportTicket
from app.domains.support.schemas import (
    CreateSupportTicketRequest,
    SupportMessageRequest,
    SupportMessageResponse,
    SupportRoleLabel,
    SupportTicketDetail,
    SupportTicketSummary,
)

_TICKET_LIMIT = 200


class SupportError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class SupportService:
    def __init__(self, db_session: Session) -> None:
        self.db = db_session

    def create_ticket(
        self,
        subject: CurrentSubject,
        data: CreateSupportTicketRequest,
    ) -> SupportTicketDetail:
        ticket = SupportTicket(
            id=str(uuid4()),
            tenant_id=self._tenant_id(subject),
            submitter_user_id=subject.identity_user_id,
            submitter_display_name=self._display_name(subject.identity_user_id, "用户"),
            roles=self._role_snapshot(subject),
            subject=data.subject,
            status="pending",
            created_by=subject.identity_user_id,
            updated_by=subject.identity_user_id,
        )
        self.db.add(ticket)
        self.db.flush()
        self._add_message(ticket, subject, "user", data.body)
        return self._detail(ticket)

    def list_mine(self, subject: CurrentSubject) -> list[SupportTicketSummary]:
        rows = self._tickets_for_tenant(self._tenant_id(subject))
        own = [row for row in rows if row.submitter_user_id == subject.identity_user_id]
        return [self._summary(row) for row in own[:_TICKET_LIMIT]]

    def get_mine(self, subject: CurrentSubject, ticket_id: str) -> SupportTicketDetail:
        ticket = self._owned_ticket(subject, ticket_id)
        return self._detail(ticket)

    def add_user_message(
        self,
        subject: CurrentSubject,
        ticket_id: str,
        data: SupportMessageRequest,
    ) -> SupportTicketDetail:
        ticket = self._owned_ticket(subject, ticket_id)
        self._ensure_open(ticket)
        self._add_message(ticket, subject, "user", data.body)
        ticket.status = "pending"
        ticket.updated_at = now_utc()
        ticket.updated_by = subject.identity_user_id
        self.db.flush()
        return self._detail(ticket)

    def list_admin(
        self,
        subject: CurrentSubject,
        *,
        status: str | None,
        role_code: str | None,
    ) -> list[SupportTicketSummary]:
        if status is not None and status not in {"pending", "replied", "closed"}:
            raise SupportError("INVALID_STATUS", "状态筛选无效。")
        rows = self._tickets_for_tenant(self._tenant_id(subject))
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if role_code:
            rows = [row for row in rows if self._has_role(row, role_code)]
        return [self._summary(row) for row in rows[:_TICKET_LIMIT]]

    def get_admin(self, subject: CurrentSubject, ticket_id: str) -> SupportTicketDetail:
        return self._detail(self._tenant_ticket(subject, ticket_id))

    def reply(
        self,
        subject: CurrentSubject,
        ticket_id: str,
        data: SupportMessageRequest,
    ) -> SupportTicketDetail:
        ticket = self._tenant_ticket(subject, ticket_id)
        self._ensure_open(ticket)
        self._add_message(ticket, subject, "staff", data.body)
        ticket.status = "replied"
        ticket.updated_at = now_utc()
        ticket.updated_by = subject.identity_user_id
        self.db.flush()
        return self._detail(ticket)

    def close(self, subject: CurrentSubject, ticket_id: str) -> SupportTicketDetail:
        ticket = self._tenant_ticket(subject, ticket_id)
        if ticket.status != "closed":
            ticket.status = "closed"
            ticket.updated_at = now_utc()
            ticket.updated_by = subject.identity_user_id
            self.db.flush()
        return self._detail(ticket)

    def _tenant_id(self, subject: CurrentSubject) -> str:
        if not subject.tenant_id:
            raise SupportError("WRONG_SCOPE", "需要在租户内使用客服。")
        return subject.tenant_id

    def _tickets_for_tenant(self, tenant_id: str) -> list[SupportTicket]:
        return list(
            self.db.scalars(
                select(SupportTicket)
                .where(
                    SupportTicket.tenant_id == tenant_id,
                    SupportTicket.deleted_at.is_(None),
                )
                .order_by(SupportTicket.updated_at.desc(), SupportTicket.id.desc())
            ).all()
        )

    def _owned_ticket(self, subject: CurrentSubject, ticket_id: str) -> SupportTicket:
        ticket = self._tenant_ticket(subject, ticket_id)
        if ticket.submitter_user_id != subject.identity_user_id:
            raise SupportError("NOT_FOUND", "工单不存在。")
        return ticket

    def _tenant_ticket(self, subject: CurrentSubject, ticket_id: str) -> SupportTicket:
        ticket = self.db.get(SupportTicket, ticket_id)
        if (
            ticket is None
            or ticket.deleted_at is not None
            or ticket.tenant_id != self._tenant_id(subject)
        ):
            raise SupportError("NOT_FOUND", "工单不存在。")
        return ticket

    def _ensure_open(self, ticket: SupportTicket) -> None:
        if ticket.status == "closed":
            raise SupportError("TICKET_CLOSED", "工单已关闭，不能再回复。")

    def _add_message(
        self,
        ticket: SupportTicket,
        subject: CurrentSubject,
        kind: str,
        body: str,
    ) -> None:
        fallback = "客服" if kind == "staff" else ticket.submitter_display_name
        self.db.add(
            SupportMessage(
                id=str(uuid4()),
                tenant_id=ticket.tenant_id,
                ticket_id=ticket.id,
                author_user_id=subject.identity_user_id,
                author_kind=kind,
                author_display_name=self._display_name(subject.identity_user_id, fallback),
                body=body,
                created_by=subject.identity_user_id,
                updated_by=subject.identity_user_id,
            )
        )
        self.db.flush()

    def _display_name(self, user_id: str, fallback: str) -> str:
        user = self.db.get(IdentityUser, user_id)
        if user is None or user.deleted_at is not None:
            return fallback
        name = (user.display_name or "").strip()
        return name or fallback

    def _role_snapshot(self, subject: CurrentSubject) -> list[dict[str, str]]:
        codes: list[str] = []
        for code in subject.roles:
            if code and code not in codes:
                codes.append(code)
        if not codes:
            return [{"code": "unassigned", "name": "未分配角色"}]
        rows = list(
            self.db.scalars(
                select(Role).where(
                    Role.code.in_(codes),
                    Role.deleted_at.is_(None),
                    (Role.tenant_id.is_(None)) | (Role.tenant_id == subject.tenant_id),
                )
            ).all()
        )
        tenant_names = {
            role.code: role.name for role in rows if role.tenant_id == subject.tenant_id
        }
        platform_names = {role.code: role.name for role in rows if role.tenant_id is None}
        return [
            {
                "code": code,
                "name": tenant_names.get(code) or platform_names.get(code) or code,
            }
            for code in codes
        ]

    def _has_role(self, ticket: SupportTicket, role_code: str) -> bool:
        return any(
            isinstance(item, dict) and item.get("code") == role_code for item in ticket.roles or []
        )

    def _messages(self, ticket_id: str) -> list[SupportMessage]:
        return list(
            self.db.scalars(
                select(SupportMessage)
                .where(
                    SupportMessage.ticket_id == ticket_id,
                    SupportMessage.deleted_at.is_(None),
                )
                .order_by(SupportMessage.created_at.asc(), SupportMessage.id.asc())
            ).all()
        )

    def _summary(self, ticket: SupportTicket) -> SupportTicketSummary:
        return SupportTicketSummary(
            id=ticket.id,
            subject=ticket.subject,
            status=ticket.status,
            submitter_user_id=ticket.submitter_user_id,
            submitter_display_name=ticket.submitter_display_name,
            roles=[
                SupportRoleLabel(code=str(item.get("code", "")), name=str(item.get("name", "")))
                for item in ticket.roles or []
                if isinstance(item, dict)
            ],
            created_at=ticket.created_at,
            updated_at=ticket.updated_at,
        )

    def _detail(self, ticket: SupportTicket) -> SupportTicketDetail:
        summary = self._summary(ticket)
        return SupportTicketDetail(
            **summary.model_dump(),
            messages=[
                SupportMessageResponse(
                    id=message.id,
                    author_kind=message.author_kind,
                    author_display_name=message.author_display_name,
                    body=message.body,
                    created_at=message.created_at,
                )
                for message in self._messages(ticket.id)
            ],
        )
