from app.core import secret_crypto
from app.core.outbound_url import validate_public_https_url
from app.domains.ai_models.errors import AiModelSecretMissingError
from app.domains.ai_models.models import AiModelConfig
from app.integrations.ai_render.ali_multimodal import AliMultimodalRenderAdapter
from app.integrations.ai_render.base import AiRenderAdapter
from app.integrations.ai_render.openai_images import OpenAIImagesRenderAdapter

ALI_GENERATION_PATH = "/api/v1/services/aigc/multimodal-generation/generation"
OPENAI_GENERATION_PATH = "/images/generations"

SUPPORTED_PROTOCOLS = {"ali_multimodal", "openai_images"}
SUPPORTED_ENDPOINT_MODES = {"base_url", "full_url"}


def resolve_generation_url(protocol: str, endpoint_mode: str, endpoint: str) -> str:
    if protocol not in SUPPORTED_PROTOCOLS:
        raise ValueError(f"Unsupported AI render protocol: {protocol}")
    if endpoint_mode not in SUPPORTED_ENDPOINT_MODES:
        raise ValueError(f"Unsupported AI render endpoint mode: {endpoint_mode}")
    if endpoint_mode == "full_url":
        return validate_public_https_url(endpoint)

    path = ALI_GENERATION_PATH if protocol == "ali_multimodal" else OPENAI_GENERATION_PATH
    return validate_public_https_url(f"{endpoint.rstrip('/')}{path}")


def build_ai_renderer_from_model(entity: AiModelConfig) -> AiRenderAdapter:
    ciphertext = entity.api_key_ciphertext
    if not ciphertext or not ciphertext.strip():
        raise AiModelSecretMissingError(entity.id)
    api_key = secret_crypto.decrypt(ciphertext)
    if not api_key or not api_key.strip():
        raise AiModelSecretMissingError(entity.id)

    endpoint_url = resolve_generation_url(
        entity.protocol,
        entity.endpoint_mode,
        entity.endpoint,
    )
    parameters = entity.parameters_json or {}
    if entity.protocol == "ali_multimodal":
        # extra_parameters:编辑参数自由通道(OPT1-11);非密钥,结构上不含 api_key
        extra = parameters.get("extra_parameters")
        return AliMultimodalRenderAdapter(
            api_key=api_key,
            endpoint_url=endpoint_url,
            model=entity.model_id,
            size=str(parameters.get("image_size", "2K")),
            timeout_seconds=float(parameters.get("timeout_seconds", 300)),
            extra_parameters=extra if isinstance(extra, dict) else None,
        )

    common = {
        "api_key": api_key,
        "model": entity.model_id,
        "size": str(parameters.get("image_size", "1024x1024")),
        "quality": str(parameters.get("quality", "low")),
        "output_format": str(parameters.get("output_format", "jpeg")),
        "timeout_seconds": float(parameters.get("timeout_seconds", 120)),
    }
    if entity.endpoint_mode == "full_url":
        return OpenAIImagesRenderAdapter(generation_url=endpoint_url, **common)
    return OpenAIImagesRenderAdapter(base_url=entity.endpoint, **common)
