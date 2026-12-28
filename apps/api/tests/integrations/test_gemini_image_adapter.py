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
from app.integrations.ai_render.gemini_image import GeminiImageRenderAdapter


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


def test_gemini_multimodal_edit_with_control_maps_and_seed() -> None:
    out_png = _sample_png(128, 96)
    ctrl_1 = _sample_png(64, 48)
    ctrl_2 = _sample_png(64, 48)
    captured: dict[str, object] = {}
    prepared_records: list[dict] = []
    request_ids: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["api_key"] = request.headers.get("x-goog-api-key")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "responseId": "gem-resp-1",
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "Rendered image"},
                                {
                                    "inlineData": {
                                        "mimeType": "image/png",
                                        "data": base64.b64encode(out_png).decode("ascii"),
                                    }
                                },
                            ]
                        }
                    }
                ],
                "usageMetadata": {"totalTokenCount": 512},
            },
        )

    adapter = GeminiImageRenderAdapter(
        api_key="test-gemini-key",
        endpoint_url=(
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-2.5-flash-image:generateContent"
        ),
        model="gemini-2.5-flash-image",
        size="2K",
        extra_parameters={"seed": 42},
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    result = adapter.render_scene(
        AiRenderRequest(
            job_id="job-g1",
            scene_id="scene-g1",
            room_type="living_room",
            style_code="modern_minimal",
            prompt="Render this room",
            negative_prompt="blurry",
            control_maps=[
                AiRenderControlMap(
                    name="whitebox.png",
                    url="https://storage.example/whitebox.png",
                    content_type="image/png",
                    size_bytes=len(ctrl_1),
                    role="whitebox",
                    inline_bytes=ctrl_1,
                ),
                AiRenderControlMap(
                    name="style.png",
                    url="https://storage.example/style.png",
                    content_type="image/png",
                    size_bytes=len(ctrl_2),
                    role="style_ref",
                    inline_bytes=ctrl_2,
                ),
            ],
            requested_output_size=(128, 96),
            on_provider_request_prepared=prepared_records.append,
            on_provider_request_id=request_ids.append,
        )
    )

    assert captured["api_key"] == "test-gemini-key"
    body = captured["body"]
    assert isinstance(body, dict)
    parts = body["contents"][0]["parts"]
    assert len(parts) == 3
    assert parts[0]["inlineData"]["mimeType"] == "image/png"
    assert parts[1]["inlineData"]["mimeType"] == "image/png"
    assert "图1=whitebox" in parts[2]["text"]
    assert "图2=风格参考图" in parts[2]["text"]
    assert "blurry" in parts[2]["text"]
    assert body["generationConfig"]["responseModalities"] == ["TEXT", "IMAGE"]
    assert body["generationConfig"]["imageConfig"]["aspectRatio"] == "4:3"
    assert body["generationConfig"]["seed"] == 42

    assert result.image_bytes == out_png
    assert result.mime_type == "image/png"
    assert (result.width, result.height) == (128, 96)
    assert result.provider_request_id == "gem-resp-1"
    assert result.usage_json == {"totalTokenCount": 512}
    assert result.seed == 42
    assert request_ids == ["gem-resp-1"]
    assert prepared_records[0]["image_roles"] == ["whitebox", "style_ref"]


@pytest.mark.parametrize(
    ("status_code", "expected_error"),
    [(429, AiRenderTransientError), (500, AiRenderTransientError), (400, AiRenderError)],
)
def test_gemini_error_status_mapping(
    status_code: int,
    expected_error: type[Exception],
) -> None:
    adapter = GeminiImageRenderAdapter(
        api_key="test-key",
        endpoint_url=(
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-2.5-flash-image:generateContent"
        ),
        model="gemini-2.5-flash-image",
        client=httpx.Client(
            transport=httpx.MockTransport(lambda _req: httpx.Response(status_code))
        ),
    )

    with pytest.raises(expected_error):
        adapter.render_scene(
            AiRenderRequest(
                job_id="job-g-err",
                scene_id="scene-g-err",
                room_type="living_room",
                style_code="modern_minimal",
                prompt="Test",
            )
        )
