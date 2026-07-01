import base64
import json
import socket
import traceback

import httpx
import pytest

from app.core import secret_crypto
from app.domains.ai_models.models import AiModelConfig
from app.integrations.ai_render.base import AiRenderError, AiRenderRequest
from app.integrations.ai_render.factory import build_ai_renderer_from_model
from app.integrations.ai_render.openai_images import OpenAIImagesRenderAdapter
from app.integrations.ai_render.safe_http import MAX_PROVIDER_JSON_BYTES


class TrackingStream(httpx.SyncByteStream):
    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = chunks
        self.closed = False

    def __iter__(self):
        yield from self.chunks

    def close(self) -> None:
        self.closed = True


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
    renderer = build_ai_renderer_from_model(
        AiModelConfig(
            id="model-config-1",
            tenant_id="tenant-1",
            name="Renderer",
            provider_preset="openai",
            protocol="openai_images",
            endpoint_mode="base_url",
            endpoint="https://compatible-provider.test/v1",
            model_id="gpt-image-2",
            api_key_ciphertext=secret_crypto.encrypt("test-openai-key"),
            parameters_json={},
            is_default=True,
            verification_status="passed",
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


def test_openai_adapter_rejects_provider_content_length_over_limit_and_closes() -> None:
    stream = TrackingStream([b"not-read"])
    adapter = OpenAIImagesRenderAdapter(
        api_key="key",
        client=httpx.Client(
            base_url="https://api.openai.test/v1",
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200,
                    headers={"content-length": str(MAX_PROVIDER_JSON_BYTES + 1)},
                    stream=stream,
                )
            ),
        ),
    )

    with pytest.raises(AiRenderError, match="exceeds size limit"):
        adapter.render_scene(
            AiRenderRequest(
                job_id="job",
                scene_id="scene",
                room_type="living_room",
                style_code="modern",
            )
        )

    assert stream.closed is True


def test_openai_adapter_rejects_bad_json_and_invalid_base64() -> None:
    responses = iter(
        [
            httpx.Response(200, content=b"not-json"),
            httpx.Response(200, json={"data": [{"b64_json": "!!!!"}]}),
        ]
    )
    adapter = OpenAIImagesRenderAdapter(
        api_key="key",
        client=httpx.Client(
            base_url="https://api.openai.test/v1",
            transport=httpx.MockTransport(lambda request: next(responses)),
        ),
    )
    request = AiRenderRequest(
        job_id="job",
        scene_id="scene",
        room_type="living_room",
        style_code="modern",
    )

    with pytest.raises(AiRenderError, match="invalid JSON"):
        adapter.render_scene(request)
    with pytest.raises(AiRenderError, match="invalid image data"):
        adapter.render_scene(request)


def test_openai_adapter_rejects_redirect_and_redacts_error_body() -> None:
    secret = "sk-sensitive-upstream-body"
    adapter = OpenAIImagesRenderAdapter(
        api_key="key",
        client=httpx.Client(
            base_url="https://api.openai.test/v1",
            transport=httpx.MockTransport(
                lambda request: httpx.Response(302, text=secret)
            ),
        ),
    )

    with pytest.raises(AiRenderError) as captured:
        adapter.render_scene(
            AiRenderRequest(
                job_id="job",
                scene_id="scene",
                room_type="living_room",
                style_code="modern",
            )
        )

    assert "302" in str(captured.value)
    assert secret not in str(captured.value)


def test_openai_adapter_converts_network_error_without_leaking_url() -> None:
    secret = "secret-query-value"

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"failed {request.url}?token={secret}", request=request)

    adapter = OpenAIImagesRenderAdapter(
        api_key="key",
        client=httpx.Client(
            base_url="https://api.openai.test/v1",
            transport=httpx.MockTransport(handler),
        ),
    )

    with pytest.raises(AiRenderError) as captured:
        adapter.render_scene(
            AiRenderRequest(
                job_id="job",
                scene_id="scene",
                room_type="living_room",
                style_code="modern",
            )
        )

    formatted = "".join(traceback.format_exception(captured.value))
    assert captured.value.__cause__ is None
    assert captured.value.__suppress_context__ is True
    assert secret not in str(captured.value)
    assert "api.openai.test" not in str(captured.value)
    assert secret not in formatted


def test_openai_adapter_only_closes_owned_client(monkeypatch: pytest.MonkeyPatch) -> None:
    owned_client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200)))
    owned_close_calls = 0
    injected_close_calls = 0
    original_owned_close = owned_client.close

    def close_owned() -> None:
        nonlocal owned_close_calls
        owned_close_calls += 1
        original_owned_close()

    monkeypatch.setattr(owned_client, "close", close_owned)
    monkeypatch.setattr(
        "app.integrations.ai_render.openai_images.build_safe_http_client",
        lambda **kwargs: owned_client,
    )
    owned = OpenAIImagesRenderAdapter(api_key="key")
    injected_client = httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200))
    )
    original_injected_close = injected_client.close

    def close_injected() -> None:
        nonlocal injected_close_calls
        injected_close_calls += 1
        original_injected_close()

    monkeypatch.setattr(injected_client, "close", close_injected)
    injected = OpenAIImagesRenderAdapter(api_key="key", client=injected_client)

    owned.close()
    injected.close()

    assert owned_close_calls == 1
    assert injected_close_calls == 0
    injected_client.close = original_injected_close
    injected_client.close()
