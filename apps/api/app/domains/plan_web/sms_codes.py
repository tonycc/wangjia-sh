"""短信验证码的发送限制与校验，全部状态存在 Redis；Redis 不可用时直接报错，不放行。"""

import hashlib
import hmac
import logging
import math
import secrets

from redis import Redis

from app.core.config import Settings
from app.core.privacy import hash_phone
from app.domains.plan_web.counters import (
    Counter,
    LimitExceededError,
    check,
    get_redis,
    increment,
    per_day,
    per_hour,
    take,
)
from app.domains.plan_web.schemas import SmsCodePurpose

logger = logging.getLogger(__name__)

CODE_TTL_SECONDS = 5 * 60
RESEND_SECONDS = 60
MAX_ATTEMPTS = 5
LOCAL_DEFAULT_CODE = "111111"
PHONE_DAILY_LIMIT = 10
IP_HOURLY_LIMIT = 100
# 同一 IP 对同一手机号，以及同一 IP 合计。
LOGIN_FAILURE_HOURLY_LIMIT = 10
LOGIN_FAILURE_IP_HOURLY_LIMIT = 300
_ALERT_RATIO = 0.8
_PREFIX = "plan-web:sms"


class SmsCodeStore:
    def __init__(self, settings: Settings, redis: Redis | None = None) -> None:
        self._settings = settings
        self._redis = redis or get_redis()

    def reserve(self, *, phone: str, ip: str) -> None:
        """占用一次发送额度；任一限制达到时退回已占用的额度并抛出 LimitExceededError。"""
        phone_hash = self._phone_hash(phone)
        cooldown = self._cooldown_key(phone_hash)
        if not self._redis.set(cooldown, "1", nx=True, ex=RESEND_SECONDS):
            raise LimitExceededError("cooldown", max(int(self._redis.ttl(cooldown)), 1))

        site_limit = self._settings.plan_web_sms_daily_limit
        try:
            counts = take(
                self._redis,
                [
                    per_day("phone", f"sms:phone:{phone_hash}", PHONE_DAILY_LIMIT),
                    per_hour("ip", f"sms:ip:{ip}", IP_HOURLY_LIMIT),
                    per_day("site", "sms:site", site_limit),
                ],
            )
        except LimitExceededError as error:
            self._redis.delete(cooldown)
            if error.scope == "site":
                logger.warning("plan_web.sms.site_daily_limit_reached limit=%s", site_limit)
            raise
        if counts["site"] == math.ceil(site_limit * _ALERT_RATIO):
            logger.warning(
                "plan_web.sms.site_daily_limit_near count=%s limit=%s", counts["site"], site_limit
            )

    def check_login_failures(self, *, phone: str, ip: str) -> None:
        """登录失败过多时抛出 LimitExceededError，避免反复输错来作废他人的验证码。"""
        for counter in self._login_failure_counters(phone, ip):
            check(self._redis, counter)

    def record_login_failure(self, *, phone: str, ip: str) -> None:
        for counter in self._login_failure_counters(phone, ip):
            count = increment(self._redis, counter)
            if counter.scope == "ip" and count == counter.limit:
                logger.warning("plan_web.login.ip_failure_limit_reached ip=%s", ip)

    def _login_failure_counters(self, phone: str, ip: str) -> list[Counter]:
        # 共用出口 IP 的人很多：主要限制同一 IP 对同一手机号的尝试，避免一个人连累其他人。
        return [
            per_hour(
                "phone",
                f"login-failure:{ip}:{self._phone_hash(phone)}",
                LOGIN_FAILURE_HOURLY_LIMIT,
            ),
            per_hour("ip", f"login-failure:{ip}", LOGIN_FAILURE_IP_HOURLY_LIMIT),
        ]

    def allow_resend(self, phone: str) -> None:
        """短信没有发出时，不必再等 60 秒；每日额度照常计入，避免服务商故障时反复调用。"""
        self._redis.delete(self._cooldown_key(self._phone_hash(phone)))

    def issue(self, *, phone: str, purpose: SmsCodePurpose) -> str:
        """生成新验证码，同一手机号同一用途的旧验证码随即失效；试运行开关或本地环境使用固定验证码。"""
        if self._settings.plan_web_sms_mock_code:
            code = self._settings.plan_web_sms_mock_code
        elif self._settings.environment == "local":
            code = LOCAL_DEFAULT_CODE
        else:
            code = f"{secrets.randbelow(1_000_000):06d}"
        key = self._code_key(phone, purpose)
        # 每条验证码带随机盐，错误次数按验证码分别计算。
        salt = secrets.token_hex(8)
        self._redis.set(key, f"{salt}:{self._digest(salt, code)}", ex=CODE_TTL_SECONDS)
        return code

    def consume(self, *, phone: str, purpose: SmsCodePurpose, code: str) -> bool:
        """校验并作废验证码；并发使用同一验证码时只有一个成功。"""
        key = self._code_key(phone, purpose)
        stored = self._redis.get(key)
        if stored is None:
            return False
        value = stored.decode() if isinstance(stored, bytes) else stored
        salt, _, digest = value.partition(":")
        attempts_key = f"{key}:{salt}"
        self._redis.set(attempts_key, 0, nx=True, ex=CODE_TTL_SECONDS)
        attempts = int(self._redis.incr(attempts_key))
        if attempts <= MAX_ATTEMPTS and hmac.compare_digest(digest, self._digest(salt, code)):
            return int(self._redis.delete(key)) == 1
        if attempts >= MAX_ATTEMPTS:
            self._redis.delete(key)
        return False

    def _phone_hash(self, phone: str) -> str:
        return hash_phone(phone, self._settings.phone_hash_secret)

    def _cooldown_key(self, phone_hash: str) -> str:
        return f"{_PREFIX}:cooldown:{phone_hash}"

    def _code_key(self, phone: str, purpose: SmsCodePurpose) -> str:
        return f"{_PREFIX}:code:{purpose.value}:{self._phone_hash(phone)}"

    def _digest(self, salt: str, code: str) -> str:
        secret = self._settings.phone_hash_secret.encode()
        return hmac.new(secret, f"{salt}:{code}".encode(), hashlib.sha256).hexdigest()
