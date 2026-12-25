"""腾讯云短信与验证码，按官方 API 3.0（TC3-HMAC-SHA256）直接调用。"""

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime
from typing import Any

import httpx

_CONTENT_TYPE = "application/json; charset=utf-8"
_SIGNED_HEADERS = "content-type;host;x-tc-action"


class TencentCloudError(Exception):
    """调用失败；code 为腾讯云错误码，不含手机号等请求内容。"""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def build_authorization(
    *, secret_id: str, secret_key: str, service: str, action: str, body: str, timestamp: int
) -> str:
    host = f"{service}.tencentcloudapi.com"
    date = datetime.fromtimestamp(timestamp, UTC).strftime("%Y-%m-%d")
    scope = f"{date}/{service}/tc3_request"
    canonical_request = "\n".join(
        [
            "POST",
            "/",
            "",
            f"content-type:{_CONTENT_TYPE}",
            f"host:{host}",
            f"x-tc-action:{action.lower()}",
            "",
            _SIGNED_HEADERS,
            hashlib.sha256(body.encode()).hexdigest(),
        ]
    )
    string_to_sign = "\n".join(
        [
            "TC3-HMAC-SHA256",
            str(timestamp),
            scope,
            hashlib.sha256(canonical_request.encode()).hexdigest(),
        ]
    )
    key = f"TC3{secret_key}".encode()
    for part in (date, service, "tc3_request"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, string_to_sign.encode(), hashlib.sha256).hexdigest()
    return (
        f"TC3-HMAC-SHA256 Credential={secret_id}/{scope}, "
        f"SignedHeaders={_SIGNED_HEADERS}, Signature={signature}"
    )


class TencentCloudClient:
    def __init__(
        self,
        *,
        secret_id: str,
        secret_key: str,
        timeout_seconds: float = 5.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._secret_id = secret_id
        self._secret_key = secret_key
        self._timeout_seconds = timeout_seconds
        self._transport = transport

    def call(
        self,
        *,
        service: str,
        version: str,
        action: str,
        payload: dict[str, Any],
        region: str | None = None,
    ) -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False)
        timestamp = int(time.time())
        headers = {
            "Content-Type": _CONTENT_TYPE,
            "Host": f"{service}.tencentcloudapi.com",
            "X-TC-Action": action,
            "X-TC-Version": version,
            "X-TC-Timestamp": str(timestamp),
            "Authorization": build_authorization(
                secret_id=self._secret_id,
                secret_key=self._secret_key,
                service=service,
                action=action,
                body=body,
                timestamp=timestamp,
            ),
        }
        if region:
            headers["X-TC-Region"] = region
        try:
            with httpx.Client(timeout=self._timeout_seconds, transport=self._transport) as client:
                response = client.post(
                    f"https://{service}.tencentcloudapi.com/",
                    content=body.encode(),
                    headers=headers,
                )
                response.raise_for_status()
                result = response.json()["Response"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            raise TencentCloudError(error.__class__.__name__) from error
        if not isinstance(result, dict):
            raise TencentCloudError("InvalidResponse")
        if "Error" in result:
            error_info = result["Error"]
            code = error_info.get("Code") if isinstance(error_info, dict) else None
            raise TencentCloudError(str(code or "UnknownError"))
        return result


class TencentSmsSender:
    def __init__(
        self,
        client: TencentCloudClient,
        *,
        region: str,
        sdk_app_id: str,
        sign_name: str,
        template_id: str,
    ) -> None:
        self._client = client
        self._region = region
        self._sdk_app_id = sdk_app_id
        self._sign_name = sign_name
        self._template_id = template_id

    def send_code(self, phone: str, code: str) -> None:
        if not (
            self._client._secret_id
            and self._client._secret_key
            and self._sdk_app_id
            and self._sign_name
            and self._template_id
        ):
            raise TencentCloudError("ConfigIncomplete")
        result = self._client.call(
            service="sms",
            version="2021-01-11",
            action="SendSms",
            region=self._region,
            payload={
                "PhoneNumberSet": [f"+86{phone}"],
                "SmsSdkAppId": self._sdk_app_id,
                "SignName": self._sign_name,
                "TemplateId": self._template_id,
                "TemplateParamSet": [code],
            },
        )
        # 请求被接受不代表发出，每个号码另有结果。
        statuses = result.get("SendStatusSet")
        status = statuses[0] if isinstance(statuses, list) and statuses else None
        status_code = status.get("Code") if isinstance(status, dict) else None
        if status_code != "Ok":
            raise TencentCloudError(str(status_code or "InvalidResponse"))


class TencentCaptchaVerifier:
    def __init__(self, client: TencentCloudClient, *, app_id: int, app_secret_key: str) -> None:
        self._client = client
        self._app_id = app_id
        self._app_secret_key = app_secret_key

    def verify(self, *, ticket: str, randstr: str, user_ip: str) -> bool:
        """前端网络异常时自动生成的 trerror 票据不算通过，否则可被伪造绕过。"""
        if not (
            self._client._secret_id
            and self._client._secret_key
            and self._app_id
            and self._app_secret_key
        ):
            raise TencentCloudError("ConfigIncomplete")
        result = self._client.call(
            service="captcha",
            version="2019-07-22",
            action="DescribeCaptchaResult",
            payload={
                "CaptchaType": 9,
                "Ticket": ticket,
                "Randstr": randstr,
                "UserIp": user_ip,
                "CaptchaAppId": self._app_id,
                "AppSecretKey": self._app_secret_key,
            },
        )
        return result.get("CaptchaCode") == 1 and result.get("EvilLevel") != 100
