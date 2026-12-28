from app.core import secret_crypto
from app.core.config import get_settings
from app.core.outbound_url import UnsafeOutboundUrlError, validate_public_https_url
from app.domains.ai_models.models import AiModelConfig
from app.integrations.ai_render.ali_multimodal import AliMultimodalRenderAdapter
from app.integrations.ai_render.base import AiRenderAdapter
from app.integrations.ai_render.gemini_image import GeminiImageRenderAdapter
from app.integrations.ai_render.openai_images import OpenAiImagesRenderAdapter

ALI_GENERATION_PATH = "/api/v1/services/aigc/multimodal-generation/generation"
OPENAI_GENERATIONS_PATH = "/v1/images/generations"
OPENAI_EDITS_PATH = "/v1/images/edits"
GEMINI_API_PREFIX = "/v1beta"

SUPPORTED_PROTOCOLS = {"ali_multimodal", "openai_images", "gemini_image"}
SUPPORTED_ENDPOINT_MODES = {"base_url", "full_url"}


class RendererConfigError(Exception):
    """渲染器确定性配置错误(模型/密钥/协议/端点/URL/参数):worker 据此收敛任务为终态,
    区别于基础设施异常(DB/存储/意外 bug)——后者保留重抛,不收敛。

    由工厂显式包装,而不是让调用方捕获内置 RuntimeError/ValueError 大类:
    内置大类会误伤系统配置错误(如 secret_crypto 缺 AI_INTERIOR_CONFIG_ENCRYPTION_KEY
    的 RuntimeError),把它当成"输入配置错误"收敛,与"基础设施异常保留重抛"矛盾。
    """


def _float_param(parameters: dict, key: str, default: float, model_id: str) -> float:
    """把自由字典里的数字参数转成 float;非法值(如 "invalid")包装为 RendererConfigError,
    不让裸 ValueError 穿透装配层导致 worker/job 悬挂非终态。"""
    raw = parameters.get(key, default)
    try:
        return float(raw)
    except (TypeError, ValueError) as error:
        raise RendererConfigError(
            f"AI 模型参数 {key} 非法: {raw!r} (model={model_id})"
        ) from error


def resolve_generation_url(
    protocol: str,
    endpoint_mode: str,
    endpoint: str,
    *,
    model_id: str | None = None,
) -> str:
    if protocol not in SUPPORTED_PROTOCOLS:
        raise RendererConfigError(f"Unsupported AI render protocol: {protocol}")
    if endpoint_mode not in SUPPORTED_ENDPOINT_MODES:
        raise RendererConfigError(f"Unsupported AI render endpoint mode: {endpoint_mode}")
    allow_private = get_settings().ai_model_allow_private_ips
    try:
        if endpoint_mode == "full_url":
            return validate_public_https_url(endpoint, allow_private_ips=allow_private)
        base = endpoint.rstrip("/")
        if protocol == "ali_multimodal":
            return validate_public_https_url(
                f"{base}{ALI_GENERATION_PATH}",
                allow_private_ips=allow_private,
            )
        if protocol == "openai_images":
            suffix = "/images/generations" if base.endswith("/v1") else OPENAI_GENERATIONS_PATH
            return validate_public_https_url(
                f"{base}{suffix}",
                allow_private_ips=allow_private,
            )
        clean_model = (model_id or "").strip().removeprefix("models/")
        if not clean_model:
            raise RendererConfigError("Gemini 协议在 base_url 模式下必须提供有效的 model_id")
        prefix = "" if base.endswith(GEMINI_API_PREFIX) else GEMINI_API_PREFIX
        return validate_public_https_url(
            f"{base}{prefix}/models/{clean_model}:generateContent",
            allow_private_ips=allow_private,
        )
    except UnsafeOutboundUrlError as error:
        raise RendererConfigError(f"AI 渲染端点 URL 非法: {error}") from error


def resolve_openai_edits_url(endpoint_mode: str, endpoint: str) -> str:
    if endpoint_mode not in SUPPORTED_ENDPOINT_MODES:
        raise RendererConfigError(f"Unsupported AI render endpoint mode: {endpoint_mode}")
    allow_private = get_settings().ai_model_allow_private_ips
    try:
        if endpoint_mode == "full_url":
            return validate_public_https_url(endpoint, allow_private_ips=allow_private)
        base = endpoint.rstrip("/")
        suffix = "/images/edits" if base.endswith("/v1") else OPENAI_EDITS_PATH
        return validate_public_https_url(
            f"{base}{suffix}",
            allow_private_ips=allow_private,
        )
    except UnsafeOutboundUrlError as error:
        raise RendererConfigError(f"AI 渲染端点 URL 非法: {error}") from error


def build_ai_renderer_from_model(entity: AiModelConfig) -> AiRenderAdapter:
    ciphertext = entity.api_key_ciphertext
    if not ciphertext or not ciphertext.strip():
        raise RendererConfigError(f"AI 模型密钥缺失: {entity.id}")
    try:
        api_key = secret_crypto.decrypt(ciphertext)
    except Exception as error:  # 缺 Fernet 主密钥/密文损坏 → 密钥不可用(确定性配置错误)
        raise RendererConfigError(f"AI 模型密钥无法解密: {entity.id}") from error
    if not api_key or not api_key.strip():
        raise RendererConfigError(f"AI 模型密钥为空: {entity.id}")

    endpoint_url = resolve_generation_url(
        entity.protocol,
        entity.endpoint_mode,
        entity.endpoint,
        model_id=entity.model_id,
    )
    parameters = entity.parameters_json or {}
    extra = parameters.get("extra_parameters")
    extra_dict = extra if isinstance(extra, dict) else None

    if entity.protocol == "ali_multimodal":
        # 编辑扩展参数由适配器按型号白名单筛选，不能覆盖场景输出合同。
        return AliMultimodalRenderAdapter(
            api_key=api_key,
            endpoint_url=endpoint_url,
            model=entity.model_id,
            size=str(parameters.get("image_size", "2K")),
            timeout_seconds=_float_param(parameters, "timeout_seconds", 300, entity.model_id),
            extra_parameters=extra_dict,
        )
    if entity.protocol == "openai_images":
        edits_url = resolve_openai_edits_url(entity.endpoint_mode, entity.endpoint)
        return OpenAiImagesRenderAdapter(
            api_key=api_key,
            endpoint_url=endpoint_url,
            edits_url=edits_url,
            model=entity.model_id,
            size=str(parameters.get("image_size", "1024x1024")),
            quality=(
                str(parameters["quality"]) if parameters.get("quality") is not None else None
            ),
            output_format=(
                str(parameters["output_format"])
                if parameters.get("output_format") is not None
                else None
            ),
            timeout_seconds=_float_param(parameters, "timeout_seconds", 180, entity.model_id),
            extra_parameters=extra_dict,
        )
    if entity.protocol == "gemini_image":
        return GeminiImageRenderAdapter(
            api_key=api_key,
            endpoint_url=endpoint_url,
            model=entity.model_id,
            size=str(parameters.get("image_size", "2K")),
            timeout_seconds=_float_param(parameters, "timeout_seconds", 180, entity.model_id),
            extra_parameters=extra_dict,
        )
    raise RendererConfigError(f"Unsupported AI render protocol: {entity.protocol}")
