from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import log_event
from app.core.runtime_config import get_effective_config
from app.core.security import get_current_session_claims, get_current_user_id
from app.core.token_blocklist import revoke_token
from app.db.session import get_db_session
from app.domains.users.schemas import (
    AuthSession,
    CurrentUser,
    WechatLoginRequest,
    WechatPhoneBindRequest,
)
from app.domains.users.service import UserNotFoundError, UserService
from app.integrations.wechat.client import WechatClient, WechatClientError

router = APIRouter(tags=["users"])


def get_user_service(db_session: Annotated[Session, Depends(get_db_session)]) -> UserService:
    return UserService(db_session=db_session)


def get_wechat_client(
    db_session: Annotated[Session, Depends(get_db_session)],
) -> WechatClient:
    settings = get_effective_config(db_session)
    return WechatClient(
        app_id=settings.wechat_app_id,
        app_secret=settings.wechat_app_secret,
    )


@router.post("/api/v1/auth/wechat-login", response_model=AuthSession)
def wechat_login(
    request: WechatLoginRequest,
    service: Annotated[UserService, Depends(get_user_service)],
    wechat_client: Annotated[WechatClient, Depends(get_wechat_client)],
) -> AuthSession:
    try:
        identity = wechat_client.exchange_login_code(request.code)
    except WechatClientError as error:
        log_event(
            "auth.wechat_login.failed",
            error_code=error.__class__.__name__,
            reason=str(error),
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="微信登录失败",
        ) from error
    return service.wechat_login(identity.openid)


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
        log_event(
            "auth.wechat_phone_bind.failed",
            user_id=current_user_id or None,
            error_code=error.__class__.__name__,
            reason=str(error),
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="手机号授权失败",
        ) from error
    try:
        return service.bind_wechat_phone(current_user_id, identity.phone)
    except UserNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error


@router.post("/api/v1/auth/consumer-logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    claims: Annotated[dict, Depends(get_current_session_claims)],
) -> None:
    session_id = claims.get("session_id")
    exp = claims.get("exp", 0)
    if session_id:
        import time

        ttl = max(int(exp - time.time()), 0)
        if ttl > 0:
            revoke_token(session_id, ttl)


class DevLoginRequest(BaseModel):
    openid: str = Field(default="dev-test-user", min_length=1)
    phone: str | None = Field(default="13800000000")


@router.post("/api/v1/auth/dev-login", response_model=AuthSession)
def dev_login(
    request: DevLoginRequest,
    service: Annotated[UserService, Depends(get_user_service)],
) -> AuthSession:
    if get_settings().environment != "local":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    session = service.wechat_login(request.openid)
    if request.phone and not session.phone_bound:
        service.bind_wechat_phone(session.user_id, request.phone)
        session = AuthSession(
            user_id=session.user_id,
            session_token=session.session_token,
            phone_bound=True,
        )
    return session
