import base64
import json
import socket

import httpx
import pytest

from app.core.outbound_url import UnsafeOutboundUrlError
from app.integrations.ai_render.ali_multimodal import AliMultimodalRenderAdapter
from app.integrations.ai_render.base import AiRenderError, AiRenderRequest


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
        ],
    )


def _request(**changes: object) -> AiRenderRequest:
    values: dict[str, object] = {
        "job_id": "job-1",
        "scene_id": "scene-1",
        "room_type": "living_room",
        "style_code": "modern_minimal",
        "prompt": "render this room",
    }
    values.update(changes)
    return AiRenderRequest(**values)


def _adapter(handler, *, size: str = "1024x1024") -> AliMultimodalRenderAdapter:
    return AliMultimodalRenderAdapter(
        api_key=" ‘ali-key’ ",
        endpoint_url="https://model.example/generation",
        model="image-model",
        size=size,
        timeout_seconds=30,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def _success_payload(*, usage: dict[str, object] | None = None) -> dict[str, object]:
    return {
        "request_id": "req-1",
        "output": {
            "choices": [
                {
                    "message": {
                        "content": [{"image": "https://assets.example/image.png"}]
                    }
                }
            ]
        },
        "usage": usage or {},
    }


def test_ali_adapter_sends_prompt_control_image_and_negative_prompt() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.method == "POST":
            return httpx.Response(200, json=_success_payload())
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    result = _adapter(handler).render_scene(
        _request(
            control_image_bytes=b"control-image",
            control_image_mime="image/png",
            negative_prompt="text, watermark",
        )
    )

    body = json.loads(captured[0].content)
    content = body["input"]["messages"][0]["content"]
    assert content == [
        {
            "image": "data:image/png;base64,"
            + base64.b64encode(b"control-image").decode("ascii")
        },
        {"text": "render this room"},
    ]
    assert body["parameters"] == {
        "size": "1024*1024",
        "n": 1,
        "negative_prompt": "text, watermark",
    }
    assert captured[0].headers["authorization"] == "Bearer ali-key"
    assert "authorization" not in captured[1].headers
    assert result.image_bytes == b"png"


def test_ali_adapter_accepts_dashscope_usage_size() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json=_success_payload(usage={"size": "1280*960"}))
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    result = _adapter(handler).render_scene(_request())

    assert (result.width, result.height) == (1280, 960)


def test_ali_adapter_accepts_token_plan_width_height_usage() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(
                200,
                json=_success_payload(usage={"width": 1536, "height": 1024}),
            )
        return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=b"jpg")

    result = _adapter(handler).render_scene(_request())

    assert (result.width, result.height) == (1536, 1024)


def test_ali_adapter_rejects_missing_image_url() -> None:
    adapter = _adapter(
        lambda request: httpx.Response(
            200,
            json={
                "output": {
                    "choices": [{"message": {"content": [{"text": "refused"}]}}]
                }
            },
        )
    )

    with pytest.raises(AiRenderError, match="missing image URL"):
        adapter.render_scene(_request())


def test_ali_adapter_validates_download_url_before_get(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, **kwargs: [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("127.0.0.1" if host == "127.0.0.1" else "8.8.8.8", port),
            )
        ],
    )
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "output": {
                    "choices": [
                        {"message": {"content": [{"image": "https://127.0.0.1/x.png"}]}}
                    ]
                }
            },
        )

    with pytest.raises(UnsafeOutboundUrlError):
        _adapter(handler).render_scene(_request())

    assert [request.method for request in requests] == ["POST"]


@pytest.mark.parametrize("status_code", [302, 400, 500])
def test_ali_adapter_converts_generation_non_2xx_to_render_error(status_code: int) -> None:
    adapter = _adapter(lambda request: httpx.Response(status_code, text="provider error"))

    with pytest.raises(AiRenderError, match="generation failed"):
        adapter.render_scene(_request())


def test_ali_adapter_converts_bad_json_to_render_error() -> None:
    adapter = _adapter(
        lambda request: httpx.Response(
            200,
            content=b"not-json",
            headers={"content-type": "text/plain"},
        )
    )

    with pytest.raises(AiRenderError, match="invalid JSON"):
        adapter.render_scene(_request())


@pytest.mark.parametrize(
    ("headers", "content", "message"),
    [
        ({"content-type": "text/html"}, b"not an image", "non-image"),
        ({"content-type": "image/png"}, b"", "empty content"),
    ],
)
def test_ali_adapter_rejects_invalid_download(
    headers: dict[str, str], content: bytes, message: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json=_success_payload())
        return httpx.Response(200, headers=headers, content=content)

    with pytest.raises(AiRenderError, match=message):
        _adapter(handler).render_scene(_request())


def test_ali_adapter_uses_fallback_prompt_size_and_scene_request_id() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.method == "POST":
            payload = _success_payload()
            payload.pop("request_id")
            return httpx.Response(200, json=payload)
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"png")

    result = _adapter(handler, size="2048x1024").render_scene(
        _request(
            prompt="",
            layout_constraints=["Keep the door", "Preserve the window"],
        )
    )

    body = json.loads(captured[0].content)
    prompt = body["input"]["messages"][0]["content"][0]["text"]
    assert "living room" in prompt
    assert "modern minimal" in prompt
    assert "Floor-plan constraints:" in prompt
    assert "1. Keep the door 2. Preserve the window" in prompt
    assert (result.width, result.height) == (2048, 1024)
    assert result.provider_request_id == "scene-1"
