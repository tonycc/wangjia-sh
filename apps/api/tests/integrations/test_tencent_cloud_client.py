import json

import httpx
import pytest

from app.integrations.tencent_cloud.client import (
    TencentCaptchaVerifier,
    TencentCloudClient,
    TencentCloudError,
    TencentSmsSender,
    build_authorization,
)


def test_signature_matches_official_example() -> None:
    """https://cloud.tencent.com/document/product/213/30654 中的示例。"""
    authorization = build_authorization(
        secret_id="AKID" + "*" * 32,
        secret_key="*" * 32,
        service="cvm",
        action="DescribeInstances",
        body=(
            '{"Limit": 1, "Filters": [{"Values": ["\\u672a\\u547d\\u540d"], '
            '"Name": "instance-name"}]}'
        ),
        timestamp=1551113065,
    )
    assert authorization.endswith(
        "Credential=AKID********************************/2019-02-25/cvm/tc3_request, "
        "SignedHeaders=content-type;host;x-tc-action, "
        "Signature=10b1a37a7301a02ca19a647ad722d5e43b4b3cff309d421d85b46093f6ab6c4f"
    )


def _client(result: object, requests: list[httpx.Request] | None = None) -> TencentCloudClient:
    def handle(request: httpx.Request) -> httpx.Response:
        if requests is not None:
            requests.append(request)
        return httpx.Response(200, json=result)

    return TencentCloudClient(
        secret_id="id", secret_key="key", transport=httpx.MockTransport(handle)
    )


def _sender(client: TencentCloudClient) -> TencentSmsSender:
    return TencentSmsSender(
        client, region="ap-guangzhou", sdk_app_id="1400", sign_name="签名", template_id="99"
    )


def test_send_code_request() -> None:
    requests: list[httpx.Request] = []
    client = _client({"Response": {"SendStatusSet": [{"Code": "Ok"}]}}, requests)
    _sender(client).send_code("13800138000", "012345")

    [request] = requests
    assert str(request.url) == "https://sms.tencentcloudapi.com/"
    assert request.headers["X-TC-Action"] == "SendSms"
    assert request.headers["X-TC-Version"] == "2021-01-11"
    assert request.headers["X-TC-Region"] == "ap-guangzhou"
    assert json.loads(request.content) == {
        "PhoneNumberSet": ["+8613800138000"],
        "SmsSdkAppId": "1400",
        "SignName": "签名",
        "TemplateId": "99",
        "TemplateParamSet": ["012345"],
    }


@pytest.mark.parametrize(
    ("result", "code"),
    [
        (
            {"Response": {"SendStatusSet": [{"Code": "LimitExceeded.PhoneNumberDailyLimit"}]}},
            "LimitExceeded.PhoneNumberDailyLimit",
        ),
        ({"Response": {"Error": {"Code": "AuthFailure"}}}, "AuthFailure"),
        ({"Response": {"SendStatusSet": []}}, "InvalidResponse"),
        ({"Response": []}, "InvalidResponse"),
        ([], "TypeError"),
    ],
)
def test_send_code_failures(result: object, code: str) -> None:
    with pytest.raises(TencentCloudError) as error:
        _sender(_client(result)).send_code("13800138000", "012345")
    assert error.value.code == code
    assert "13800138000" not in str(error.value)


@pytest.mark.parametrize(
    ("result", "passed"),
    [
        ({"CaptchaCode": 1, "EvilLevel": 0}, True),
        ({"CaptchaCode": 1}, True),
        ({"CaptchaCode": 1, "EvilLevel": 100}, False),
        ({"CaptchaCode": 21}, False),  # 含前端自动生成的 trerror 容灾票据
        ({}, False),
    ],
)
def test_captcha_result(result: dict, passed: bool) -> None:
    requests: list[httpx.Request] = []
    verifier = TencentCaptchaVerifier(
        _client({"Response": result}, requests), app_id=123, app_secret_key="secret"
    )
    assert verifier.verify(ticket="t", randstr="r", user_ip="1.2.3.4") is passed
    assert json.loads(requests[0].content) == {
        "CaptchaType": 9,
        "Ticket": "t",
        "Randstr": "r",
        "UserIp": "1.2.3.4",
        "CaptchaAppId": 123,
        "AppSecretKey": "secret",
    }
