"""Factory for independent Q3 Quality VLM adapters (Stage B2 / Task B2.4)."""

from __future__ import annotations

from typing import Any

import httpx

from app.core import secret_crypto
from app.core.outbound_url import UnsafeOutboundUrlError, validate_public_https_url
from app.domains.ai_models.models import AiModelConfig
from app.domains.rendering import error_codes
from app.domains.rendering.config_freeze import (
    QUALITY_VLM_READY,
    QualityVlmConfigError,
    quality_vlm_capabilities_from_params,
)
from app.integrations.ai_render.safe_http import build_safe_http_client
from app.integrations.quality_vlm.base import QualityVlmError
from app.integrations.quality_vlm.openai_compatible import OpenAICompatibleQualityVlmAdapter

QUALITY_CHAT_COMPLETIONS_PATH = "/chat/completions"
QUALITY_VLM_PROTOCOLS = frozenset({"ali_multimodal", "openai_images"})


def resolve_quality_vlm_url(protocol: str, endpoint_mode: str, endpoint: str) -> str:
    """Resolve a quality endpoint without using image-generation factory semantics."""

    if protocol not in QUALITY_VLM_PROTOCOLS:
        raise QualityVlmError(
            error_codes.QUALITY_VLM_CONFIG_CAPABILITY,
            f"protocol does not support Quality VLM: {protocol}",
        )
    try:
        if endpoint_mode == "full_url":
            return validate_public_https_url(endpoint)
        if endpoint_mode != "base_url":
            raise QualityVlmError(
                error_codes.QUALITY_VLM_CONFIG_CAPABILITY,
                f"unsupported Quality VLM endpoint mode: {endpoint_mode}",
            )
        return validate_public_https_url(f"{endpoint.rstrip('/')}{QUALITY_CHAT_COMPLETIONS_PATH}")
    except UnsafeOutboundUrlError as error:
        raise QualityVlmError(
            error_codes.QUALITY_VLM_CONFIG_CAPABILITY,
            "Quality VLM endpoint URL is invalid",
        ) from error


def build_quality_vlm_adapter(
    *,
    entity: AiModelConfig,
    frozen_snapshot: object,
    client: httpx.Client | None = None,
) -> OpenAICompatibleQualityVlmAdapter:
    """Build from the frozen snapshot while reading the API key only from the entity."""

    if not isinstance(frozen_snapshot, dict) or frozen_snapshot.get("status") != QUALITY_VLM_READY:
        raise QualityVlmError(
            error_codes.QUALITY_VLM_CONFIG_SNAPSHOT_INVALID,
            "Quality VLM snapshot is not ready",
        )
    model_snapshot = frozen_snapshot.get("model")
    if not isinstance(model_snapshot, dict):
        raise QualityVlmError(
            error_codes.QUALITY_VLM_CONFIG_SNAPSHOT_INVALID,
            "Quality VLM snapshot has no model",
        )
    protocol = model_snapshot.get("protocol")
    model = model_snapshot.get("model")
    params = model_snapshot.get("params")
    config_id = model_snapshot.get("config_id")
    if (
        not isinstance(protocol, str)
        or not isinstance(model, str)
        or not isinstance(params, dict)
        or not isinstance(config_id, str)
        or config_id != entity.id
        or entity.protocol != protocol
        or entity.model_id != model
    ):
        raise QualityVlmError(
            error_codes.QUALITY_VLM_CONFIG_DRIFT,
            "Quality VLM entity differs from its frozen model snapshot",
        )
    try:
        capabilities = quality_vlm_capabilities_from_params(
            {"quality_vlm": frozen_snapshot.get("capabilities")}
        )
    except QualityVlmConfigError as error:
        raise QualityVlmError(
            error_codes.QUALITY_VLM_CONFIG_SNAPSHOT_INVALID,
            "Quality VLM capability snapshot is invalid",
        ) from error
    api_key = _decrypt_required_api_key(entity)
    timeout_seconds = _positive_timeout(params.get("timeout_seconds", 60))
    endpoint_url = resolve_quality_vlm_url(entity.protocol, entity.endpoint_mode, entity.endpoint)
    return OpenAICompatibleQualityVlmAdapter(
        api_key=api_key,
        endpoint_url=endpoint_url,
        model=model,
        max_images=capabilities.max_images,
        max_pixels_per_image=capabilities.max_pixels_per_image,
        timeout_seconds=timeout_seconds,
        client=client or build_safe_http_client(timeout_seconds=timeout_seconds),
    )


def _decrypt_required_api_key(entity: AiModelConfig) -> str:
    if not entity.api_key_ciphertext.strip():
        raise QualityVlmError(
            error_codes.QUALITY_VLM_CONFIG_MISSING, "Quality VLM API key is missing"
        )
    try:
        api_key = secret_crypto.decrypt(entity.api_key_ciphertext)
    except Exception as error:
        raise QualityVlmError(
            error_codes.QUALITY_VLM_CONFIG_MISSING, "Quality VLM API key cannot be decrypted"
        ) from error
    if not api_key.strip():
        raise QualityVlmError(
            error_codes.QUALITY_VLM_CONFIG_MISSING, "Quality VLM API key is empty"
        )
    return api_key


def _positive_timeout(value: Any) -> float:
    if isinstance(value, bool):
        raise QualityVlmError(
            error_codes.QUALITY_VLM_CONFIG_CAPABILITY, "Quality VLM timeout is invalid"
        )
    try:
        timeout = float(value)
    except (TypeError, ValueError) as error:
        raise QualityVlmError(
            error_codes.QUALITY_VLM_CONFIG_CAPABILITY, "Quality VLM timeout is invalid"
        ) from error
    if timeout <= 0:
        raise QualityVlmError(
            error_codes.QUALITY_VLM_CONFIG_CAPABILITY, "Quality VLM timeout must be positive"
        )
    return timeout
