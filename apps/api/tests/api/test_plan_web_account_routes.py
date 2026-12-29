import logging
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import token_blocklist
from app.core.config import Settings
from app.core.security import create_plan_web_session_token, create_session_token
from app.db.models import User
from app.domains.identity.jwt_utils import decode_access_token, encode_access_token
from app.domains.plan_web import counters, dependencies
from app.domains.plan_web.service import PlanWebAccountService
from app.domains.users.service import UserService
from app.integrations.tencent_cloud.client import TencentCloudError
from tests.helpers.plan_web import (
    OTHER_PHONE,
    PHONE,
    BrokenRedis,
    add_user,
    digest,
    login,
    send,
)

COOKIE = dependencies.SESSION_COOKIE


@pytest.fixture
def env(plan_web_env):
    return plan_web_env


def users(env) -> dict[str, User]:
    with env.db() as db:
        return {user.id: user for user in db.scalars(select(User))}


def me(client: TestClient):
    return client.get("/api/v1/plan-web/me")


def test_first_login_registers_and_sets_http_only_cookie(env) -> None:
    client = env.client()
    assert send(env, client).json() == {"resend_after_seconds": 60, "expires_in_seconds": 300}
    response = client.post(
        "/api/v1/plan-web/auth/login", json={"phone": PHONE, "code": env.sms.codes[PHONE]}
    )
    cookie = response.headers["set-cookie"]
    for part in ("HttpOnly", "SameSite=strict", "Path=/api/v1/plan-web", "Max-Age=2592000"):
        assert part in cookie
    assert "session" not in response.text and "token" not in response.text

    [user] = users(env).values()
    assert user.openid is None
    assert user.phone_hash == user.login_phone_hash == digest(PHONE)
    assert response.json() == me(client).json() == {"id": user.id, "phone": "138****8000"}
    # 再次登录是同一账号
    assert me(login(env)).json()["id"] == user.id
    assert len(users(env)) == 1


def test_cookie_is_secure_outside_local(env) -> None:
    client = env.client()
    send(env, client)
    env.settings = env.settings.model_copy(update={"environment": "production"})
    response = client.post(
        "/api/v1/plan-web/auth/login", json={"phone": PHONE, "code": env.sms.codes[PHONE]}
    )
    assert "Secure" in response.headers["set-cookie"]


def test_login_picks_latest_miniapp_user_with_same_phone(env) -> None:
    add_user(env, "old", openid="o1", phone=PHONE, minutes_ago=60)
    add_user(env, "new", openid="o2", phone=PHONE, minutes_ago=5)
    assert me(login(env)).json() == {"id": "new", "phone": "138****8000"}
    assert users(env)["old"].login_phone_hash is None
    # 之后旧微信号更活跃，也不改变网站账号
    with env.db() as db:
        db.get(User, "old").updated_at = datetime.now(UTC) + timedelta(minutes=1)
        db.commit()
    assert me(login(env)).json()["id"] == "new"
    assert len(users(env)) == 2


def test_changing_miniapp_phone_keeps_login_phone(env) -> None:
    add_user(env, "mini", openid="o1", phone=PHONE)
    client = login(env)
    with env.db() as db:
        UserService(db).bind_wechat_phone("mini", OTHER_PHONE)
    assert me(client).json() == {"id": "mini", "phone": None}
    assert me(login(env)).json()["id"] == "mini"


def test_binding_merges_website_account(env) -> None:
    client = login(env)
    [website_id] = users(env)
    add_user(env, "mini", openid="o1")
    with env.db() as db:
        bound = UserService(db).bind_wechat_phone("mini", PHONE)
    assert (bound.id, bound.openid, bound.phone) == ("mini", "o1", "138****8000")
    assert set(users(env)) == {"mini"} and website_id != "mini"
    assert users(env)["mini"].login_phone_hash == digest(PHONE)
    # 原网站账号的会话失效，重新登录进入合并后的账号
    assert me(client).status_code == 401
    assert me(login(env)).json()["id"] == "mini"


def test_binding_does_not_merge_when_either_side_is_taken(env) -> None:
    # 手机号已属于另一个微信用户
    add_user(env, "a", openid="oa", phone=PHONE, login_phone_hash=digest(PHONE))
    add_user(env, "b", openid="ob")
    # 当前微信用户已有其他登录手机号
    add_user(env, "c", openid="oc", phone="13700137000", login_phone_hash=digest("13700137000"))
    add_user(env, "web", phone=OTHER_PHONE, login_phone_hash=digest(OTHER_PHONE))
    with env.db() as db:
        UserService(db).bind_wechat_phone("b", PHONE)
        UserService(db).bind_wechat_phone("c", OTHER_PHONE)
    stored = users(env)
    assert set(stored) == {"a", "b", "c", "web"}
    assert stored["a"].login_phone_hash == digest(PHONE)
    assert stored["b"].login_phone_hash is None
    assert stored["c"].login_phone_hash == digest("13700137000")
    assert stored["web"].login_phone_hash == digest(OTHER_PHONE)


def test_send_response_does_not_reveal_registration(env) -> None:
    add_user(env, "mini", openid="o1", phone=PHONE)
    first, second = send(env, env.client()), send(env, env.client(), OTHER_PHONE)
    assert (first.status_code, first.json()) == (second.status_code, second.json())


def test_send_limits_and_failures(env, caplog) -> None:
    client = env.client()
    assert send(env, client, **{"X-Real-IP": "8.8.8.8"}).status_code == 200
    assert env.captcha.ips == ["8.8.8.8"]
    env.redis.offset -= 61
    limited = send(env, client)
    assert limited.status_code == 429
    assert limited.json()["detail"]["code"] == "SMS_LIMITED"
    assert 0 < int(limited.headers["Retry-After"]) <= 60

    env.captcha.result = False
    assert send(env, client).json()["detail"]["code"] == "CAPTCHA_FAILED"
    env.captcha.result = TencentCloudError("InternalError")
    assert send(env, client).status_code == 503
    env.captcha.result = True

    env.sms.error = TencentCloudError("FailedOperation")
    with caplog.at_level(logging.DEBUG):
        assert send(env, client).json()["detail"]["code"] == "SMS_SEND_FAILED"
    assert PHONE not in caplog.text
    # 没有发出时可立即重试
    env.sms.error = None
    env.redis.offset -= 61
    assert send(env, client).status_code == 200

    for phone in ("12800138000", "1380013800", "+8613800138000", "１３８00138000"):
        assert send(env, client, phone).status_code == 422


def test_wrong_code_and_unavailable_redis(env, monkeypatch) -> None:
    client = env.client()
    payload = {"phone": PHONE, "code": "000000"}
    response = client.post("/api/v1/plan-web/auth/login", json=payload)
    assert (response.status_code, response.json()["detail"]["code"]) == (400, "SMS_CODE_INVALID")

    client = login(env)
    monkeypatch.setattr(counters, "_redis_client", BrokenRedis())
    monkeypatch.setattr(token_blocklist, "_redis_client", BrokenRedis())
    env.sms.codes.clear()
    assert send(env, env.client(), OTHER_PHONE).status_code == 503
    assert env.sms.codes == {}
    assert env.client().post("/api/v1/plan-web/auth/login", json=payload).status_code == 503
    # 已登录的用户不受影响，退出时仍清除 Cookie
    assert me(client).status_code == 200
    response = client.post("/api/v1/plan-web/auth/logout")
    assert response.status_code == 204
    assert f'{COOKIE}=""' in response.headers["set-cookie"]
    assert me(client).status_code == 401


def test_logout_revokes_the_session(env) -> None:
    client = login(env)
    token = client.cookies[COOKIE]
    assert client.post("/api/v1/plan-web/auth/logout").status_code == 204
    copied = env.client()
    copied.cookies.set(COOKIE, token, path="/api/v1/plan-web")
    assert me(copied).status_code == 401
    # 没有登录或 Cookie 无效时同样成功
    assert env.client().post("/api/v1/plan-web/auth/logout").status_code == 204
    copied.cookies.set(COOKIE, "broken", path="/api/v1/plan-web")
    assert copied.post("/api/v1/plan-web/auth/logout").status_code == 204


def request_deletion(env, client: TestClient, phone: str = PHONE, code: str | None = None):
    return client.request(
        "DELETE",
        "/api/v1/plan-web/me",
        json={"phone": phone, "code": code or env.sms.codes[PHONE]},
    )


def test_delete_requires_own_phone_and_its_own_code(env) -> None:
    assert send(env, env.client(), purpose="delete_account").status_code == 401
    client = login(env)
    assert send(env, client, OTHER_PHONE, "delete_account").json()["detail"]["code"] == (
        "PHONE_MISMATCH"
    )
    # 登录验证码不能用于注销，注销验证码不能用于登录
    assert send(env, client).status_code == 200
    assert request_deletion(env, client).json()["detail"]["code"] == "SMS_CODE_INVALID"
    assert env.client().post(
        "/api/v1/plan-web/auth/login", json={"phone": PHONE, "code": env.sms.codes[PHONE]}
    ).status_code == 200
    assert send(env, client, purpose="delete_account").status_code == 200
    response = env.client().post(
        "/api/v1/plan-web/auth/login", json={"phone": PHONE, "code": env.sms.codes[PHONE]}
    )
    assert response.status_code == 400
    assert request_deletion(env, client, OTHER_PHONE).status_code == 400
    assert len(users(env)) == 1


def test_delete_website_account_removes_user(env) -> None:
    client, other_device = login(env), login(env)
    send(env, client, purpose="delete_account")
    response = request_deletion(env, client)
    assert response.status_code == 204
    assert f'{COOKIE}=""' in response.headers["set-cookie"]
    assert users(env) == {}
    assert me(other_device).status_code == 401


def test_delete_keeps_miniapp_user_and_old_sessions_stay_invalid(env) -> None:
    add_user(env, "mini", openid="o1", phone=PHONE)
    client, other_device = login(env), login(env)
    send(env, client, purpose="delete_account")
    assert request_deletion(env, client).status_code == 204
    user = users(env)["mini"]
    assert (user.openid, user.phone, user.login_phone_hash) == ("o1", PHONE, None)
    assert me(other_device).status_code == 401

    assert me(login(env)).json()["id"] == "mini"
    assert me(other_device).status_code == 401


def test_delete_reports_expired_session_when_merged_halfway(env, monkeypatch) -> None:
    client = login(env)
    add_user(env, "mini", openid="o1")
    send(env, client, purpose="delete_account")
    original = PlanWebAccountService.delete_account

    def merge_first(self, user_id: str) -> bool:
        with env.db() as db:
            UserService(db).bind_wechat_phone("mini", PHONE)
        return original(self, user_id)

    monkeypatch.setattr(PlanWebAccountService, "delete_account", merge_first)
    response = request_deletion(env, client)
    assert (response.status_code, response.json()["detail"]["code"]) == (401, "SESSION_EXPIRED")
    assert users(env)["mini"].login_phone_hash == digest(PHONE)


def test_login_failures_are_limited(env, caplog) -> None:
    client, attacker, owner = env.client(), {"X-Real-IP": "6.6.6.6"}, {"X-Real-IP": "8.8.8.8"}

    def attempt(phone: str, code: str, headers: dict):
        return client.post(
            "/api/v1/plan-web/auth/login", json={"phone": phone, "code": code}, headers=headers
        )

    for _ in range(10):
        assert attempt(PHONE, "000000", attacker).status_code == 400
    assert send(env, client).status_code == 200
    blocked = attempt(PHONE, env.sms.codes[PHONE], attacker)
    assert (blocked.status_code, blocked.json()["detail"]["code"]) == (429, "LOGIN_LIMITED")
    assert 0 < int(blocked.headers["Retry-After"]) <= 3600
    # 被挡下的请求不消耗机主的验证码，其他 IP 不受影响
    assert attempt(PHONE, env.sms.codes[PHONE], owner).status_code == 200
    # 同一 IP 下的其他人仍能登录
    assert send(env, client, OTHER_PHONE).status_code == 200
    assert attempt(OTHER_PHONE, env.sms.codes[OTHER_PHONE], attacker).status_code == 200

    # 同一 IP 合计失败 300 次后全部暂停，并留下不含手机号的告警
    for index in range(290):
        assert attempt(f"137{index:08d}", "000000", attacker).status_code == 400
    assert attempt("13600136000", "000000", attacker).status_code == 429
    assert caplog.text.count("ip_failure_limit_reached") == 1
    assert "137000" not in caplog.text and PHONE not in caplog.text


def test_token_scopes_are_not_interchangeable(env) -> None:
    add_user(env, "mini", openid="o1", phone=PHONE, login_phone_hash=digest(PHONE))
    website = create_plan_web_session_token("mini", 0, env.settings)
    assert decode_access_token(website)["subject_scope"] == "plan_web"
    others = [create_session_token("mini", env.settings)] + [
        encode_access_token(
            subject_id="mini", tenant_id=None, membership_id=None, session_id="s",
            client_id="admin", client_type="web", subject_scope=scope, roles=[], permissions=[],
            permission_version=0,
        )
        for scope in ("tenant", "platform")
    ]
    client = env.client()
    client.cookies.set(COOKIE, website, path="/api/v1/plan-web")
    assert me(client).status_code == 200
    for token in others:
        client = env.client()
        client.cookies.set(COOKIE, token, path="/api/v1/plan-web")
        assert me(client).status_code == 401
    # 只认 Cookie，不认请求头；网站 token 也不能访问小程序和管理端接口
    headers = {"Authorization": f"Bearer {website}"}
    client = env.client()
    assert client.get("/api/v1/plan-web/me", headers=headers).status_code == 401
    for path in ("/api/v1/quotas/me/today", "/api/v1/identity/me", "/api/v1/admin/users/mini"):
        assert client.get(path, headers=headers).status_code == 401, path


def test_captcha_app_id_is_public_and_empty_locally(env) -> None:
    client = env.client()
    assert client.get("/api/v1/plan-web/auth/captcha").json() == {"app_id": None}
    env.settings = env.settings.model_copy(
        update={"environment": "production", "plan_web_captcha_app_id": 1234}
    )
    assert client.get("/api/v1/plan-web/auth/captcha").json() == {"app_id": 1234}


def test_whole_group_is_404_when_disabled(env) -> None:
    client = login(env)
    env.settings = env.settings.model_copy(update={"plan_web_enabled": False})
    assert me(client).status_code == 404
    assert send(env, client).status_code == 404
    assert client.post("/api/v1/plan-web/auth/login", json={}).status_code == 404
    assert client.post("/api/v1/plan-web/auth/logout").status_code == 404
    assert request_deletion(env, client).status_code == 404


def test_local_environment_logs_code_and_production_does_not(caplog) -> None:
    production = Settings().model_copy(update={"environment": "production"})
    assert not isinstance(dependencies.get_sms_sender(production), dependencies.LocalSmsSender)
    assert not isinstance(
        dependencies.get_captcha_verifier(production), dependencies.LocalCaptchaVerifier
    )
    dependencies.get_sms_sender(Settings()).send_code(PHONE, "123456")
    assert "123456" in caplog.text


def test_production_rejects_incomplete_sms_or_captcha_at_runtime() -> None:
    base = {
        "environment": "production",
        "jwt_secret_key": "x" * 32,
        "phone_hash_secret": "y",
        "plan_web_enabled": True,
    }
    # 短信和人机验证支持在管理端页面配置，启动阶段不要求必须写在环境变量中。
    settings = Settings(**base)
    with pytest.raises(TencentCloudError, match="ConfigIncomplete"):
        dependencies.get_sms_sender(settings).send_code(PHONE, "123456")
    with pytest.raises(TencentCloudError, match="ConfigIncomplete"):
        dependencies.get_captcha_verifier(settings).verify(
            ticket="t", randstr="r", user_ip="1.1.1.1"
        )


def test_production_sms_mock_code_skips_tencent_sms_and_optional_captcha(env) -> None:
    base = {
        "environment": "production",
        "jwt_secret_key": "x" * 32,
        "phone_hash_secret": "y",
        "plan_web_enabled": True,
        "plan_web_sms_mock_code": "839420",
    }
    without_captcha = Settings(**base)
    assert isinstance(dependencies.get_sms_sender(without_captcha), dependencies.LocalSmsSender)
    assert isinstance(
        dependencies.get_captcha_verifier(without_captcha), dependencies.LocalCaptchaVerifier
    )

    env.settings = without_captcha
    assert env.client().get("/api/v1/plan-web/auth/captcha").json() == {"app_id": None}

    with_captcha = Settings(**base, plan_web_captcha_app_id=2099999999)
    assert isinstance(dependencies.get_sms_sender(with_captcha), dependencies.LocalSmsSender)
    assert not isinstance(
        dependencies.get_captcha_verifier(with_captcha), dependencies.LocalCaptchaVerifier
    )
    env.settings = with_captcha
    assert env.client().get("/api/v1/plan-web/auth/captcha").json() == {"app_id": 2099999999}


def test_plan_web_reads_runtime_sms_config_from_db(env) -> None:
    from app.core.tenancy import DEFAULT_TENANT_ID
    from app.db.models import AdminConfig

    env.settings = env.settings.model_copy(
        update={"environment": "production", "plan_web_enabled": False}
    )
    client = env.client()
    assert client.get("/api/v1/plan-web/auth/captcha").status_code == 404

    with env.db() as db:
        db.add(
            AdminConfig(
                id="sms-cfg-1",
                tenant_id=DEFAULT_TENANT_ID,
                key="sms",
                value_json={
                    "plan_web_enabled": True,
                    "plan_web_captcha_app_id": 2099999999,
                },
                updated_by_identity_user_id="admin-user",
            )
        )
        db.commit()

    response = client.get("/api/v1/plan-web/auth/captcha")
    assert response.status_code == 200
    assert response.json() == {"app_id": 2099999999}


def test_admin_search_and_legacy_list(env) -> None:
    for index in range(25):
        add_user(env, f"mini-{index:02d}", openid=f"OPEN_{index:02d}", minutes_ago=index)
    add_user(env, "web", phone=PHONE, login_phone_hash=digest(PHONE), minutes_ago=100)
    with env.db() as db:
        service = UserService(db)

        def ids(keyword: str, **page) -> list[str]:
            result = service.search_users(
                keyword=keyword, page=page.get("page", 1), page_size=page.get("page_size", 100)
            )
            return [item.id for item in result.items]

        page = service.search_users(keyword="", page=2, page_size=10)
        assert (page.total, page.page, page.page_size) == (26, 2, 10)
        assert [item.id for item in page.items] == [f"mini-{index}" for index in range(10, 20)]
        assert ids("open_07") == ["mini-07"]
        assert ids("MINI-07") == ["mini-07"]
        assert ids("OPEN%") == []  # 通配符按普通字符处理
        for keyword in (PHONE, "138****8000", "138", "8000", " 8000 "):
            assert ids(keyword) == ["web"], keyword
        # 打码部分不能逐位试出
        for keyword in ("0013", "13800", "80013", "1380013800"):
            assert ids(keyword) == [], keyword

        [website] = service.search_users(keyword="web", page=1, page_size=10).items
        assert (website.openid, website.phone) == (None, "138****8000")
        assert service.get_user_detail("web").openid is None
        legacy = {user.id: user.openid for user in service.list_users()}
        assert legacy["web"] == "" and legacy["mini-00"] == "OPEN_00"
