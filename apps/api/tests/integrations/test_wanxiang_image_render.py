import json

import httpx
import pytest

from app.integrations.ai_render.base import AiRenderError, AiRenderRequest
from app.integrations.ai_render.wanxiang_images import WanxiangImageRenderAdapter


def test_wanxiang_adapter_submits_polls_and_downloads() -> None:
    captured: list[httpx.Request] = []
    poll_state = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        path = request.url.path
        if path.endswith("/text2image/image-synthesis"):
            return httpx.Response(
                200,
                json={
                    "output": {"task_id": "wx-task-001", "task_status": "PENDING"},
                    "request_id": "req-001",
                },
            )
        if "/tasks/" in path:
            poll_state["count"] += 1
            if poll_state["count"] == 1:
                return httpx.Response(
                    200, json={"output": {"task_id": "wx-task-001", "task_status": "RUNNING"}}
                )
            return httpx.Response(
                200,
                json={
                    "output": {
                        "task_id": "wx-task-001",
                        "task_status": "SUCCEEDED",
                        "results": [{"url": "https://assets.test/wanxiang/out.png"}],
                    }
                },
            )
        return httpx.Response(
            200, headers={"content-type": "image/png"}, content=b"wanxiang-image-bytes"
        )

    sleeps: list[float] = []
    adapter = WanxiangImageRenderAdapter(
        api_key="test-key",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        model="wanx-test-model",
        size="1280*960",
        poll_interval_seconds=0.01,
        timeout_seconds=1.0,
        sleep=sleeps.append,
    )

    result = adapter.render_scene(
        AiRenderRequest(
            job_id="job-1",
            scene_id="scene-1",
            room_type="主卧",
            style_code="modern_minimal",
            prompt="为主卧生成一张写实室内设计效果图。",
            negative_prompt="文字、水印",
        )
    )

    assert result.image_bytes == b"wanxiang-image-bytes"
    assert result.mime_type == "image/png"
    assert result.width == 1280
    assert result.height == 960
    assert result.provider_request_id == "wx-task-001"

    submit = captured[0]
    assert submit.method == "POST"
    assert submit.url.path.endswith("/api/v1/services/aigc/text2image/image-synthesis")
    assert submit.headers["authorization"] == "Bearer test-key"
    assert submit.headers["x-dashscope-async"] == "enable"
    body = json.loads(submit.content)
    assert body["model"] == "wanx-test-model"
    assert body["input"]["prompt"] == "为主卧生成一张写实室内设计效果图。"
    assert body["input"]["negative_prompt"] == "文字、水印"
    assert body["parameters"]["size"] == "1280*960"

    assert captured[1].method == "GET"
    assert "/tasks/wx-task-001" in captured[1].url.path
    assert str(captured[-1].url) == "https://assets.test/wanxiang/out.png"
    assert sleeps == [0.01]


def test_wanxiang_adapter_raises_on_failed_task() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/image-synthesis"):
            return httpx.Response(
                200, json={"output": {"task_id": "wx-task-002", "task_status": "PENDING"}}
            )
        return httpx.Response(
            200,
            json={
                "output": {
                    "task_id": "wx-task-002",
                    "task_status": "FAILED",
                    "message": "content policy",
                }
            },
        )

    adapter = WanxiangImageRenderAdapter(
        api_key="k",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        model="m",
        poll_interval_seconds=0.01,
        timeout_seconds=1.0,
        sleep=lambda _seconds: None,
    )

    with pytest.raises(AiRenderError):
        adapter.render_scene(
            AiRenderRequest(job_id="j", scene_id="s", room_type="主卧", style_code="c", prompt="p")
        )


def test_build_ai_renderer_selects_wanxiang_when_provider_is_wanxiang() -> None:
    from app.core.config import Settings
    from app.workers.tasks import build_ai_renderer

    renderer = build_ai_renderer(
        Settings(
            ai_render_provider="wanxiang",
            wanxiang_api_key="test-wanxiang-key",
            wanxiang_model="wanx-test-model",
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
