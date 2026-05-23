from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import get_current_user_id, require_admin_token
from app.db.session import get_db_session
from app.domains.users.schemas import (
    AdminUserDetail,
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
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> CurrentUser:
    try:
        return service.bind_phone(current_user_id, request.phone)
    except UserNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error


@router.post("/api/v1/users/me/phone/wechat", response_model=CurrentUser)
def bind_wechat_phone(
    request: WechatPhoneBindRequest,
    service: Annotated[UserService, Depends(get_user_service)],
    wechat_client: Annotated[WechatClient, Depends(get_wechat_client)],
    current_user_id: Annotated[str, Depends(get_current_user_id)] = "",
) -> CurrentUser:
    try:
        identity = wechat_client.exchange_phone_code(request.code)
    except WechatClientError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="手机号授权失败",
        ) from error
    try:
        return service.bind_wechat_phone(current_user_id, identity.phone)
    except UserNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error


@router.get("/api/v1/admin/users", response_model=list[CurrentUser])
def list_admin_users(
    service: Annotated[UserService, Depends(get_user_service)],
    _admin: Annotated[None, Depends(require_admin_token)] = None,
) -> list[CurrentUser]:
    return service.list_admin_users()


@router.get("/api/v1/admin/users/{user_id}", response_model=AdminUserDetail)
def get_admin_user(
    user_id: str,
    service: Annotated[UserService, Depends(get_user_service)],
    _admin: Annotated[None, Depends(require_admin_token)] = None,
) -> AdminUserDetail:
    try:
        return service.get_admin_user_detail(user_id)
    except UserNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error
