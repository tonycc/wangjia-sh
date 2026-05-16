from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db_session
from app.domains.users.schemas import (
    AuthSession,
    BindPhoneRequest,
    CurrentUser,
    MockWechatLoginRequest,
    WechatLoginRequest,
    WechatPhoneBindRequest,
)
from app.domains.users.service import UserNotFoundError, UserService
from app.integrations.wechat.client import MockWechatClient, WechatClient, WechatClientError

router = APIRouter(tags=["users"])


def get_user_service(db_session: Annotated[Session, Depends(get_db_session)]) -> UserService:
    return UserService(db_session=db_session)


def get_wechat_client(settings: Annotated[Settings, Depends(get_settings)]) -> WechatClient:
    if settings.wechat_mock_mode:
        return MockWechatClient()
    return WechatClient(
        app_id=settings.wechat_app_id,
        app_secret=settings.wechat_app_secret,
    )


@router.post("/api/v1/auth/mock-wechat-login", response_model=AuthSession)
def mock_wechat_login(
    request: MockWechatLoginRequest,
    service: Annotated[UserService, Depends(get_user_service)],
) -> AuthSession:
    return service.mock_wechat_login(request.openid)


@router.post("/api/v1/auth/wechat-login", response_model=AuthSession)
def wechat_login(
    request: WechatLoginRequest,
    service: Annotated[UserService, Depends(get_user_service)],
    wechat_client: Annotated[WechatClient, Depends(get_wechat_client)],
) -> AuthSession:
    try:
        identity = wechat_client.exchange_login_code(request.code)
    except WechatClientError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="微信登录失败",
        ) from error
    return service.wechat_login(identity.openid)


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


@router.post("/api/v1/users/me/phone/wechat", response_model=CurrentUser)
def bind_wechat_phone(
    request: WechatPhoneBindRequest,
    service: Annotated[UserService, Depends(get_user_service)],
    wechat_client: Annotated[WechatClient, Depends(get_wechat_client)],
    mock_user_id: Annotated[str | None, Header(alias="X-Mock-User-Id")] = None,
) -> CurrentUser:
    if mock_user_id is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    try:
        identity = wechat_client.exchange_phone_code(request.code)
    except WechatClientError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="手机号授权失败",
        ) from error
    try:
        return service.bind_wechat_phone(mock_user_id, identity.phone)
    except UserNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error


@router.get("/api/v1/admin/users", response_model=list[CurrentUser])
def list_admin_users() -> list[CurrentUser]:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED)
