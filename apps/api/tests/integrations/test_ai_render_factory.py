import base64
import socket

import httpx
import pytest

from app.core import secret_crypto
from app.domains.ai_models.errors import AiModelSecretMissingError
from app.domains.ai_models.models import AiModelConfig
from app.integrations.ai_render.ali_multimodal import AliMultimodalRenderAdapter
from app.integrations.ai_render.base import AiRenderRequest
from app.integrations.ai_render.factory import (
    ALI_GENERATION_PATH,
    OPENAI_GENERATION_PATH,
    build_ai_renderer_from_model,
    resolve_generation_url,
)
from app.integrations.ai_render.liblib_ultra import LiblibUltraRenderAdapter
from app.integrations.ai_render.openai_images import OpenAIImagesRenderAdapter


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
        ],
    )


def _entity(**changes: object) -> AiModelConfig:
    values: dict[str, object] = {
        "id": "model-config-1",
        "tenant_id": "tenant-1",
        "name": "Renderer",
        "provider_preset": "openai",
        "protocol": "openai_images",
        "endpoint_mode": "base_url",
        "endpoint": "https://model.example/v1",
        "model_id": "image-model",
        "api_key_ciphertext": "encrypted-key",
        "parameters_json": {},
        "is_default": False,
        "verification_status": "unverified",
    }
    values.update(changes)
    return AiModelConfig(**values)


def test_factory_builds_ali_multimodal_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(secret_crypto, "decrypt", lambda value: "ali-key")

    renderer = build_ai_renderer_from_model(
        _entity(
            protocol="ali_multimodal",
            endpoint="https://dashscope.example",
            parameters_json={"image_size": "2K", "timeout_seconds": 12},
        )
    )

    assert isinstance(renderer, AliMultimodalRenderAdapter)
    assert renderer.endpoint_url == f"https://dashscope.example{ALI_GENERATION_PATH}"
    assert renderer.size == "2K"


def test_factory_builds_openai_images_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(secret_crypto, "decrypt", lambda value: "openai-key")

    renderer = build_ai_renderer_from_model(
        _entity(parameters_json={"quality": "high", "output_format": "png"})
    )

    assert isinstance(renderer, OpenAIImagesRenderAdapter)
    assert renderer.generation_url is None
    assert str(renderer.client.base_url) == "https://model.example/v1/"
    assert (
        resolve_generation_url("openai_images", "base_url", "https://model.example/v1")
        == f"https://model.example/v1{OPENAI_GENERATION_PATH}"
    )


def test_factory_rejects_missing_secret() -> None:
    with pytest.raises(AiModelSecretMissingError):
        build_ai_renderer_from_model(_entity(api_key_ciphertext=""))


def test_factory_uses_full_url_without_appending_path() -> None:
    endpoint = "https://model.example/custom/generate"

    assert resolve_generation_url("openai_images", "full_url", endpoint) == endpoint


def test_factory_full_url_renderer_posts_exact_configured_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={
                "id": "full-url",
                "data": [{"b64_json": base64.b64encode(b"image").decode("ascii")}],
            },
        )

    monkeypatch.setattr(secret_crypto, "decrypt", lambda value: "openai-key")
    monkeypatch.setattr(
        "app.integrations.ai_render.openai_images.build_safe_http_client",
        lambda **kwargs: httpx.Client(transport=httpx.MockTransport(handler)),
    )
    renderer = build_ai_renderer_from_model(
        _entity(
            endpoint_mode="full_url",
            endpoint="https://model.example/custom/generate",
        )
    )

    renderer.render_scene(
        AiRenderRequest(
            job_id="job-1",
            scene_id="scene-1",
            room_type="living_room",
            style_code="modern_minimal",
        )
    )

    assert str(captured[0].url) == "https://model.example/custom/generate"


@pytest.mark.parametrize("protocol", ["unknown", "", "OPENAI"])
def test_factory_rejects_unknown_protocol(protocol: str) -> None:
    with pytest.raises(ValueError, match="protocol"):
        resolve_generation_url(protocol, "base_url", "https://model.example/v1")


@pytest.mark.parametrize("endpoint_mode", ["unknown", "", "BASE_URL"])
def test_factory_rejects_unknown_endpoint_mode(endpoint_mode: str) -> None:
    with pytest.raises(ValueError, match="endpoint mode"):
        resolve_generation_url("openai_images", endpoint_mode, "https://model.example/v1")


def test_factory_builds_unified_ali_adapter_for_wanxiang_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(secret_crypto, "decrypt", lambda value: "ali-key")

    renderer = build_ai_renderer_from_model(
        _entity(
            protocol="ali_multimodal",
            endpoint="https://dashscope.example",
            model_id="wan2.7-image-pro",
            parameters_json={"image_size": "1280*1280", "timeout_seconds": 300},
        )
    )

    assert isinstance(renderer, AliMultimodalRenderAdapter)
    assert renderer.endpoint_url == f"https://dashscope.example{ALI_GENERATION_PATH}"


def test_factory_builds_liblib_ultra_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(secret_crypto, "decrypt", lambda value: "AK123:SK456")

    renderer = build_ai_renderer_from_model(
        _entity(
            protocol="liblib_ultra",
            provider_preset="liblib",
            endpoint="https://openapi.liblibai.cloud",
            model_id="star-3-ultra",
            parameters_json={
                "image_size": "1280x1280", "control_type": "line",
                "ultra_template": "tpl-x", "poll_interval_seconds": 3.0,
            },
        )
    )

    assert isinstance(renderer, LiblibUltraRenderAdapter)
    assert renderer.access_key == "AK123" and renderer.secret_key == "SK456"
    assert renderer.base_url == "https://openapi.liblibai.cloud"
    assert (renderer.width, renderer.height) == (1280, 1280)
    assert renderer.ultra_template == "tpl-x"
    renderer.close()


def test_factory_liblib_base_url_not_path_appended() -> None:
    # liblib:base_url 直传,不拼 generation path(适配器内部管 ULTRA/STATUS 路径)
    assert (
        resolve_generation_url("liblib_ultra", "base_url", "https://openapi.liblibai.cloud/")
        == "https://openapi.liblibai.cloud"
    )


def test_factory_does_not_sniff_token_plan_url_as_protocol(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(secret_crypto, "decrypt", lambda value: "openai-key")

    renderer = build_ai_renderer_from_model(
        _entity(
            protocol="openai_images",
            endpoint="https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
            model_id="qwen-image-2.0-pro",
        )
    )

    assert isinstance(renderer, OpenAIImagesRenderAdapter)
