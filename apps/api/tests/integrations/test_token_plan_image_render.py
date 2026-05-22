import json

import httpx

from app.core.config import Settings
from app.integrations.ai_render.base import AiRenderRequest
from app.integrations.ai_render.openai_images import OpenAIImagesRenderAdapter
from app.integrations.ai_render.token_plan_images import TokenPlanImagesRenderAdapter
from app.workers.tasks import build_ai_renderer


def test_token_plan_images_adapter_generates_and_downloads_image_bytes() -> None:
    captured_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        if request.url.path.endswith("/generation"):
            return httpx.Response(
                200,
                json={
                    "request_id": "token-plan-request-001",
                    "output": {
                        "choices": [
                            {
                                "message": {
                                    "content": [
                                        {
                                            "image": "https://assets.test/token-plan/image.png",
                                        }
                                    ],
                                }
                            }
                        ]
                    },
                    "usage": {"width": 1024, "height": 1024, "image_count": 1},
                },
            )
        return httpx.Response(
            200,
            headers={"content-type": "image/png"},
            content=b"token-plan-image-bytes",
        )

    adapter = TokenPlanImagesRenderAdapter(
        api_key="test-token-plan-key",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        model="qwen-image-2.0-pro",
        size="1024x1024",
    )

    result = adapter.render_scene(
        AiRenderRequest(
            job_id="job-001",
            scene_id="scene-001",
            room_type="living_room",
            style_code="modern_minimal",
            layout_constraints=[
                "Keep 5 structural wall segment(s) as hard room boundaries.",
                "Preserve opening layout: 1 door(s), 1 window(s), 1 opening(s).",
            ],
        )
    )

    assert result.image_bytes == b"token-plan-image-bytes"
    assert result.mime_type == "image/png"
    assert result.width == 1024
    assert result.height == 1024
    assert result.provider_request_id == "token-plan-request-001"

    generation_request = captured_requests[0]
    assert generation_request.method == "POST"
    assert generation_request.url == (
        "https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1/services/aigc/"
        "multimodal-generation/generation"
    )
    assert generation_request.headers["authorization"] == "Bearer test-token-plan-key"
    payload = json.loads(generation_request.content)
    assert payload["model"] == "qwen-image-2.0-pro"
    assert payload["parameters"]["size"] == "1024*1024"
    content = payload["input"]["messages"][0]["content"]
    assert "living room" in content[0]["text"]
    assert "modern minimal" in content[0]["text"]
    assert "Floor-plan constraints:" in content[0]["text"]
    assert "Keep 5 structural wall segment(s)" in content[0]["text"]
    assert "Preserve opening layout" in content[0]["text"]

    image_request = captured_requests[1]
    assert image_request.method == "GET"
    assert str(image_request.url) == "https://assets.test/token-plan/image.png"


def test_worker_selects_token_plan_adapter_for_token_plan_base_url() -> None:
    renderer = build_ai_renderer(
        Settings(
            ai_renderer_mode="openai",
            openai_api_key="test-token-plan-key",
            openai_base_url="https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
            openai_image_model="qwen-image-2.0-pro",
        )
    )

    assert isinstance(renderer, TokenPlanImagesRenderAdapter)


def test_worker_keeps_openai_adapter_for_non_token_plan_base_url() -> None:
    renderer = build_ai_renderer(
        Settings(
            ai_renderer_mode="openai",
            openai_api_key="test-openai-key",
            openai_base_url="https://api.openai.com/v1",
            openai_image_model="gpt-image-2",
        )
    )

    assert isinstance(renderer, OpenAIImagesRenderAdapter)
