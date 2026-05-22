from dataclasses import dataclass
from typing import Any

import httpx


@dataclass(frozen=True)
class RenderDoneSubscribeMessage:
    completed_scene_count: int
    openid: str
    page: str
    status: str
    template_id: str


class WechatSubscribeMessageError(Exception):
    pass


class WechatSubscribeMessageClient:
    access_token_url = "https://api.weixin.qq.com/cgi-bin/token"
    subscribe_send_url = "https://api.weixin.qq.com/cgi-bin/message/subscribe/send"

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

    def send_render_done(self, message: RenderDoneSubscribeMessage) -> None:
        access_token = self._exchange_access_token()
        payload = self._post_json(
            self.subscribe_send_url,
            params={"access_token": access_token},
            json={
                "touser": message.openid,
                "template_id": message.template_id,
                "page": message.page,
                "data": {
                    "thing1": {"value": "AI 装修效果图"},
                    "phrase2": {"value": self._status_text(message.status)},
                    "thing3": {"value": f"{message.completed_scene_count} 个空间已完成"},
                },
            },
        )
        self._raise_for_wechat_error(payload)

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
            raise WechatSubscribeMessageError("微信 access_token 响应缺少 access_token")
        return access_token

    def _ensure_credentials(self) -> None:
        if not self.app_id or not self.app_secret:
            raise WechatSubscribeMessageError("微信 AppID 或 AppSecret 未配置")

    def _get_json(self, url: str, *, params: dict[str, Any]) -> dict[str, Any]:
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                response = client.get(url, params=params)
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise WechatSubscribeMessageError("微信接口请求失败") from error
        if not isinstance(payload, dict):
            raise WechatSubscribeMessageError("微信接口响应格式不正确")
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
            raise WechatSubscribeMessageError("微信接口请求失败") from error
        if not isinstance(payload, dict):
            raise WechatSubscribeMessageError("微信接口响应格式不正确")
        return payload

    def _raise_for_wechat_error(self, payload: dict[str, Any]) -> None:
        errcode = payload.get("errcode", 0)
        if isinstance(errcode, int) and errcode != 0:
            raise WechatSubscribeMessageError("微信接口返回错误")

    def _status_text(self, status: str) -> str:
        if status == "SUCCEEDED":
            return "全部完成"
        if status == "PARTIAL_READY":
            return "部分完成"
        return "已完成"


class MockWechatSubscribeMessageClient:
    def __init__(self) -> None:
        self.sent_messages: list[RenderDoneSubscribeMessage] = []

    def send_render_done(self, message: RenderDoneSubscribeMessage) -> None:
        self.sent_messages.append(message)
