import base64
import json
import socket
from io import BytesIO

import httpx
import pytest
from PIL import Image

from app.integrations.ai_render.base import (
    AiRenderControlMap,
    AiRenderError,
    AiRenderRequest,
    AiRenderTransientError,
)
from app.integrations.ai_render.openai_images import OpenAiImagesRenderAdapter


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )


def _sample_png(width: int = 128, height: int = 96) -> bytes:
    img = Image.new("RGB", (width, height))
    pixels = img.load()
    assert pixels is not None
    for y in range(height):
        for x in range(width):
            pixels[x, y] = ((x * 5) % 256, (y * 7) % 256, ((x + y) * 3) % 256)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_openai_generations_json_with_b64_output() -> None:
    png_bytes = _sample_png(128, 96)
    captured: dict[str, object] = {}
    prepared_records: list[dict] = []
    request_ids: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            headers={"x-request-id": "req-openai-1"},
            json={
                "created": 1700000000,
                "data": [{"b64_json": base64.b64encode(png_bytes).decode("ascii")}],
                "usage": {"total_tokens": 321},
            },
        )

    adapter = OpenAiImagesRenderAdapter(
        api_key="test-openai-key",
        endpoint_url="https://api.openai.com/v1/images/generations",
        edits_url="https://api.openai.com/v1/images/edits",
        model="gpt-image-1",
        size="1024x1024",
        quality="high",
        output_format="png",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    result = adapter.render_scene(
        AiRenderRequest(
            job_id="job-1",
            scene_id="scene-1",
            room_type="living_room",
            style_code="modern_minimal",
            prompt="Modern living room",
            negative_prompt="watermark",
            on_provider_request_prepared=prepared_records.append,
            on_provider_request_id=request_ids.append,
        )
    )

    assert captured["url"] == "https://api.openai.com/v1/images/generations"
    assert captured["auth"] == "Bearer test-openai-key"
    body = captured["body"]
    assert isinstance(body, dict)
    assert body["model"] == "gpt-image-1"
    assert body["size"] == "1024x1024"
    assert body["quality"] == "high"
    assert "watermark" in body["prompt"]

    assert result.image_bytes == png_bytes
    assert result.mime_type == "image/png"
    assert (result.width, result.height) == (128, 96)
    assert result.provider_request_id == "req-openai-1"
    assert result.usage_json == {"total_tokens": 321}
    assert request_ids == ["req-openai-1"]
    assert prepared_records[0]["mode"] == "generations"


def test_openai_edits_multipart_with_multiple_control_maps_and_url_download() -> None:
    png_bytes = _sample_png(128, 96)
    control_1 = _sample_png(64, 48)
    control_2 = _sample_png(64, 48)
    seen_urls: list[str] = []
    seen_body_text: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        if request.method == "POST":
            seen_body_text.append(request.content.decode("latin1"))
            return httpx.Response(
                200,
                headers={"x-request-id": "req-openai-edit-2"},
                json={"data": [{"url": "https://cdn.openai.example/out.png"}]},
            )
        return httpx.Response(200, headers={"content-type": "image/png"}, content=png_bytes)

    adapter = OpenAiImagesRenderAdapter(
        api_key="test-openai-key",
        endpoint_url="https://api.openai.com/v1/images/generations",
        edits_url="https://api.openai.com/v1/images/edits",
        model="gpt-image-1",
        size="1024x1024",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    result = adapter.render_scene(
        AiRenderRequest(
            job_id="job-2",
            scene_id="scene-2",
            room_type="living_room",
            style_code="japandi",
            prompt="Keep layout strictly",
            control_maps=[
                AiRenderControlMap(
                    name="whitebox.png",
                    url="https://storage.example/whitebox.png",
                    content_type="image/png",
                    size_bytes=len(control_1),
                    role="whitebox",
                    inline_bytes=control_1,
                ),
                AiRenderControlMap(
                    name="style.png",
                    url="https://storage.example/style.png",
                    content_type="image/png",
                    size_bytes=len(control_2),
                    role="style_ref",
                    inline_bytes=control_2,
                ),
            ],
            requested_output_size=(128, 96),
        )
    )

    assert seen_urls == [
        "https://api.openai.com/v1/images/edits",
        "https://cdn.openai.example/out.png",
    ]
    assert 'name="image[]"' in seen_body_text[0]
    assert 'name="size"\r\n\r\n1536x1024' in seen_body_text[0]
    assert "whitebox.png" in seen_body_text[0]
    assert "style.png" in seen_body_text[0]
    assert result.provider_request_id == "req-openai-edit-2"
    assert (result.width, result.height) == (128, 96)


def test_openai_accepts_non_4_3_output_size_and_rejects_blank_image() -> None:
    # 上游返回 1536x1024（3:2）或 1024x1024（1:1）时，不再被 1536x1152 硬容差拦截
    output_3_2 = _sample_png(1536, 1024)
    adapter = OpenAiImagesRenderAdapter(
        api_key="test-key",
        endpoint_url="https://api.openai.com/v1/images/generations",
        model="gpt-image-1",
        client=httpx.Client(
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "b64_json": "data:image/png;base64,"
                                + base64.b64encode(output_3_2).decode("ascii")
                            }
                        ]
                    },
                )
            )
        ),
    )

    result = adapter.render_scene(
        AiRenderRequest(
            job_id="job-3-2",
            scene_id="scene-3-2",
            room_type="living_room",
            style_code="modern_minimal",
            prompt="Test",
            requested_output_size=(1536, 1152),
        )
    )
    assert (result.width, result.height) == (1536, 1024)


@pytest.mark.parametrize(
    ("status_code", "expected_error"),
    [(429, AiRenderTransientError), (503, AiRenderTransientError), (400, AiRenderError)],
)
def test_openai_error_status_mapping(
    status_code: int,
    expected_error: type[Exception],
) -> None:
    adapter = OpenAiImagesRenderAdapter(
        api_key="test-key",
        endpoint_url="https://api.openai.com/v1/images/generations",
        model="gpt-image-1",
        client=httpx.Client(
            transport=httpx.MockTransport(lambda _req: httpx.Response(status_code))
        ),
    )

    with pytest.raises(expected_error):
        adapter.render_scene(
            AiRenderRequest(
                job_id="job-err",
                scene_id="scene-err",
                room_type="living_room",
                style_code="modern_minimal",
                prompt="Test",
            )
        )
