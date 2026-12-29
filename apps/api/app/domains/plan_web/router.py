import logging
import time
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import log_event
from app.core.security import create_plan_web_session_token
from app.core.token_blocklist import revoke_token
from app.db.session import get_db_session
from app.domains.plan_web.counters import LimitExceededError
from app.domains.plan_web.dependencies import (
    SESSION_COOKIE,
    CaptchaVerifier,
    PlanWebSession,
    SmsSender,
    get_captcha_verifier,
    get_client_ip,
    get_optional_session,
    get_plan_web_settings,
    get_sms_sender,
    read_session_claims,
    require_plan_web_enabled,
    require_plan_web_session,
)
from app.domains.plan_web.errors import (
    PlanWebRoute,
    api_error,
    service_unavailable,
    session_expired,
)
from app.domains.plan_web.schemas import (
    CaptchaConfig,
    PhoneCodeRequest,
    PlanWebUser,
    SmsCodePurpose,
    SmsCodeRequest,
    SmsCodeSent,
)
from app.domains.plan_web.service import PlanWebAccountService
from app.domains.plan_web.sms_codes import (
    CODE_TTL_SECONDS,
    RESEND_SECONDS,
    SmsCodeStore,
)
from app.integrations.tencent_cloud.client import TencentCloudError

logger = logging.getLogger(__name__)
_COOKIE_PATH = "/api/v1/plan-web"

router = APIRouter(
    prefix="/api/v1/plan-web",
    tags=["plan-web"],
    dependencies=[Depends(require_plan_web_enabled)],
    route_class=PlanWebRoute,
)

SettingsDep = Annotated[Settings, Depends(get_plan_web_settings)]
SessionDep = Annotated[PlanWebSession, Depends(require_plan_web_session)]


def get_account_service(
    db_session: Annotated[Session, Depends(get_db_session)], settings: SettingsDep
) -> PlanWebAccountService:
    return PlanWebAccountService(db_session, settings)


def get_sms_code_store(settings: SettingsDep) -> SmsCodeStore:
    return SmsCodeStore(settings)


AccountDep = Annotated[PlanWebAccountService, Depends(get_account_service)]
CodeStoreDep = Annotated[SmsCodeStore, Depends(get_sms_code_store)]


def _ensure_own_phone(session: PlanWebSession, account: PlanWebAccountService, phone: str) -> None:
    if session.user.login_phone_hash != account.phone_hash(phone):
        raise api_error(
            status.HTTP_400_BAD_REQUEST, "PHONE_MISMATCH", "请输入当前账号的登录手机号"
        )


def _invalid_code() -> HTTPException:
    return api_error(
        status.HTTP_400_BAD_REQUEST, "SMS_CODE_INVALID", "验证码错误或已失效，请重新获取"
    )


def _clear_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        SESSION_COOKIE,
        path=_COOKIE_PATH,
        httponly=True,
        secure=settings.environment != "local",
        samesite="strict",
    )


def _revoke(session_id: str, expires_at: int) -> None:
    """Redis 不可用时写不进注销名单，不影响退出。"""
    ttl = int(expires_at - time.time())
    if ttl <= 0:
        return
    try:
        revoke_token(session_id, ttl)
    except RedisError:
        logger.warning("plan_web.logout.revoke_failed")


@router.get("/auth/captcha", response_model=CaptchaConfig)
def get_captcha_config(settings: SettingsDep) -> CaptchaConfig:
    """登录框加载人机验证时使用，无需登录。"""
    skip_captcha = settings.environment == "local" or (
        bool(settings.plan_web_sms_mock_code) and not settings.plan_web_captcha_app_id
    )
    return CaptchaConfig(app_id=None if skip_captcha else settings.plan_web_captcha_app_id)


@router.post("/auth/sms-codes", response_model=SmsCodeSent)
def send_sms_code(
    payload: SmsCodeRequest,
    ip: Annotated[str, Depends(get_client_ip)],
    session: Annotated[PlanWebSession | None, Depends(get_optional_session)],
    account: AccountDep,
    store: CodeStoreDep,
    captcha: Annotated[CaptchaVerifier, Depends(get_captcha_verifier)],
    sender: Annotated[SmsSender, Depends(get_sms_sender)],
) -> SmsCodeSent:
    """通过人机验证后发送验证码；不透露手机号是否注册过。"""
    if payload.purpose is SmsCodePurpose.DELETE_ACCOUNT:
        _ensure_own_phone(require_plan_web_session(session), account, payload.phone)
    # 以下要等待外部服务，先归还数据库连接。
    account.db_session.rollback()

    try:
        passed = captcha.verify(
            ticket=payload.captcha_ticket, randstr=payload.captcha_randstr, user_ip=ip
        )
    except TencentCloudError as error:
        logger.warning("plan_web.captcha.failed code=%s", error.code)
        raise service_unavailable() from error
    if not passed:
        raise api_error(status.HTTP_400_BAD_REQUEST, "CAPTCHA_FAILED", "人机验证未通过，请重试")

    try:
        store.reserve(phone=payload.phone, ip=ip)
        code = store.issue(phone=payload.phone, purpose=payload.purpose)
    except LimitExceededError as error:
        message = (
            f"请 {error.retry_after_seconds} 秒后再获取验证码"
            if error.scope == "cooldown"
            else "获取验证码过于频繁，请稍后再试"
        )
        raise api_error(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "SMS_LIMITED",
            message,
            {"Retry-After": str(error.retry_after_seconds)},
        ) from error
    except RedisError as error:
        raise service_unavailable() from error

    try:
        sender.send_code(payload.phone, code)
    except TencentCloudError as error:
        logger.warning("plan_web.sms.send_failed code=%s", error.code)
        try:
            store.allow_resend(payload.phone)
        except RedisError:
            pass
        raise api_error(
            status.HTTP_503_SERVICE_UNAVAILABLE, "SMS_SEND_FAILED", "短信发送失败，请稍后重试"
        ) from error
    return SmsCodeSent(resend_after_seconds=RESEND_SECONDS, expires_in_seconds=CODE_TTL_SECONDS)


@router.post("/auth/login", response_model=PlanWebUser)
def login(
    payload: PhoneCodeRequest,
    response: Response,
    settings: SettingsDep,
    account: AccountDep,
    store: CodeStoreDep,
    ip: Annotated[str, Depends(get_client_ip)],
) -> PlanWebUser:
    """验证码登录，首次登录自动注册。"""
    try:
        store.check_login_failures(phone=payload.phone, ip=ip)
        valid = store.consume(
            phone=payload.phone, purpose=SmsCodePurpose.LOGIN, code=payload.code
        )
        if not valid:
            store.record_login_failure(phone=payload.phone, ip=ip)
    except LimitExceededError as error:
        raise api_error(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "LOGIN_LIMITED",
            "尝试次数过多，请稍后再试",
            {"Retry-After": str(error.retry_after_seconds)},
        ) from error
    except RedisError as error:
        raise service_unavailable() from error
    if not valid:
        raise _invalid_code()
    user = account.login(payload.phone)
    response.set_cookie(
        SESSION_COOKIE,
        create_plan_web_session_token(user.id, user.plan_web_session_version, settings),
        max_age=settings.plan_web_session_expire_days * 24 * 3600,
        path=_COOKIE_PATH,
        httponly=True,
        secure=settings.environment != "local",
        samesite="strict",
    )
    log_event("plan_web.login.succeeded", user_id=user.id)
    return account.to_public(user)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    settings: SettingsDep,
    token: Annotated[str | None, Cookie(alias=SESSION_COOKIE, include_in_schema=False)] = None,
) -> None:
    """会话已失效时同样清除 Cookie 并返回成功。"""
    _clear_cookie(response, settings)
    claims = read_session_claims(token, settings)
    if claims and claims.get("session_id"):
        _revoke(claims["session_id"], int(claims["exp"]))


@router.get("/me", response_model=PlanWebUser)
def get_me(session: SessionDep, account: AccountDep) -> PlanWebUser:
    return account.to_public(session.user)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_me(
    payload: PhoneCodeRequest,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    account: AccountDep,
    store: CodeStoreDep,
) -> None:
    """注销网站账号；没有微信身份的用户一并删除。"""
    _ensure_own_phone(session, account, payload.phone)
    try:
        valid = store.consume(
            phone=payload.phone, purpose=SmsCodePurpose.DELETE_ACCOUNT, code=payload.code
        )
    except RedisError as error:
        raise service_unavailable() from error
    if not valid:
        raise _invalid_code()
    user_id = session.user.id
    if not account.delete_account(user_id):
        # 途中被并入小程序账号，网站账号仍然存在，须重新登录后再注销。
        raise session_expired()
    _revoke(session.session_id, session.expires_at)
    _clear_cookie(response, settings)
    log_event("plan_web.account.deleted", user_id=user_id)
