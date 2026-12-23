from typing import Annotated
from uuid import uuid4

import jwt
from fastapi import Depends, Header, HTTPException, status

from app.core.config import Settings, get_settings
from app.core.token_blocklist import is_token_revoked
from app.domains.identity.jwt_utils import decode_access_token, encode_access_token

# C 端小程序会话 token 复用 identity 域 JWT 基建,以独立 subject_scope
# 与 B 端 identity token(tenant/platform)硬隔离,双向不可互换。
WECHAT_CLIENT_ID = "wechat-miniapp"
WECHAT_CLIENT_TYPE = "wechat_miniapp"
WECHAT_SUBJECT_SCOPE = "consumer"


# C 端户型编辑网站的会话，只存在 Cookie 中，与上面的小程序会话互不通用。
PLAN_WEB_CLIENT_ID = "plan-web"
PLAN_WEB_CLIENT_TYPE = "plan_web"
PLAN_WEB_SUBJECT_SCOPE = "plan_web"


def create_plan_web_session_token(user_id: str, session_version: int, settings: Settings) -> str:
    return encode_access_token(
        subject_id=user_id,
        tenant_id=None,
        membership_id=None,
        session_id=str(uuid4()),
        client_id=PLAN_WEB_CLIENT_ID,
        client_type=PLAN_WEB_CLIENT_TYPE,
        subject_scope=PLAN_WEB_SUBJECT_SCOPE,
        roles=[],
        permissions=[],
        permission_version=session_version,
        expires_minutes=settings.plan_web_session_expire_days * 24 * 60,
        settings=settings,
    )


def create_session_token(user_id: str, settings: Settings | None = None) -> str:
    if settings is None:
        settings = get_settings()
    return encode_access_token(
        subject_id=user_id,
        tenant_id=None,
        membership_id=None,
        session_id=str(uuid4()),
        client_id=WECHAT_CLIENT_ID,
        client_type=WECHAT_CLIENT_TYPE,
        subject_scope=WECHAT_SUBJECT_SCOPE,
        roles=[],
        permissions=[],
        permission_version=1,
        expires_minutes=settings.wechat_session_token_expire_minutes,
        settings=settings,
    )


def get_current_user_id(
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    settings: Annotated[Settings | None, Depends(get_settings)] = None,
) -> str:
    token = _extract_bearer_token(authorization)
    if token is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    try:
        claims = decode_access_token(token, settings)
    except jwt.InvalidTokenError as error:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED) from error

    if claims.get("subject_scope") != WECHAT_SUBJECT_SCOPE:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    session_id = claims.get("session_id")
    if session_id and is_token_revoked(session_id):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    user_id = claims.get("sub")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    return user_id


def get_current_session_claims(
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    settings: Annotated[Settings | None, Depends(get_settings)] = None,
) -> dict:
    token = _extract_bearer_token(authorization)
    if token is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    try:
        claims = decode_access_token(token, settings)
    except jwt.InvalidTokenError as error:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED) from error
    if claims.get("subject_scope") != WECHAT_SUBJECT_SCOPE:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    return claims


def _extract_bearer_token(authorization: str | None) -> str | None:
    if authorization is None:
        return None

    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None

    return token
