from fastapi import APIRouter, HTTPException, status

from app.domains.users.schemas import (
    AuthSession,
    BindPhoneRequest,
    CurrentUser,
    MockWechatLoginRequest,
)

router = APIRouter(tags=["users"])


@router.post("/api/v1/auth/mock-wechat-login", response_model=AuthSession)
def mock_wechat_login(_: MockWechatLoginRequest) -> AuthSession:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED)


@router.post("/api/v1/users/me/phone", response_model=CurrentUser)
def bind_phone(_: BindPhoneRequest) -> CurrentUser:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED)


@router.get("/api/v1/admin/users", response_model=list[CurrentUser])
def list_admin_users() -> list[CurrentUser]:
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED)
