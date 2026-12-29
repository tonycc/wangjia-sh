import ipaddress
import logging
from dataclasses import dataclass
from typing import Annotated, Protocol

import jwt
from fastapi import Cookie, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.runtime_config import get_effective_config
from app.core.security import PLAN_WEB_SUBJECT_SCOPE
from app.core.tenancy import resolve_plan_web_tenant_context
from app.core.token_blocklist import is_token_revoked
from app.db.models import User
from app.db.session import get_db_session
from app.domains.identity.jwt_utils import decode_access_token
from app.domains.plan_web.errors import session_expired
from app.integrations.tencent_cloud.client import (
    TencentCaptchaVerifier,
    TencentCloudClient,
    TencentSmsSender,
)

logger = logging.getLogger(__name__)
SESSION_COOKIE = "plan_web_session"


class SmsSender(Protocol):
    def send_code(self, phone: str, code: str) -> None: ...


class CaptchaVerifier(Protocol):
    def verify(self, *, ticket: str, randstr: str, user_ip: str) -> bool: ...


class LocalSmsSender:
    """本地环境不发短信。用 warning 级别，默认日志配置下才会输出。"""

    def send_code(self, phone: str, code: str) -> None:
        logger.warning("本地短信验证码 phone=%s code=%s", phone, code)


class LocalCaptchaVerifier:
    def verify(self, *, ticket: str, randstr: str, user_ip: str) -> bool:
        return True


@dataclass(frozen=True, slots=True)
class PlanWebSession:
    user: User
    session_id: str
    expires_at: int


def get_plan_web_settings(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Settings:
    tenant_id = resolve_plan_web_tenant_context(db_session, settings).tenant_id
    return get_effective_config(db_session, tenant_id, base_settings=settings)


def require_plan_web_enabled(
    settings: Annotated[Settings, Depends(get_plan_web_settings)],
) -> None:
    if not settings.plan_web_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)


def _tencent_client(settings: Settings) -> TencentCloudClient:
    return TencentCloudClient(
        secret_id=settings.plan_web_tencent_secret_id or "",
        secret_key=settings.plan_web_tencent_secret_key or "",
    )


def get_sms_sender(
    settings: Annotated[Settings, Depends(get_plan_web_settings)],
) -> SmsSender:
    if settings.environment == "local" or settings.plan_web_sms_mock_code:
        return LocalSmsSender()
    return TencentSmsSender(
        _tencent_client(settings),
        region=settings.plan_web_sms_region,
        sdk_app_id=settings.plan_web_sms_sdk_app_id or "",
        sign_name=settings.plan_web_sms_sign_name or "",
        template_id=settings.plan_web_sms_template_id or "",
    )


def get_captcha_verifier(
    settings: Annotated[Settings, Depends(get_plan_web_settings)],
) -> CaptchaVerifier:
    if settings.environment == "local" or (
        settings.plan_web_sms_mock_code and not settings.plan_web_captcha_app_id
    ):
        return LocalCaptchaVerifier()
    return TencentCaptchaVerifier(
        _tencent_client(settings),
        app_id=settings.plan_web_captcha_app_id or 0,
        app_secret_key=settings.plan_web_captcha_app_secret_key or "",
    )


def get_client_ip(request: Request) -> str:
    """接口只经 nginx 对外，X-Real-IP 由 nginx 覆盖写入，客户端无法伪造。"""
    fallback = request.client.host if request.client else "unknown"
    try:
        return str(ipaddress.ip_address(request.headers.get("X-Real-IP", "").strip()))
    except ValueError:
        return fallback


def read_session_claims(token: str | None, settings: Settings) -> dict | None:
    if not token:
        return None
    try:
        claims = decode_access_token(token, settings)
    except jwt.InvalidTokenError:
        return None
    return claims if claims.get("subject_scope") == PLAN_WEB_SUBJECT_SCOPE else None


def get_optional_session(
    db_session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    token: Annotated[str | None, Cookie(alias=SESSION_COOKIE, include_in_schema=False)] = None,
) -> PlanWebSession | None:
    claims = read_session_claims(token, settings)
    session_id = claims.get("session_id") if claims else None
    if claims is None or not session_id or is_token_revoked(session_id):
        return None
    user = db_session.get(User, claims["sub"])
    if (
        user is None
        or user.login_phone_hash is None
        or user.plan_web_session_version != claims.get("permission_version")
    ):
        return None
    return PlanWebSession(user=user, session_id=session_id, expires_at=int(claims["exp"]))


def require_plan_web_session(
    session: Annotated[PlanWebSession | None, Depends(get_optional_session)],
) -> PlanWebSession:
    if session is None:
        raise session_expired()
    return session
