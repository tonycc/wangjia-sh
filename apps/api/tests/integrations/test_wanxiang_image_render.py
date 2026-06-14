import json

import httpx
import pytest

from app.integrations.ai_render.base import AiRenderError, AiRenderRequest
from app.integrations.ai_render.wanxiang_images import WanxiangImageRenderAdapter


def test_wanxiang_adapter_generates_and_downloads_image() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.url.path.endswith("/multimodal-generation/generation"):
            return httpx.Response(
                200,
                json={
                    "output": {
                        "choices": [
                            {
                                "finish_reason": "stop",
                                "message": {
                                    "role": "assistant",
                                    "content": [
                                        {
                                            "image": "https://assets.test/wanxiang/out.png",
                                            "type": "image",
                                        }
                                    ],
                                },
                            }
                        ],
                        "finished": True,
                    },
                    "usage": {"image_count": 1, "size": "1280*1280"},
                    "request_id": "req-001",
                },
            )
        return httpx.Response(
            200, headers={"content-type": "image/png"}, content=b"wanxiang-image-bytes"
        )

    adapter = WanxiangImageRenderAdapter(
        api_key="test-key",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        model="wan2.7-image-pro",
        size="1280*1280",
    )

    prompt = "为客厅生成一张写实室内设计效果图。"
    result = adapter.render_scene(
        AiRenderRequest(
            job_id="job-1",
            scene_id="scene-1",
            room_type="客厅",
            style_code="modern_minimal",
            prompt=prompt,
            negative_prompt="文字、水印",
        )
    )

    assert result.image_bytes == b"wanxiang-image-bytes"
    assert result.mime_type == "image/png"
    assert result.width == 1280
    assert result.height == 1280
    assert result.provider_request_id == "req-001"

    submit = captured[0]
    assert submit.method == "POST"
    assert submit.url.path.endswith("/api/v1/services/aigc/multimodal-generation/generation")
    assert submit.headers["authorization"] == "Bearer test-key"
    body = json.loads(submit.content)
    assert body["model"] == "wan2.7-image-pro"
    assert body["input"]["messages"][0]["content"][0]["text"] == prompt
    assert body["parameters"]["size"] == "1280*1280"
    assert body["parameters"]["negative_prompt"] == "文字、水印"

    assert str(captured[-1].url) == "https://assets.test/wanxiang/out.png"


def test_wanxiang_adapter_raises_when_image_missing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "output": {
                    "choices": [
                        {"message": {"role": "assistant", "content": [{"text": "refused"}]}}
                    ]
                },
                "request_id": "req-002",
            },
        )

    adapter = WanxiangImageRenderAdapter(
        api_key="k",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        model="wan2.7-image-pro",
    )

    with pytest.raises(AiRenderError):
        adapter.render_scene(
            AiRenderRequest(job_id="j", scene_id="s", room_type="客厅", style_code="c", prompt="p")
        )


def test_wanxiang_adapter_raises_on_http_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"message": "url error, please check url"})

    adapter = WanxiangImageRenderAdapter(
        api_key="k",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        model="wan2.7-image-pro",
    )

    with pytest.raises(AiRenderError):
        adapter.render_scene(
            AiRenderRequest(job_id="j", scene_id="s", room_type="客厅", style_code="c", prompt="p")
        )


def test_build_ai_renderer_selects_wanxiang_when_provider_is_wanxiang() -> None:
    from app.core.config import Settings
    from app.workers.tasks import build_ai_renderer

    renderer = build_ai_renderer(
        Settings(
            ai_render_provider="wanxiang",
            wanxiang_api_key="test-wanxiang-key",
            wanxiang_model="wan2.7-image-pro",
        )
    )
    assert isinstance(renderer, WanxiangImageRenderAdapter)


def test_build_ai_renderer_defaults_to_openai_provider() -> None:
    from app.core.config import Settings
    from app.integrations.ai_render.openai_images import OpenAIImagesRenderAdapter
    from app.workers.tasks import build_ai_renderer

    renderer = build_ai_renderer(
        Settings(openai_api_key="test-openai-key", openai_base_url="https://api.openai.com/v1")
    )
    assert isinstance(renderer, OpenAIImagesRenderAdapter)


def test_wanxiang_adapter_sends_control_image_as_reference() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.url.path.endswith("/multimodal-generation/generation"):
            return httpx.Response(
                200,
                json={
                    "output": {"choices": [{"message": {"role": "assistant", "content": [
                        {"image": "https://assets.test/out.png", "type": "image"}
                    ]}}]},
                    "usage": {"size": "1280*1280"},
                    "request_id": "req-cm",
                },
            )
        return httpx.Response(200, headers={"content-type": "image/png"}, content=b"img")

    adapter = WanxiangImageRenderAdapter(
        api_key="k", client=httpx.Client(transport=httpx.MockTransport(handler)),
        model="wan2.7-image-pro", size="1280*1280",
    )
    adapter.render_scene(AiRenderRequest(
        job_id="j", scene_id="s", room_type="客厅", style_code="modern_minimal",
        prompt="客厅效果图", control_image_bytes=b"\x89PNG-fake", control_image_mime="image/png",
    ))
    body = json.loads(captured[0].content)
    content = body["input"]["messages"][0]["content"]
    assert content[0]["image"].startswith("data:image/png;base64,")
    assert content[1]["text"] == "客厅效果图"
