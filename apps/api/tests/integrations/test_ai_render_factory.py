import socket

import pytest

from app.core import secret_crypto
from app.domains.ai_models.models import AiModelConfig
from app.integrations.ai_render.ali_multimodal import AliMultimodalRenderAdapter
from app.integrations.ai_render.factory import (
    ALI_GENERATION_PATH,
    OPENAI_EDITS_PATH,
    OPENAI_GENERATIONS_PATH,
    RendererConfigError,
    build_ai_renderer_from_model,
    resolve_generation_url,
    resolve_openai_edits_url,
)
from app.integrations.ai_render.gemini_image import GeminiImageRenderAdapter
from app.integrations.ai_render.openai_images import OpenAiImagesRenderAdapter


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
        "provider_preset": "wanxiang",
        "protocol": "ali_multimodal",
        "endpoint_mode": "base_url",
        "endpoint": "https://dashscope.example",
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
            parameters_json={"image_size": "2K", "timeout_seconds": 12},
        )
    )

    assert isinstance(renderer, AliMultimodalRenderAdapter)
    assert renderer.endpoint_url == f"https://dashscope.example{ALI_GENERATION_PATH}"
    assert renderer.size == "2K"


def test_factory_rejects_missing_secret() -> None:
    with pytest.raises(RendererConfigError):
        build_ai_renderer_from_model(_entity(api_key_ciphertext=""))


def test_factory_uses_full_url_without_appending_path() -> None:
    endpoint = "https://model.example/custom/generate"

    assert resolve_generation_url("ali_multimodal", "full_url", endpoint) == endpoint


@pytest.mark.parametrize(
    "protocol", ["unknown", "", "OPENAI", "liblib_ultra"]
)
def test_factory_rejects_unknown_protocol(protocol: str) -> None:
    with pytest.raises(RendererConfigError, match="protocol"):
        resolve_generation_url(protocol, "base_url", "https://model.example/v1")


@pytest.mark.parametrize("endpoint_mode", ["unknown", "", "BASE_URL"])
def test_factory_rejects_unknown_endpoint_mode(endpoint_mode: str) -> None:
    with pytest.raises(RendererConfigError, match="endpoint mode"):
        resolve_generation_url("ali_multimodal", endpoint_mode, "https://model.example/v1")


def test_factory_builds_unified_ali_adapter_for_wanxiang_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(secret_crypto, "decrypt", lambda value: "ali-key")

    renderer = build_ai_renderer_from_model(
        _entity(
            model_id="wan2.7-image-pro",
            parameters_json={"image_size": "1280*1280", "timeout_seconds": 300},
        )
    )

    assert isinstance(renderer, AliMultimodalRenderAdapter)
    assert renderer.endpoint_url == f"https://dashscope.example{ALI_GENERATION_PATH}"


def test_factory_builds_openai_images_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(secret_crypto, "decrypt", lambda value: "openai-key")

    renderer = build_ai_renderer_from_model(
        _entity(
            provider_preset="openai",
            protocol="openai_images",
            endpoint="https://api.openai.com",
            model_id="gpt-image-1",
            parameters_json={"image_size": "1536x1024", "quality": "high", "timeout_seconds": 120},
        )
    )

    assert isinstance(renderer, OpenAiImagesRenderAdapter)
    assert renderer.endpoint_url == f"https://api.openai.com{OPENAI_GENERATIONS_PATH}"
    assert renderer.edits_url == f"https://api.openai.com{OPENAI_EDITS_PATH}"
    assert renderer.size == "1536x1024"
    assert renderer.quality == "high"

    # base_url 已包含 /v1 时不重复拼接
    assert (
        resolve_generation_url("openai_images", "base_url", "https://proxy.example/v1")
        == "https://proxy.example/v1/images/generations"
    )
    assert (
        resolve_openai_edits_url("base_url", "https://proxy.example/v1")
        == "https://proxy.example/v1/images/edits"
    )


def test_factory_builds_gemini_image_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(secret_crypto, "decrypt", lambda value: "gemini-key")

    renderer = build_ai_renderer_from_model(
        _entity(
            provider_preset="gemini",
            protocol="gemini_image",
            endpoint="https://generativelanguage.googleapis.com",
            model_id="gemini-2.5-flash-image",
            parameters_json={"image_size": "2K", "timeout_seconds": 150},
        )
    )

    assert isinstance(renderer, GeminiImageRenderAdapter)
    assert (
        renderer.endpoint_url
        == "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-image:generateContent"
    )
    assert renderer.size == "2K"


def test_factory_rejects_unsupported_protocol_at_build(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(secret_crypto, "decrypt", lambda value: "any-key")
    with pytest.raises(RendererConfigError, match="protocol"):
        build_ai_renderer_from_model(_entity(protocol="liblib_ultra"))
