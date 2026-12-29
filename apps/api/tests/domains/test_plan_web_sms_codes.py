import logging
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.core.config import Settings
from app.domains.plan_web.counters import LimitExceededError
from app.domains.plan_web.schemas import SmsCodePurpose
from app.domains.plan_web.sms_codes import SmsCodeStore
from tests.helpers.fake_redis import FakeRedis

PHONE = "13800138000"
LOGIN = SmsCodePurpose.LOGIN


@pytest.fixture
def redis() -> FakeRedis:
    return FakeRedis()


def make_store(redis: FakeRedis, **settings) -> SmsCodeStore:
    return SmsCodeStore(Settings(**settings), redis)


def wrong(code: str) -> str:
    return f"{(int(code) + 1) % 1_000_000:06d}"


def test_code_works_once_and_is_not_stored_in_plain_text(redis: FakeRedis) -> None:
    store = make_store(redis)
    code = store.issue(phone=PHONE, purpose=LOGIN)
    assert code == "111111"
    stored = "".join(f"{key}{value[0].decode()}" for key, value in redis._values.items())
    assert PHONE not in stored
    assert code not in redis._values[next(iter(redis._values))][0].decode().split(":")
    assert store.consume(phone=PHONE, purpose=LOGIN, code=code)
    assert not store.consume(phone=PHONE, purpose=LOGIN, code=code)


def test_production_generates_six_digit_code_and_invalidates_previous(redis: FakeRedis) -> None:
    store = make_store(
        redis,
        environment="production",
        jwt_secret_key="x" * 32,
        phone_hash_secret="y",
    )
    code = store.issue(phone=PHONE, purpose=LOGIN)
    assert len(code) == 6 and code.isdigit()
    latest = store.issue(phone=PHONE, purpose=LOGIN)
    if latest != code:
        assert not store.consume(phone=PHONE, purpose=LOGIN, code=code)
    assert store.consume(phone=PHONE, purpose=LOGIN, code=latest)


def test_production_uses_sms_mock_code_when_configured(redis: FakeRedis) -> None:
    store = make_store(
        redis,
        environment="production",
        jwt_secret_key="x" * 32,
        phone_hash_secret="y",
        plan_web_sms_mock_code="839420",
    )
    code = store.issue(phone=PHONE, purpose=LOGIN)
    assert code == "839420"
    assert not store.consume(phone=PHONE, purpose=LOGIN, code="111111")
    assert store.consume(phone=PHONE, purpose=LOGIN, code="839420")
    assert not store.consume(phone=PHONE, purpose=LOGIN, code="839420")


def test_code_expires_after_five_minutes(redis: FakeRedis) -> None:
    store = make_store(redis)
    code = store.issue(phone=PHONE, purpose=LOGIN)
    redis.offset = 299
    assert store.consume(phone=PHONE, purpose=LOGIN, code=code)
    code = store.issue(phone=PHONE, purpose=LOGIN)
    redis.offset += 301
    assert not store.consume(phone=PHONE, purpose=LOGIN, code=code)


def test_code_is_void_after_five_wrong_attempts(redis: FakeRedis) -> None:
    store = make_store(redis)
    code = store.issue(phone=PHONE, purpose=LOGIN)
    for _ in range(4):
        assert not store.consume(phone=PHONE, purpose=LOGIN, code=wrong(code))
    assert store.consume(phone=PHONE, purpose=LOGIN, code=code)

    code = store.issue(phone=PHONE, purpose=LOGIN)
    for _ in range(5):
        assert not store.consume(phone=PHONE, purpose=LOGIN, code=wrong(code))
    assert not store.consume(phone=PHONE, purpose=LOGIN, code=code)


def test_codes_are_bound_to_purpose_phone_and_latest_message(redis: FakeRedis) -> None:
    store = make_store(redis)
    code = store.issue(phone=PHONE, purpose=LOGIN)
    assert not store.consume(phone=PHONE, purpose=SmsCodePurpose.DELETE_ACCOUNT, code=code)
    assert not store.consume(phone="13900139000", purpose=LOGIN, code=code)
    latest = store.issue(phone=PHONE, purpose=LOGIN)
    if latest != code:
        assert not store.consume(phone=PHONE, purpose=LOGIN, code=code)
    assert store.consume(phone=PHONE, purpose=LOGIN, code=latest)


def test_concurrent_use_succeeds_once(redis: FakeRedis) -> None:
    store = make_store(redis)
    for _ in range(20):
        code = store.issue(phone=PHONE, purpose=LOGIN)
        with ThreadPoolExecutor(5) as pool:
            results = list(
                pool.map(
                    lambda _, code=code: store.consume(phone=PHONE, purpose=LOGIN, code=code),
                    range(5),
                )
            )
        assert results.count(True) == 1


def test_phone_cooldown_and_daily_limit(redis: FakeRedis, monkeypatch) -> None:
    store = make_store(redis)
    store.reserve(phone=PHONE, ip="1.1.1.1")
    with pytest.raises(LimitExceededError) as error:
        store.reserve(phone=PHONE, ip="1.1.1.1")
    assert error.value.scope == "cooldown"
    assert 0 < error.value.retry_after_seconds <= 60

    for _ in range(9):
        store.allow_resend(PHONE)
        store.reserve(phone=PHONE, ip="1.1.1.1")
    store.allow_resend(PHONE)
    with pytest.raises(LimitExceededError) as error:
        store.reserve(phone=PHONE, ip="1.1.1.1")
    assert error.value.scope == "phone"
    store.reserve(phone="13900139000", ip="1.1.1.1")


def test_ip_limit_does_not_use_up_other_quotas(redis: FakeRedis) -> None:
    store = make_store(redis, plan_web_sms_daily_limit=101)
    for index in range(100):
        store.reserve(phone=f"137{index:08d}", ip="1.1.1.1")
    for _ in range(12):
        with pytest.raises(LimitExceededError) as error:
            store.reserve(phone=PHONE, ip="1.1.1.1")
        assert error.value.scope == "ip"
    # 被挡下的请求不占用手机号的冷却、每日额度，也不占全站额度
    store.reserve(phone=PHONE, ip="2.2.2.2")


def test_site_limit_warns_at_80_percent_and_blocks(redis: FakeRedis, caplog) -> None:
    store = make_store(redis, plan_web_sms_daily_limit=10)
    with caplog.at_level(logging.WARNING):
        for index in range(10):
            store.reserve(phone=f"137{index:08d}", ip="1.1.1.1")
            assert ("site_daily_limit_near" in caplog.text) is (index >= 7)
        assert caplog.text.count("site_daily_limit_near") == 1
        with pytest.raises(LimitExceededError) as error:
            store.reserve(phone=PHONE, ip="1.1.1.1")
    assert error.value.scope == "site"
    assert "site_daily_limit_reached" in caplog.text
