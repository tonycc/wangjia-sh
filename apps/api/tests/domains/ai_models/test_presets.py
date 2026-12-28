from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.domains.ai_models.errors import (
    AiModelDefaultConflictError,
    AiModelNameConflictError,
    AiModelNotFoundError,
    AiModelNotVerifiedError,
    AiModelSecretMissingError,
)
from app.domains.ai_models.presets import get_model_presets
from app.domains.ai_models.schemas import (
    AiModelCreate,
    AiModelResponse,
    AiModelUpdate,
)


def valid_create_payload() -> dict[str, str]:
    return {
        "name": "Primary Wanxiang",
        "provider_preset": "wanxiang",
        "protocol": "ali_multimodal",
        "endpoint_mode": "base_url",
        "endpoint": "https://dashscope.aliyuncs.com",
        "model_id": "wan2.7-image-pro",
        "api_key": "secret",
    }


def valid_response_payload() -> dict[str, object]:
    return {
        "id": "model-1",
        "name": "Primary Wanxiang",
        "provider_preset": "wanxiang",
        "protocol": "ali_multimodal",
        "endpoint_mode": "base_url",
        "endpoint": "https://dashscope.aliyuncs.com",
        "model_id": "wan2.7-image-pro",
        "parameters": {},
        "api_key_configured": True,
        "api_key_masked": "****cret",
        "is_default": False,
        "verification_status": "unverified",
        "last_tested_at": datetime.now(UTC),
        "last_test_message": None,
    }


def test_presets_expose_confirmed_configuration() -> None:
    presets = {item.code: item for item in get_model_presets()}

    assert list(presets) == ["wanxiang", "bailian_token_plan", "openai", "gemini", "custom"]
    assert presets["wanxiang"].model_dump() == {
        "code": "wanxiang",
        "name": "通义万相",
        "protocol": "ali_multimodal",
        "endpoint": "https://dashscope.aliyuncs.com",
        "endpoint_mode": "base_url",
        "default_model_id": "wan2.7-image-pro",
        "parameters": {
            "image_size": "2K",
            "timeout_seconds": 300,
            "render_mode": "edit",
        },
    }
    assert presets["bailian_token_plan"].model_dump() == {
        "code": "bailian_token_plan",
        "name": "百炼 Token Plan",
        "protocol": "ali_multimodal",
        "endpoint": None,
        "endpoint_mode": "base_url",
        "default_model_id": "qwen-image-2.0-pro",
        "parameters": {
            "image_size": "1024*1024",
            "timeout_seconds": 300,
            "render_mode": "edit",
        },
    }
    assert presets["openai"].model_dump() == {
        "code": "openai",
        "name": "OpenAI Images",
        "protocol": "openai_images",
        "endpoint": "https://api.openai.com",
        "endpoint_mode": "base_url",
        "default_model_id": "gpt-image-1",
        "parameters": {
            "image_size": "1024x1024",
            "timeout_seconds": 180,
            "render_mode": "edit",
        },
    }
    assert presets["gemini"].model_dump() == {
        "code": "gemini",
        "name": "Google Gemini",
        "protocol": "gemini_image",
        "endpoint": "https://generativelanguage.googleapis.com",
        "endpoint_mode": "base_url",
        "default_model_id": "gemini-2.5-flash-image",
        "parameters": {
            "image_size": "2K",
            "timeout_seconds": 180,
            "render_mode": "edit",
        },
    }
    assert presets["custom"].model_dump() == {
        "code": "custom",
        "name": "自定义配置",
        "protocol": None,
        "endpoint": None,
        "endpoint_mode": "base_url",
        "default_model_id": None,
        "parameters": {},
    }


def test_presets_are_isolated_between_calls() -> None:
    first = get_model_presets()
    first_wanxiang = first[0]
    first_wanxiang.name = "已污染"
    first_wanxiang.parameters["nested"] = {"quality": {"value": "原始值"}}
    first_wanxiang.parameters["nested"]["quality"]["value"] = "已污染"

    second = get_model_presets()
    second_wanxiang = second[0]

    assert second_wanxiang.name == "通义万相"
    assert second_wanxiang.parameters == {
        "image_size": "2K",
        "timeout_seconds": 300,
        "render_mode": "edit",
    }
    assert first_wanxiang is not second_wanxiang
    assert first_wanxiang.parameters is not second_wanxiang.parameters


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("provider_preset", "unknown"),
        ("protocol", "unknown"),
        ("endpoint_mode", "unknown"),
    ],
)
def test_create_rejects_values_outside_literal_contracts(
    field: str, invalid_value: str
) -> None:
    payload = valid_create_payload()
    payload[field] = invalid_value

    with pytest.raises(ValidationError):
        AiModelCreate(**payload)


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("name", ""),
        ("name", "x" * 129),
        ("endpoint", ""),
        ("model_id", ""),
        ("model_id", "x" * 129),
        ("api_key", ""),
    ],
)
def test_create_enforces_required_string_lengths(field: str, invalid_value: str) -> None:
    payload = valid_create_payload()
    payload[field] = invalid_value

    with pytest.raises(ValidationError):
        AiModelCreate(**payload)


def test_create_parameters_default_factory_is_isolated() -> None:
    first = AiModelCreate(**valid_create_payload())
    second = AiModelCreate(**valid_create_payload())

    first.parameters["quality"] = "low"

    assert second.parameters == {}


def test_update_defaults_to_preserving_api_key() -> None:
    assert AiModelUpdate().clear_api_key is False


def test_response_rejects_invalid_verification_status_and_excludes_api_key() -> None:
    payload = valid_response_payload()
    payload["verification_status"] = "unknown"

    with pytest.raises(ValidationError):
        AiModelResponse(**payload)

    valid_payload = valid_response_payload()
    valid_payload["api_key"] = "plain-secret"
    response = AiModelResponse(**valid_payload)
    serialized = response.model_dump()

    assert "api_key" not in AiModelResponse.model_fields
    assert "api_key" not in serialized
    assert "plain-secret" not in response.model_dump_json()


@pytest.mark.parametrize(
    "error_type",
    [
        AiModelNotFoundError,
        AiModelNameConflictError,
        AiModelDefaultConflictError,
        AiModelNotVerifiedError,
        AiModelSecretMissingError,
    ],
)
def test_domain_errors_are_instantiable_exceptions(error_type: type[Exception]) -> None:
    error = error_type("model-1")

    assert isinstance(error, Exception)
