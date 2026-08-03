"""Quality VLM factory tests (Stage B2 / Task B2.4)."""

import socket

import httpx
import pytest

from app.core import secret_crypto
from app.domains.ai_models.models import AiModelConfig
from app.domains.rendering import error_codes
from app.integrations.quality_vlm.base import QualityVlmError
from app.integrations.quality_vlm.factory import (
    QUALITY_CHAT_COMPLETIONS_PATH,
    build_quality_vlm_adapter,
    resolve_quality_vlm_url,
)
from app.integrations.quality_vlm.openai_compatible import OpenAICompatibleQualityVlmAdapter

CAPABILITIES = {
    "supports_multi_image": True,
    "supports_structured_json": True,
    "max_images": 4,
    "max_pixels_per_image": 1048576,
    "region": "cn-beijing",
}


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep URL safety enabled while isolating factory tests from real DNS."""

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
        ],
    )


def _entity(**changes: object) -> AiModelConfig:
    values: dict[str, object] = {
        "id": "quality-model-1",
        "tenant_id": "tenant-1",
        "name": "Quality VLM",
        "provider_preset": "openai",
        "protocol": "ali_multimodal",
        "endpoint_mode": "base_url",
        "endpoint": "https://quality.example/v1",
        "model_id": "qwen-vl-max",
        "api_key_ciphertext": "encrypted-key",
        "parameters_json": {"quality_vlm": CAPABILITIES, "timeout_seconds": 42},
        "is_default": False,
        "verification_status": "passed",
    }
    values.update(changes)
    return AiModelConfig(**values)


def _snapshot(entity: AiModelConfig) -> dict:
    return {
        "config_version": "quality-vlm-config-v1",
        "policy_version": "q3-semantic-shadow-v5",
        "status": "ready",
        "model": {
            "config_id": entity.id,
            "protocol": entity.protocol,
            "model": entity.model_id,
            "params": entity.parameters_json,
            "unit_price": None,
        },
        "capabilities": CAPABILITIES,
    }


def test_factory_uses_frozen_model_params_and_entity_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entity = _entity()
    monkeypatch.setattr(secret_crypto, "decrypt", lambda ciphertext: "quality-secret")
    adapter = build_quality_vlm_adapter(
        entity=entity,
        frozen_snapshot=_snapshot(entity),
        client=httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200))),
    )

    assert isinstance(adapter, OpenAICompatibleQualityVlmAdapter)
    assert adapter.api_key == "quality-secret"
    assert adapter.model == "qwen-vl-max"
    assert adapter.timeout_seconds == 42
    assert adapter.endpoint_url == f"https://quality.example/v1{QUALITY_CHAT_COMPLETIONS_PATH}"


def test_factory_rejects_model_drift_and_invalid_snapshot() -> None:
    entity = _entity()
    snapshot = _snapshot(entity)
    snapshot["model"]["model"] = "other-model"
    with pytest.raises(QualityVlmError) as captured:
        build_quality_vlm_adapter(entity=entity, frozen_snapshot=snapshot)
    assert captured.value.error_code == error_codes.QUALITY_VLM_CONFIG_DRIFT

    snapshot = _snapshot(entity)
    snapshot["model"]["config_id"] = "another-quality-model"
    with pytest.raises(QualityVlmError) as captured:
        build_quality_vlm_adapter(entity=entity, frozen_snapshot=snapshot)
    assert captured.value.error_code == error_codes.QUALITY_VLM_CONFIG_DRIFT

    with pytest.raises(QualityVlmError) as captured:
        build_quality_vlm_adapter(entity=entity, frozen_snapshot={"status": "disabled"})
    assert captured.value.error_code == error_codes.QUALITY_VLM_CONFIG_SNAPSHOT_INVALID


@pytest.mark.parametrize("protocol", ["liblib_ultra", "openai_images"])
def test_url_resolution_rejects_deleted_protocols(protocol: str) -> None:
    with pytest.raises(QualityVlmError) as captured:
        resolve_quality_vlm_url(protocol, "base_url", "https://quality.example")
    assert captured.value.error_code == error_codes.QUALITY_VLM_CONFIG_CAPABILITY
