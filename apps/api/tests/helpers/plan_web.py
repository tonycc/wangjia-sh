"""网站接口测试共用的环境：内存数据库、内存 Redis、可替换的短信与人机验证。"""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import token_blocklist
from app.core.config import Settings, get_settings
from app.core.privacy import hash_phone
from app.db.base import Base
from app.db.models import User
from app.db.session import get_db_session
from app.domains.plan_web import counters, dependencies
from app.main import app
from tests.helpers.fake_redis import FakeRedis

PHONE = "13800138000"
OTHER_PHONE = "13900139000"


class BrokenRedis:
    def __getattr__(self, name: str):
        def fail(*args, **kwargs):
            raise RedisConnectionError("down")

        return fail


class Captcha:
    result: bool | Exception = True

    def __init__(self) -> None:
        self.ips: list[str] = []

    def verify(self, *, ticket: str, randstr: str, user_ip: str) -> bool:
        self.ips.append(user_ip)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class Sms:
    error: Exception | None = None

    def __init__(self) -> None:
        self.codes: dict[str, str] = {}

    def send_code(self, phone: str, code: str) -> None:
        if self.error:
            raise self.error
        self.codes[phone] = code


def digest(phone: str) -> str:
    return hash_phone(phone, Settings().phone_hash_secret)


@pytest.fixture
def plan_web_env(monkeypatch) -> Generator[SimpleNamespace, None, None]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def db_session() -> Generator[Session, None, None]:
        with factory() as session:
            yield session

    redis = FakeRedis()
    monkeypatch.setattr(counters, "_redis_client", redis)
    monkeypatch.setattr(token_blocklist, "_redis_client", redis)
    state = SimpleNamespace(
        settings=Settings(plan_web_enabled=True), captcha=Captcha(), sms=Sms(), redis=redis
    )
    app.dependency_overrides[get_db_session] = db_session
    app.dependency_overrides[get_settings] = lambda: state.settings
    app.dependency_overrides[dependencies.get_captcha_verifier] = lambda: state.captcha
    app.dependency_overrides[dependencies.get_sms_sender] = lambda: state.sms
    state.db = factory
    state.client = lambda: TestClient(app)
    try:
        yield state
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def send(env, client: TestClient, phone: str = PHONE, purpose: str = "login", **headers):
    env.redis.offset += 61  # 跳过 60 秒冷却
    return client.post(
        "/api/v1/plan-web/auth/sms-codes",
        json={
            "phone": phone, "purpose": purpose, "captcha_ticket": "t", "captcha_randstr": "r",
        },
        headers=headers,
    )


def login(env, phone: str = PHONE) -> TestClient:
    client = env.client()
    assert send(env, client, phone).status_code == 200
    response = client.post(
        "/api/v1/plan-web/auth/login", json={"phone": phone, "code": env.sms.codes[phone]}
    )
    assert response.status_code == 200, response.text
    return client


def add_user(env, user_id: str, *, phone: str | None = None, minutes_ago: int = 0, **fields):
    at = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    with env.db() as db:
        db.add(
            User(
                id=user_id, phone=phone, phone_hash=digest(phone) if phone else None,
                created_at=at, updated_at=at, **fields,
            )
        )
        db.commit()
