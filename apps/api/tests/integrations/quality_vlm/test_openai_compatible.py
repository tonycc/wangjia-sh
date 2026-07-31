"""Quality VLM OpenAI-compatible adapter tests (Stage B2 / Task B2.4)."""

import base64
import hashlib
import io
import json
import socket
from pathlib import Path

import httpx
import pytest
from PIL import Image

from app.domains.rendering import error_codes
from app.domains.rendering.semantic_expectation import (
    CameraExpectationV1,
    SemanticExpectationV1,
    VisibleFurnitureExpectationV1,
    VisibleOpeningExpectationV1,
)
from app.integrations.quality_vlm.base import (
    Q3_PROMPT_TEMPLATE_V1,
    Q3_PROMPT_TEMPLATE_V2,
    QualityVlmError,
    QualityVlmImage,
    QualityVlmRequest,
    QualityVlmResponseInvalidError,
    QualityVlmTransientError,
    resize_quality_vlm_image,
)
from app.integrations.quality_vlm.openai_compatible import OpenAICompatibleQualityVlmAdapter

FIXTURES_DIR = Path(__file__).parents[2] / "domains" / "rendering" / "fixtures"


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep URL safety enabled while isolating provider tests from real DNS."""

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
        ],
    )


def _expectation() -> SemanticExpectationV1:
    return SemanticExpectationV1(
        room_type="bedroom",
        visible_openings=(
            VisibleOpeningExpectationV1("window-01", "window", "right", (0.7, 0.2, 0.9, 0.8)),
        ),
        visible_core_furniture=(
            VisibleFurnitureExpectationV1("bed-01", "bed", (0.2, 0.4, 0.8, 0.9), 1.0, 0.0),
        ),
        camera=CameraExpectationV1(0.42, "front", ((0.05, 0.05, 0.95, 0.95),)),
        input_hashes={
            "scene_spec_hash": "a" * 64,
            "camera_hash": "b" * 64,
            "layout_hash": "c" * 64,
            "control_bundle_hash": "d" * 64,
            "instance_map_hash": "e" * 64,
        },
    )


def _image(role: str) -> QualityVlmImage:
    content = role.encode("ascii")
    return QualityVlmImage(
        role=role,
        content=content,
        mime_type="image/png",
        width=32,
        height=32,
        content_hash=hashlib.sha256(content).hexdigest(),
    )


def _request(*, prompt_template_version: str | None = None) -> QualityVlmRequest:
    options = (
        {"prompt_template_version": prompt_template_version}
        if prompt_template_version is not None
        else {}
    )
    return QualityVlmRequest(
        effect_image=_image("effect"),
        whitebox_image=_image("whitebox"),
        semantic_image=_image("semantic"),
        instance_image=_image("instance"),
        expectation=_expectation(),
        **options,
    )


def _report_payload() -> dict:
    return json.loads(
        (FIXTURES_DIR / "semantic_quality_report_v1_golden.json").read_text(encoding="utf-8")
    )


def _success_response(content: str | None = None) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "quality-request-1",
            "choices": [{"message": {"content": content or json.dumps(_report_payload())}}],
            "usage": {"input_tokens": 123, "output_tokens": 45},
        },
    )


def _adapter(handler: object, **changes: object) -> OpenAICompatibleQualityVlmAdapter:
    options: dict[str, object] = {
        "api_key": "quality-secret",
        "endpoint_url": "https://quality.example/v1/chat/completions",
        "model": "qwen-vl-max",
        "max_images": 4,
        "max_pixels_per_image": 4096,
        "timeout_seconds": 30,
        "client": httpx.Client(transport=httpx.MockTransport(handler)),  # type: ignore[arg-type]
    }
    options.update(changes)
    return OpenAICompatibleQualityVlmAdapter(**options)  # type: ignore[arg-type]


def test_serializes_exact_image_order_and_strict_json_request() -> None:
    captured: list[httpx.Request] = []
    adapter = _adapter(lambda request: (captured.append(request), _success_response())[1])

    result = adapter.evaluate(_request())

    body = json.loads(captured[0].content)
    content = body["messages"][0]["content"]
    assert [
        item["image_url"]["url"]
        for item in content[:-1]
    ] == [
        f"data:image/png;base64,{base64.b64encode(role.encode()).decode()}"
        for role in ("effect", "whitebox", "semantic", "instance")
    ]
    assert content[-1]["type"] == "text"
    assert "semantic-quality-report-v1" in content[-1]["text"]
    assert "room_type_match" in content[-1]["text"]
    assert "unknown_reason" in content[-1]["text"]
    assert "no per-image keys" in content[-1]["text"]
    assert "semantic_footprint_v1" in content[-1]["text"]
    assert "wireframe_or_placeholder_detected=true" in content[-1]["text"]
    assert "colored solid boxes" in content[-1]["text"]
    assert body["response_format"] == {"type": "json_object"}
    assert body["temperature"] == 0
    assert result.provider_request_id == "quality-request-1"
    assert result.usage_json == {"input_tokens": 123, "output_tokens": 45}


def test_historical_prompt_does_not_gain_filled_v3_direction_policy() -> None:
    captured: list[httpx.Request] = []
    adapter = _adapter(lambda request: (captured.append(request), _success_response())[1])

    adapter.evaluate(_request(prompt_template_version=Q3_PROMPT_TEMPLATE_V1))

    body = json.loads(captured[0].content)
    summary = body["messages"][0]["content"][-1]["text"]
    assert "headboard side" not in summary
    assert "wall attachment" not in summary


def test_v2_prompt_retains_filled_v3_direction_policy() -> None:
    captured: list[httpx.Request] = []
    adapter = _adapter(lambda request: (captured.append(request), _success_response())[1])

    adapter.evaluate(_request(prompt_template_version=Q3_PROMPT_TEMPLATE_V2))

    body = json.loads(captured[0].content)
    summary = body["messages"][0]["content"][-1]["text"]
    assert "headboard side" in summary
    assert "furniture_position_match=false" in summary


def test_rejects_markdown_fence_and_missing_schema_fields() -> None:
    fenced = chr(96) * 3 + "json\n{}"
    with pytest.raises(QualityVlmError) as captured:
        _adapter(lambda request: _success_response(fenced)).evaluate(_request())
    assert captured.value.error_code == error_codes.QUALITY_VLM_RESPONSE_INVALID

    with pytest.raises(QualityVlmError) as captured:
        _adapter(lambda request: _success_response("{}")).evaluate(_request())
    assert captured.value.error_code == error_codes.QUALITY_VLM_RESPONSE_INVALID


def test_invalid_response_preserves_only_safe_provider_receipt() -> None:
    response = _success_response("{}")

    with pytest.raises(QualityVlmResponseInvalidError) as captured:
        _adapter(lambda request: response).evaluate(_request())

    assert captured.value.error_code == error_codes.QUALITY_VLM_RESPONSE_INVALID
    assert captured.value.response_hash == hashlib.sha256(response.content).hexdigest()
    assert captured.value.provider_request_id == "quality-request-1"
    assert captured.value.usage_json == {"input_tokens": 123, "output_tokens": 45}
    assert "{}" not in str(vars(captured.value))


def test_empty_provider_choices_is_a_retryable_invalid_response() -> None:
    response = httpx.Response(
        200,
        json={
            "id": "quality-request-empty",
            "choices": [],
            "usage": {"input_tokens": 10, "output_tokens": 1},
        },
    )

    with pytest.raises(QualityVlmResponseInvalidError) as captured:
        _adapter(lambda request: response).evaluate(_request())

    assert captured.value.provider_request_id == "quality-request-empty"
    assert captured.value.usage_json == {"input_tokens": 10, "output_tokens": 1}


def test_accepts_qwen_single_key_report_wrapper_but_rejects_extra_wrapper_fields() -> None:
    wrapped = json.dumps({"semantic_quality_report": _report_payload()})
    result = _adapter(lambda request: _success_response(wrapped)).evaluate(_request())
    assert result.report.decision == "PASS"

    extra_wrapper = json.dumps(
        {"semantic_quality_report": _report_payload(), "metadata": {"provider": "qwen"}}
    )
    with pytest.raises(QualityVlmError) as captured:
        _adapter(lambda request: _success_response(extra_wrapper)).evaluate(_request())
    assert captured.value.error_code == error_codes.QUALITY_VLM_RESPONSE_INVALID


@pytest.mark.parametrize(
    ("response", "error_type", "error_code"),
    [
        (httpx.Response(429), QualityVlmTransientError, error_codes.QUALITY_VLM_RATE_LIMITED),
        (httpx.Response(503), QualityVlmTransientError, error_codes.QUALITY_VLM_PROVIDER_ERROR),
        (httpx.Response(400), QualityVlmError, error_codes.QUALITY_VLM_PROVIDER_ERROR),
    ],
)
def test_status_errors_are_stably_mapped(
    response: httpx.Response, error_type: type[QualityVlmError], error_code: str
) -> None:
    with pytest.raises(error_type) as captured:
        _adapter(lambda request: response).evaluate(_request())
    assert captured.value.error_code == error_code


def test_timeout_is_stably_mapped() -> None:
    def raise_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(QualityVlmTransientError) as captured:
        _adapter(raise_timeout).evaluate(_request())
    assert captured.value.error_code == error_codes.QUALITY_VLM_TIMEOUT


def test_logs_only_hashes_not_base64_or_prompt(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO")
    adapter = _adapter(lambda request: _success_response())
    adapter.evaluate(_request())

    logs = caplog.text
    assert "quality_vlm.evaluate.succeeded" in logs
    assert hashlib.sha256(b"effect").hexdigest() in logs
    assert base64.b64encode(b"effect").decode() not in logs
    assert "Frozen expectation summary" not in logs


def test_rejects_image_count_and_pixel_cap_before_call() -> None:
    adapter = _adapter(
        lambda request: pytest.fail("provider must not be called"), max_pixels_per_image=1
    )
    with pytest.raises(QualityVlmError) as captured:
        adapter.evaluate(_request())
    assert captured.value.error_code == error_codes.QUALITY_VLM_PROVIDER_ERROR


def test_resizes_quality_image_to_frozen_pixel_cap_and_rehashes() -> None:
    output = io.BytesIO()
    Image.new("RGB", (1280, 1280), "white").save(output, format="PNG")
    source = output.getvalue()
    image = QualityVlmImage(
        role="effect",
        content=source,
        mime_type="image/png",
        width=1280,
        height=1280,
        content_hash=hashlib.sha256(source).hexdigest(),
    )

    resized = resize_quality_vlm_image(image, max_pixels=1_048_576)

    assert (resized.width, resized.height) == (1024, 1024)
    assert resized.width * resized.height <= 1_048_576
    assert resized.content_hash == hashlib.sha256(resized.content).hexdigest()
