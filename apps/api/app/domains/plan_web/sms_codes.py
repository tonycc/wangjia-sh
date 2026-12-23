"""短信验证码的发送限制与校验，全部状态存在 Redis；Redis 不可用时直接报错，不放行。"""

import hashlib
import hmac
import logging
import math
import secrets
from datetime import datetime, timedelta, timezone

from redis import Redis

from app.core.config import Settings, get_settings
from app.core.privacy import hash_phone
from app.domains.plan_web.schemas import SmsCodePurpose

logger = logging.getLogger(__name__)

CODE_TTL_SECONDS = 5 * 60
RESEND_SECONDS = 60
MAX_ATTEMPTS = 5
PHONE_DAILY_LIMIT = 10
IP_HOURLY_LIMIT = 100
# 手机用户常共用运营商 IP，不能设得太低。
LOGIN_FAILURE_HOURLY_LIMIT = 50
_ALERT_RATIO = 0.8
_PREFIX = "plan-web:sms"
_CHINA = timezone(timedelta(hours=8))
_redis_client: Redis | None = None


class SmsLimitError(Exception):
    def __init__(self, scope: str, retry_after_seconds: int) -> None:
        super().__init__(scope)
        self.scope = scope
        self.retry_after_seconds = retry_after_seconds


def _get_redis() -> Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = Redis.from_url(
            get_settings().redis_url, socket_connect_timeout=1, socket_timeout=2
        )
    return _redis_client


class SmsCodeStore:
    def __init__(self, settings: Settings, redis: Redis | None = None) -> None:
        self._settings = settings
        self._redis = redis or _get_redis()

    def reserve(self, *, phone: str, ip: str) -> None:
        """占用一次发送额度；任一限制达到时退回已占用的额度并抛出 SmsLimitError。"""
        now = datetime.now(_CHINA)
        tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        until_tomorrow = math.ceil((tomorrow - now).total_seconds())
        until_next_hour = 3600 - now.minute * 60 - now.second
        phone_hash = self._phone_hash(phone)
        day, hour = now.strftime("%Y%m%d"), now.strftime("%Y%m%d%H")

        cooldown = self._cooldown_key(phone_hash)
        if not self._redis.set(cooldown, "1", nx=True, ex=RESEND_SECONDS):
            raise SmsLimitError("cooldown", max(int(self._redis.ttl(cooldown)), 1))

        site_limit = self._settings.plan_web_sms_daily_limit
        counters = [
            ("phone", f"{_PREFIX}:phone:{phone_hash}:{day}", PHONE_DAILY_LIMIT, until_tomorrow),
            ("ip", f"{_PREFIX}:ip:{ip}:{hour}", IP_HOURLY_LIMIT, until_next_hour),
            ("site", f"{_PREFIX}:site:{day}", site_limit, until_tomorrow),
        ]
        taken: list[str] = []
        for scope, key, limit, retry_after in counters:
            self._redis.set(key, 0, nx=True, ex=retry_after + 60)
            count = int(self._redis.incr(key))
            taken.append(key)
            if count > limit:
                for taken_key in taken:
                    self._redis.decr(taken_key)
                self._redis.delete(cooldown)
                if scope == "site":
                    logger.warning("plan_web.sms.site_daily_limit_reached limit=%s", limit)
                raise SmsLimitError(scope, retry_after)
            if scope == "site" and count == math.ceil(limit * _ALERT_RATIO):
                logger.warning(
                    "plan_web.sms.site_daily_limit_near count=%s limit=%s", count, limit
                )

    def check_login_failures(self, ip: str) -> None:
        """同一 IP 登录失败过多时抛出 SmsLimitError，避免反复输错来作废他人的验证码。"""
        key, until_next_hour = self._login_failure_key(ip)
        if int(self._redis.get(key) or 0) >= LOGIN_FAILURE_HOURLY_LIMIT:
            raise SmsLimitError("login", until_next_hour)

    def record_login_failure(self, ip: str) -> None:
        key, until_next_hour = self._login_failure_key(ip)
        self._redis.set(key, 0, nx=True, ex=until_next_hour + 60)
        self._redis.incr(key)

    @staticmethod
    def _login_failure_key(ip: str) -> tuple[str, int]:
        now = datetime.now(_CHINA)
        key = f"{_PREFIX}:login-failure:{ip}:{now.strftime('%Y%m%d%H')}"
        return key, 3600 - now.minute * 60 - now.second

    def allow_resend(self, phone: str) -> None:
        """短信没有发出时，不必再等 60 秒；每日额度照常计入，避免服务商故障时反复调用。"""
        self._redis.delete(self._cooldown_key(self._phone_hash(phone)))

    def issue(self, *, phone: str, purpose: SmsCodePurpose) -> str:
        """生成新验证码，同一手机号同一用途的旧验证码随即失效。"""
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
