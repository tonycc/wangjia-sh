from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db_session
from app.domains.identity.dependencies import (
    CurrentSubject,
    require_module,
    require_permission,
    require_subject,
)
from app.domains.support.schemas import (
    CreateSupportTicketRequest,
    SupportMessageRequest,
    SupportTicketDetail,
    SupportTicketSummary,
)
from app.domains.support.service import SupportError, SupportService

router = APIRouter(
    tags=["support"],
    dependencies=[Depends(require_module("support"))],
)

_ERROR_STATUS = {
    "NOT_FOUND": status.HTTP_404_NOT_FOUND,
    "TICKET_CLOSED": status.HTTP_409_CONFLICT,
    "INVALID_STATUS": status.HTTP_422_UNPROCESSABLE_CONTENT,
    "WRONG_SCOPE": status.HTTP_403_FORBIDDEN,
}


def get_support_service(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> SupportService:
    return SupportService(db_session)


def require_tenant_subject(
    subject: Annotated[CurrentSubject, Depends(require_subject)],
) -> CurrentSubject:
    if subject.subject_scope != "tenant" or not subject.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "WRONG_SCOPE", "message": "需要在租户内使用客服。"},
        )
    return subject


def _http_error(error: SupportError) -> HTTPException:
    return HTTPException(
        status_code=_ERROR_STATUS.get(error.code, status.HTTP_400_BAD_REQUEST),
        detail={"code": error.code, "message": str(error)},
    )


@router.post(
    "/api/v1/support/tickets",
    response_model=SupportTicketDetail,
    status_code=status.HTTP_201_CREATED,
)
def create_support_ticket(
    data: CreateSupportTicketRequest,
    subject: Annotated[CurrentSubject, Depends(require_tenant_subject)],
    service: Annotated[SupportService, Depends(get_support_service)],
) -> SupportTicketDetail:
    try:
        return service.create_ticket(subject, data)
    except SupportError as error:
        raise _http_error(error) from error


@router.get("/api/v1/support/tickets", response_model=list[SupportTicketSummary])
def list_my_support_tickets(
    subject: Annotated[CurrentSubject, Depends(require_tenant_subject)],
    service: Annotated[SupportService, Depends(get_support_service)],
) -> list[SupportTicketSummary]:
    try:
        return service.list_mine(subject)
    except SupportError as error:
        raise _http_error(error) from error


@router.get("/api/v1/support/tickets/{ticket_id}", response_model=SupportTicketDetail)
def get_my_support_ticket(
    ticket_id: str,
    subject: Annotated[CurrentSubject, Depends(require_tenant_subject)],
    service: Annotated[SupportService, Depends(get_support_service)],
) -> SupportTicketDetail:
    try:
        return service.get_mine(subject, ticket_id)
    except SupportError as error:
        raise _http_error(error) from error


@router.post(
    "/api/v1/support/tickets/{ticket_id}/messages",
    response_model=SupportTicketDetail,
)
def add_support_message(
    ticket_id: str,
    data: SupportMessageRequest,
    subject: Annotated[CurrentSubject, Depends(require_tenant_subject)],
    service: Annotated[SupportService, Depends(get_support_service)],
) -> SupportTicketDetail:
    try:
        return service.add_user_message(subject, ticket_id, data)
    except SupportError as error:
        raise _http_error(error) from error


@router.get("/api/v1/admin/support/tickets", response_model=list[SupportTicketSummary])
def list_admin_support_tickets(
    subject: Annotated[CurrentSubject, Depends(require_permission("support:reply"))],
    service: Annotated[SupportService, Depends(get_support_service)],
    status_filter: str | None = Query(default=None, alias="status"),
    role_code: str | None = None,
) -> list[SupportTicketSummary]:
    try:
        return service.list_admin(subject, status=status_filter, role_code=role_code)
    except SupportError as error:
        raise _http_error(error) from error


@router.get(
    "/api/v1/admin/support/tickets/{ticket_id}",
    response_model=SupportTicketDetail,
)
def get_admin_support_ticket(
    ticket_id: str,
    subject: Annotated[CurrentSubject, Depends(require_permission("support:reply"))],
    service: Annotated[SupportService, Depends(get_support_service)],
) -> SupportTicketDetail:
    try:
        return service.get_admin(subject, ticket_id)
    except SupportError as error:
        raise _http_error(error) from error


@router.post(
    "/api/v1/admin/support/tickets/{ticket_id}/replies",
    response_model=SupportTicketDetail,
)
def reply_support_ticket(
    ticket_id: str,
    data: SupportMessageRequest,
    subject: Annotated[CurrentSubject, Depends(require_permission("support:reply"))],
    service: Annotated[SupportService, Depends(get_support_service)],
) -> SupportTicketDetail:
    try:
        return service.reply(subject, ticket_id, data)
    except SupportError as error:
        raise _http_error(error) from error


@router.post(
    "/api/v1/admin/support/tickets/{ticket_id}/close",
    response_model=SupportTicketDetail,
)
def close_support_ticket(
    ticket_id: str,
    subject: Annotated[CurrentSubject, Depends(require_permission("support:reply"))],
    service: Annotated[SupportService, Depends(get_support_service)],
) -> SupportTicketDetail:
    try:
        return service.close(subject, ticket_id)
    except SupportError as error:
        raise _http_error(error) from error
