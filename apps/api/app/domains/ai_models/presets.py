from app.domains.ai_models.schemas import AiModelPreset

_PRESETS = (
    AiModelPreset(
        code="wanxiang",
        name="通义万相",
        protocol="ali_multimodal",
        endpoint="https://dashscope.aliyuncs.com",
        endpoint_mode="base_url",
        default_model_id="wan2.7-image-pro",
        parameters={
            "image_size": "2K",
            "timeout_seconds": 300,
            "render_mode": "edit",
        },
    ),
    AiModelPreset(
        code="bailian_token_plan",
        name="百炼 Token Plan",
        protocol="ali_multimodal",
        endpoint=None,
        endpoint_mode="base_url",
        default_model_id="qwen-image-2.0-pro",
        parameters={
            "image_size": "1024*1024",
            "timeout_seconds": 300,
            "render_mode": "edit",
        },
    ),
    AiModelPreset(
        code="openai",
        name="OpenAI Images",
        protocol="openai_images",
        endpoint="https://api.openai.com",
        endpoint_mode="base_url",
        default_model_id="gpt-image-1",
        parameters={
            "image_size": "1024x1024",
            "timeout_seconds": 180,
            "render_mode": "edit",
        },
    ),
    AiModelPreset(
        code="gemini",
        name="Google Gemini",
        protocol="gemini_image",
        endpoint="https://generativelanguage.googleapis.com",
        endpoint_mode="base_url",
        default_model_id="gemini-2.5-flash-image",
        parameters={
            "image_size": "2K",
            "timeout_seconds": 180,
            "render_mode": "edit",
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
