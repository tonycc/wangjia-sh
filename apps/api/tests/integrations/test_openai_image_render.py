import base64
import json
import socket

import httpx
import pytest

from app.core.config import Settings
from app.integrations.ai_render.base import AiRenderError, AiRenderRequest
from app.integrations.ai_render.openai_images import OpenAIImagesRenderAdapter
from app.workers.tasks import build_ai_renderer


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
        ],
    )


def test_openai_images_adapter_posts_generation_request_and_decodes_image() -> None:
    captured_requests: list[httpx.Request] = []
    image_bytes = b"fake-openai-image"

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        return httpx.Response(
            200,
            json={
                "id": "imgresp-001",
                "data": [
                    {
                        "b64_json": base64.b64encode(image_bytes).decode("ascii"),
                    }
                ],
            },
        )

    adapter = OpenAIImagesRenderAdapter(
        api_key="test-openai-key",
        client=httpx.Client(
            base_url="https://api.openai.test/v1",
            transport=httpx.MockTransport(handler),
        ),
        model="gpt-image-2",
        size="1024x1024",
        quality="low",
        output_format="jpeg",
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

    assert result.image_bytes == image_bytes
    assert result.image_url == "openai://images/imgresp-001"
    assert result.mime_type == "image/jpeg"
    assert result.width == 1024
    assert result.height == 1024
    assert result.provider_request_id == "imgresp-001"

    assert len(captured_requests) == 1
    request = captured_requests[0]
    assert request.method == "POST"
    assert request.url.path == "/v1/images/generations"
    assert request.headers["authorization"] == "Bearer test-openai-key"
    payload = json.loads(request.content)
    assert payload["model"] == "gpt-image-2"
    assert payload["size"] == "1024x1024"
    assert payload["quality"] == "low"
    assert payload["output_format"] == "jpeg"
    assert payload["n"] == 1
    assert "living room" in payload["prompt"]
    assert "modern minimal" in payload["prompt"]
    assert "Floor-plan constraints:" in payload["prompt"]
    assert "Keep 5 structural wall segment(s)" in payload["prompt"]
    assert "Preserve opening layout" in payload["prompt"]
    assert "no text" in payload["prompt"]


def test_openai_images_adapter_strips_wrapping_quotes_from_api_key() -> None:
    captured_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        return httpx.Response(
            200,
            json={
                "id": "imgresp-001",
                "data": [
                    {
                        "b64_json": base64.b64encode(b"image").decode("ascii"),
                    }
                ],
            },
        )

    adapter = OpenAIImagesRenderAdapter(
        api_key=" “test-openai-key” ",
        client=httpx.Client(
            base_url="https://api.openai.test/v1",
            transport=httpx.MockTransport(handler),
        ),
    )

    adapter.render_scene(
        AiRenderRequest(
            job_id="job-001",
            scene_id="scene-001",
            room_type="living_room",
            style_code="modern_minimal",
        )
    )

    assert captured_requests[0].headers["authorization"] == "Bearer test-openai-key"


def test_openai_images_adapter_uses_configured_base_url() -> None:
    adapter = OpenAIImagesRenderAdapter(
        api_key="test-openai-key",
        base_url="https://compatible-provider.test/v1",
    )

    assert str(adapter.client.base_url) == "https://compatible-provider.test/v1/"


@pytest.mark.parametrize("with_control_maps", [False, True])
def test_openai_images_adapter_posts_exact_full_generation_url(
    with_control_maps: bool,
) -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={
                "id": "full-url-1",
                "data": [{"b64_json": base64.b64encode(b"image").decode("ascii")}],
            },
        )

    adapter = OpenAIImagesRenderAdapter(
        api_key="key",
        generation_url="https://provider.test/custom/image-operation",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    control_maps = []
    if with_control_maps:
        control_maps = [
            {
                "name": "room-mask",
                "url": "https://assets.test/room-mask.png",
                "content_type": "image/png",
                "size_bytes": 42,
            }
        ]

    adapter.render_scene(
        AiRenderRequest(
            job_id="job-1",
            scene_id="scene-1",
            room_type="living_room",
            style_code="modern_minimal",
            control_maps=control_maps,
        )
    )

    assert str(captured[0].url) == "https://provider.test/custom/image-operation"


def test_worker_openai_renderer_uses_configured_base_url() -> None:
    renderer = build_ai_renderer(
        Settings(
            openai_api_key="test-openai-key",
            openai_base_url="https://compatible-provider.test/v1",
        )
    )

    assert isinstance(renderer, OpenAIImagesRenderAdapter)
    assert str(renderer.client.base_url) == "https://compatible-provider.test/v1/"


def test_openai_images_adapter_posts_edit_request_when_control_maps_are_present() -> None:
    captured_requests: list[httpx.Request] = []
    image_bytes = b"fake-openai-edited-image"

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        return httpx.Response(
            200,
            json={
                "id": "imgedit-001",
                "data": [
                    {
                        "b64_json": base64.b64encode(image_bytes).decode("ascii"),
                    }
                ],
            },
        )

    adapter = OpenAIImagesRenderAdapter(
        api_key="test-openai-key",
        client=httpx.Client(
            base_url="https://api.openai.test/v1",
            transport=httpx.MockTransport(handler),
        ),
        model="gpt-image-2",
        size="1024x1024",
        quality="low",
        output_format="jpeg",
    )

    result = adapter.render_scene(
        AiRenderRequest(
            job_id="job-001",
            scene_id="scene-001",
            room_type="living_room",
            style_code="modern_minimal",
            control_maps=[
                {
                    "name": "room-mask",
                    "url": "https://assets.test/control-maps/room-mask.png",
                    "content_type": "image/png",
                    "size_bytes": 128,
                },
                {
                    "name": "wall-lines",
                    "url": "https://assets.test/control-maps/wall-lines.png",
                    "content_type": "image/png",
                    "size_bytes": 256,
                },
            ],
        )
    )

    assert result.image_bytes == image_bytes
    assert result.image_url == "openai://images/imgedit-001"

    assert len(captured_requests) == 1
    request = captured_requests[0]
    assert request.method == "POST"
    assert request.url.path == "/v1/images/edits"
    payload = json.loads(request.content)
    assert payload["model"] == "gpt-image-2"
    assert payload["size"] == "1024x1024"
    assert payload["quality"] == "low"
    assert payload["output_format"] == "jpeg"
    assert payload["n"] == 1
    assert payload["images"] == [
        {"image_url": "https://assets.test/control-maps/room-mask.png"},
        {"image_url": "https://assets.test/control-maps/wall-lines.png"},
    ]
    assert "Use the attached structural control maps" in payload["prompt"]


def test_openai_images_adapter_raises_render_error_for_provider_error() -> None:
    adapter = OpenAIImagesRenderAdapter(
        api_key="test-openai-key",
        client=httpx.Client(
            base_url="https://api.openai.test/v1",
            transport=httpx.MockTransport(
                lambda request: httpx.Response(500, json={"error": {"message": "boom"}})
            ),
        ),
    )

    with pytest.raises(AiRenderError, match="OpenAI image generation failed"):
        adapter.render_scene(
            AiRenderRequest(
                job_id="job-001",
                scene_id="scene-001",
                room_type="living_room",
                style_code="modern_minimal",
            )
        )


def test_openai_images_adapter_raises_render_error_when_image_data_is_missing() -> None:
    adapter = OpenAIImagesRenderAdapter(
        api_key="test-openai-key",
        client=httpx.Client(
            base_url="https://api.openai.test/v1",
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json={"id": "imgresp-001", "data": [{}]})
            ),
        ),
    )

    with pytest.raises(AiRenderError, match="missing image data"):
        adapter.render_scene(
            AiRenderRequest(
                job_id="job-001",
                scene_id="scene-001",
                room_type="living_room",
                style_code="modern_minimal",
            )
        )
