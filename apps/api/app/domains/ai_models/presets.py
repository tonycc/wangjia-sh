from app.domains.ai_models.schemas import AiModelPreset

_PRESETS = (
    AiModelPreset(
        code="wanxiang",
        name="通义万相",
        protocol="ali_multimodal",
        endpoint="https://dashscope.aliyuncs.com",
        endpoint_mode="base_url",
        default_model_id="wan2.7-image-pro",
        parameters={"image_size": "2K", "timeout_seconds": 300},
    ),
    AiModelPreset(
        code="bailian_token_plan",
        name="百炼 Token Plan",
        protocol="ali_multimodal",
        endpoint=None,
        endpoint_mode="base_url",
        default_model_id="qwen-image-2.0-pro",
        parameters={"image_size": "1024*1024", "timeout_seconds": 300},
    ),
    AiModelPreset(
        code="openai",
        name="OpenAI",
        protocol="openai_images",
        endpoint="https://api.openai.com/v1",
        endpoint_mode="base_url",
        default_model_id="gpt-image-2",
        parameters={
            "image_size": "1024x1024",
            "quality": "low",
            "output_format": "jpeg",
            "timeout_seconds": 120,
        },
    ),
    AiModelPreset(
        code="liblib",
        name="LiblibAI 星流(L4 硬约束)",
        protocol="liblib_ultra",
        endpoint="https://openapi.liblibai.cloud",
        endpoint_mode="base_url",
        default_model_id="star-3-ultra",
        parameters={
            "image_size": "1280x1280",
            "control_type": "line",
            "timeout_seconds": 300,
        },
    ),
    AiModelPreset(
        code="custom",
        name="自定义配置",
        protocol=None,
        endpoint=None,
        endpoint_mode="base_url",
        default_model_id=None,
        parameters={},
    ),
)


def get_model_presets() -> tuple[AiModelPreset, ...]:
    return tuple(item.model_copy(deep=True) for item in _PRESETS)
