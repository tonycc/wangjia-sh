import socket

import pytest

from app.core import secret_crypto
from app.domains.ai_models.models import AiModelConfig
from app.integrations.ai_render.ali_multimodal import AliMultimodalRenderAdapter
from app.integrations.ai_render.factory import (
    ALI_GENERATION_PATH,
    RendererConfigError,
    build_ai_renderer_from_model,
    resolve_generation_url,
)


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
    "protocol", ["unknown", "", "OPENAI", "liblib_ultra", "openai_images"]
)
def test_factory_rejects_unknown_protocol(protocol: str) -> None:
    # liblib_ultra / openai_images 已随阶段 D 删除,SUPPORTED_PROTOCOLS 只含
    # ali_multimodal → 与未知协议同判拒绝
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


def test_factory_rejects_non_ali_protocol_at_build(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 阶段 D 后 build_ai_renderer_from_model 只支持 ali_multimodal;
    # 已删除协议(openai_images)与未知协议同判拒绝,不再走兜底分支。
    monkeypatch.setattr(secret_crypto, "decrypt", lambda value: "any-key")
    with pytest.raises(RendererConfigError, match="protocol"):
        build_ai_renderer_from_model(_entity(protocol="openai_images"))
