from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db_session
from app.domains.users.schemas import (
    AuthSession,
    BindPhoneRequest,
    CurrentUser,
    MockWechatLoginRequest,
)
from app.domains.users.service import UserNotFoundError, UserService

router = APIRouter(tags=["users"])


def get_user_service(db_session: Annotated[Session, Depends(get_db_session)]) -> UserService:
    return UserService(db_session=db_session)


@router.post("/api/v1/auth/mock-wechat-login", response_model=AuthSession)
def mock_wechat_login(
    request: MockWechatLoginRequest,
    service: Annotated[UserService, Depends(get_user_service)],
) -> AuthSession:
    return service.mock_wechat_login(request.openid)


@router.post("/api/v1/users/me/phone", response_model=CurrentUser)
def bind_phone(
    request: BindPhoneRequest,
    service: Annotated[UserService, Depends(get_user_service)],
    mock_user_id: Annotated[str | None, Header(alias="X-Mock-User-Id")] = None,
) -> CurrentUser:
    if mock_user_id is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    try:
        return service.bind_phone(mock_user_id, request.phone)
    except UserNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error


@router.get("/api/v1/admin/users", response_model=list[CurrentUser])
def list_admin_users() -> list[CurrentUser]:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED)
