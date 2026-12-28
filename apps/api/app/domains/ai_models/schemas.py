from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

AiProtocol = Literal["ali_multimodal", "openai_images", "gemini_image"]
EndpointMode = Literal["base_url", "full_url"]
VerificationStatus = Literal["unverified", "passed", "failed"]


class AiModelPreset(BaseModel):
    code: str
    name: str
    protocol: AiProtocol | None
    endpoint: str | None
    endpoint_mode: EndpointMode
    default_model_id: str | None
    parameters: dict[str, Any]


class AiModelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    provider_preset: Literal["wanxiang", "bailian_token_plan", "openai", "gemini", "custom"]
    protocol: AiProtocol
    endpoint_mode: EndpointMode
    endpoint: str = Field(min_length=1)
    model_id: str = Field(min_length=1, max_length=128)
    api_key: str = Field(min_length=1)
    parameters: dict[str, Any] = Field(default_factory=dict)


class AiModelUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    provider_preset: str | None = None
    protocol: AiProtocol | None = None
    endpoint_mode: EndpointMode | None = None
    endpoint: str | None = None
    model_id: str | None = None
    api_key: str | None = None
    clear_api_key: bool = False
    parameters: dict[str, Any] | None = None


class AiModelResponse(BaseModel):
    id: str
    name: str
    provider_preset: str
    protocol: AiProtocol
    endpoint_mode: EndpointMode
    endpoint: str
    model_id: str
    parameters: dict[str, Any]
    api_key_configured: bool
    api_key_masked: str
    is_default: bool
    verification_status: VerificationStatus
    last_tested_at: datetime | None
    last_test_message: str | None


class AiModelTestResult(BaseModel):
    success: bool
    message: str
    tested_at: datetime


class AiModelDiscoverRequest(BaseModel):
    protocol: AiProtocol
    endpoint_mode: EndpointMode
    endpoint: str = Field(min_length=1)
    api_key: str | None = None
    saved_model_id: str | None = None


class AiModelDiscoverResponse(BaseModel):
    models: list[str]
