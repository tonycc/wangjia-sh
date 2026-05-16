from dataclasses import dataclass
from typing import Any

import httpx


@dataclass(frozen=True)
class WechatLoginIdentity:
    openid: str
    unionid: str | None = None


@dataclass(frozen=True)
class WechatPhoneIdentity:
    phone: str


class WechatClientError(Exception):
    pass


class WechatClient:
    code_session_url = "https://api.weixin.qq.com/sns/jscode2session"
    access_token_url = "https://api.weixin.qq.com/cgi-bin/token"
    phone_number_url = "https://api.weixin.qq.com/wxa/business/getuserphonenumber"

    def __init__(
        self,
        *,
        app_id: str | None,
        app_secret: str | None,
        timeout_seconds: float = 5.0,
    ) -> None:
        self.app_id = app_id
        self.app_secret = app_secret
        self.timeout_seconds = timeout_seconds

    def exchange_login_code(self, code: str) -> WechatLoginIdentity:
        self._ensure_credentials()
        payload = self._get_json(
            self.code_session_url,
            params={
                "appid": self.app_id,
                "secret": self.app_secret,
                "js_code": code,
                "grant_type": "authorization_code",
            },
        )
        self._raise_for_wechat_error(payload)
        openid = payload.get("openid")
        if not isinstance(openid, str) or not openid:
            raise WechatClientError("微信登录响应缺少 openid")
        unionid = payload.get("unionid")
        return WechatLoginIdentity(
            openid=openid,
            unionid=unionid if isinstance(unionid, str) and unionid else None,
        )

    def exchange_phone_code(self, code: str) -> WechatPhoneIdentity:
        access_token = self._exchange_access_token()
        payload = self._post_json(
            self.phone_number_url,
            params={"access_token": access_token},
            json={"code": code},
        )
        self._raise_for_wechat_error(payload)
        phone_info = payload.get("phone_info")
        if not isinstance(phone_info, dict):
            raise WechatClientError("微信手机号响应缺少 phone_info")
        phone = phone_info.get("phoneNumber")
        if not isinstance(phone, str) or not phone:
            raise WechatClientError("微信手机号响应缺少 phoneNumber")
        return WechatPhoneIdentity(phone=phone)

    def _exchange_access_token(self) -> str:
        self._ensure_credentials()
        payload = self._get_json(
            self.access_token_url,
            params={
                "grant_type": "client_credential",
                "appid": self.app_id,
                "secret": self.app_secret,
            },
        )
        self._raise_for_wechat_error(payload)
        access_token = payload.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise WechatClientError("微信 access_token 响应缺少 access_token")
        return access_token

    def _ensure_credentials(self) -> None:
        if not self.app_id or not self.app_secret:
            raise WechatClientError("微信 AppID 或 AppSecret 未配置")

    def _get_json(self, url: str, *, params: dict[str, Any]) -> dict[str, Any]:
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                response = client.get(url, params=params)
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise WechatClientError("微信接口请求失败") from error
        if not isinstance(payload, dict):
            raise WechatClientError("微信接口响应格式不正确")
        return payload

    def _post_json(
        self,
        url: str,
        *,
        params: dict[str, Any],
        json: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                response = client.post(url, params=params, json=json)
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise WechatClientError("微信接口请求失败") from error
        if not isinstance(payload, dict):
            raise WechatClientError("微信接口响应格式不正确")
        return payload

    def _raise_for_wechat_error(self, payload: dict[str, Any]) -> None:
        errcode = payload.get("errcode", 0)
        if isinstance(errcode, int) and errcode != 0:
            raise WechatClientError("微信接口返回错误")


class MockWechatClient(WechatClient):
    def __init__(
        self,
        *,
        login_identities: dict[str, WechatLoginIdentity] | None = None,
        phone_identities: dict[str, WechatPhoneIdentity] | None = None,
    ) -> None:
        self.login_identities = login_identities or {
            "login-code-001": WechatLoginIdentity(openid="mock-openid-001"),
        }
        self.phone_identities = phone_identities or {
            "phone-code-001": WechatPhoneIdentity(phone="13800000000"),
        }

    def exchange_login_code(self, code: str) -> WechatLoginIdentity:
        identity = self.login_identities.get(code)
        if identity is None:
            raise WechatClientError("mock 微信登录 code 无效")
        return identity

    def exchange_phone_code(self, code: str) -> WechatPhoneIdentity:
        identity = self.phone_identities.get(code)
        if identity is None:
            raise WechatClientError("mock 微信手机号 code 无效")
        return identity
