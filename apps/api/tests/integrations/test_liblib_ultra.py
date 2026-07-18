import socket

import httpx
import pytest

from app.integrations.ai_render.base import AiRenderControlMap, AiRenderError, AiRenderRequest
from app.integrations.ai_render.liblib_ultra import (
    LiblibUltraRenderAdapter,
    sign_query,
    split_credentials,
)


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    # validate_public_https_url 在连接边界前解析 DNS;测试固定为公网 IP 绕过真实解析
    monkeypatch.setattr(
        socket, "getaddrinfo",
        lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))],
    )


CONTROL_URL = "https://storage.example.com/control.png"
IMAGE_URL = "https://cdn.example.com/out.png"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _request() -> AiRenderRequest:
    return AiRenderRequest(
        job_id="j", scene_id="s", room_type="living_room", style_code="modern",
        prompt="photorealistic living room",
        control_maps=[AiRenderControlMap(
            name="control", url=CONTROL_URL, content_type="image/png",
            size_bytes=len(PNG), role="lineart",
        )],
    )


class _Handler:
    """MockTransport handler:按路径分发 submit/status/图片下载;status 可脚本化多轮。"""

    def __init__(self, status_script: list[dict] | None = None) -> None:
        self.status_script = status_script or [{
            "generateStatus": 5, "pointsCost": 23, "accountBalance": 477,
            "images": [{"imageUrl": IMAGE_URL, "seed": 7, "auditStatus": 3}],
        }]
        self.submit_calls = 0
        self.status_calls = 0
        self.submit_code = 0
        self.submit_http = 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/text2img/ultra"):
            self.submit_calls += 1
            if self.submit_http != 200:
                return httpx.Response(self.submit_http, json={"code": 0})
            return httpx.Response(200, json={"code": self.submit_code,
                                             "data": {"generateUuid": "u-1"}})
        if path.endswith("/status"):
            data = self.status_script[min(self.status_calls, len(self.status_script) - 1)]
            self.status_calls += 1
            return httpx.Response(200, json={"code": 0, "data": data})
        return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})


def _adapter(handler: _Handler, **kwargs) -> LiblibUltraRenderAdapter:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return LiblibUltraRenderAdapter(
        api_key="AK123:SK456", base_url="https://openapi.liblibai.cloud",
        size="1280x1280", timeout_seconds=30.0, poll_interval_seconds=0.0,
        client=client, **kwargs,
    )


def test_split_credentials_ok_and_bad() -> None:
    assert split_credentials("ak:sk") == ("ak", "sk")
    with pytest.raises(AiRenderError, match="AccessKey:SecretKey"):
        split_credentials("no-colon")
    with pytest.raises(AiRenderError):
        split_credentials("ak:")


def test_sign_query_urlsafe_no_padding() -> None:
    q = sign_query("/api/generate/webui/text2img/ultra", "sk")
    assert "=" not in q["Signature"]
    assert all(c.isalnum() or c in "-_" for c in q["Signature"])
    assert q["Timestamp"].isdigit() and len(q["SignatureNonce"]) == 32


def test_render_scene_happy_path_records_usage_and_seed() -> None:
    handler = _Handler()
    result = _adapter(handler).render_scene(_request())
    assert result.image_bytes == PNG
    assert result.width == 1280 and result.height == 1280
    assert result.provider_request_id == "u-1"
    assert result.seed == 7
    usage = result.usage_json
    assert usage["points_cost"] == 23 and usage["account_balance"] == 477
    assert "latency_submit_ms" in usage and "latency_generate_ms" in usage
    assert handler.submit_calls == 1


def test_poll_waits_through_intermediate_states() -> None:
    handler = _Handler(status_script=[
        {"generateStatus": 1},  # 等待
        {"generateStatus": 2},  # 执行中
        {"generateStatus": 5, "images": [{"imageUrl": IMAGE_URL, "auditStatus": 3}]},
    ])
    result = _adapter(handler).render_scene(_request())
    assert result.image_bytes == PNG
    assert handler.status_calls == 3


def test_generate_failure_raises() -> None:
    handler = _Handler(status_script=[{"generateStatus": 6, "generateMsg": "内容违规"}])
    with pytest.raises(AiRenderError, match="生成失败"):
        _adapter(handler).render_scene(_request())


def test_audit_rejection_raises() -> None:
    handler = _Handler(status_script=[
        {"generateStatus": 5, "images": [{"imageUrl": IMAGE_URL, "auditStatus": 4}]},
    ])
    with pytest.raises(AiRenderError, match="审核未通过"):
        _adapter(handler).render_scene(_request())


def test_poll_timeout_raises() -> None:
    handler = _Handler(status_script=[{"generateStatus": 2}])
    adapter = _adapter(handler)
    adapter.timeout_seconds = -1.0  # 立即超时
    with pytest.raises(AiRenderError, match="轮询超时"):
        adapter.render_scene(_request())


def test_provider_request_id_callback_runs_before_poll_failure() -> None:
    handler = _Handler(status_script=[{"generateStatus": 2}])
    adapter = _adapter(handler)
    adapter.timeout_seconds = -1.0
    received: list[str] = []
    request = _request()
    request.on_provider_request_id = received.append

    with pytest.raises(AiRenderError, match="轮询超时"):
        adapter.render_scene(request)

    assert received == ["u-1"]
    assert handler.submit_calls == 1


def test_resume_scene_polls_existing_task_without_submit() -> None:
    handler = _Handler()

    result = _adapter(handler).resume_scene("u-existing")

    assert result.provider_request_id == "u-existing"
    assert result.usage_json is not None and result.usage_json["resumed"] is True
    assert handler.submit_calls == 0
    assert handler.status_calls == 1


def test_submit_retries_on_429(monkeypatch) -> None:
    from app.integrations.ai_render import liblib_ultra

    monkeypatch.setattr(liblib_ultra.time, "sleep", lambda s: None)
    handler = _Handler()
    handler.submit_http = 429  # 首发 429
    adapter = _adapter(handler, submit_retries=2)

    calls = {"n": 0}
    original = handler.__call__

    def flaky(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/text2img/ultra"):
            calls["n"] += 1
            if calls["n"] < 2:
                return httpx.Response(429, json={"code": 0})
            return httpx.Response(200, json={"code": 0, "data": {"generateUuid": "u-1"}})
        return original(request)

    adapter.client = httpx.Client(transport=httpx.MockTransport(flaky))
    result = adapter.render_scene(_request())
    assert result.provider_request_id == "u-1"
    assert calls["n"] == 2  # 1 次 429 + 1 次成功


def test_business_error_code_raises() -> None:
    handler = _Handler()
    handler.submit_code = 100000  # 参数无效类,立即抛出不重试
    with pytest.raises(AiRenderError, match="code=100000"):
        _adapter(handler).render_scene(_request())


def test_missing_control_url_raises() -> None:
    handler = _Handler()
    request = _request()
    request.control_maps = []
    with pytest.raises(AiRenderError, match="控制图公网 URL"):
        _adapter(handler).render_scene(request)
