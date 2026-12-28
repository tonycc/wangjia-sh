import base64
import json
import logging
import re
from copy import deepcopy
from typing import Any

import httpx

from app.core.outbound_url import validate_public_https_url
from app.domains.rendering.image_validation import (
    OutputImageValidationError,
    validate_output_image,
)
from app.integrations.ai_render.base import (
    AiRenderError,
    AiRenderRequest,
    AiRenderResult,
    AiRenderTransientError,
)
from app.integrations.ai_render.safe_http import (
    MAX_IMAGE_BYTES,
    MAX_PROVIDER_JSON_BYTES,
    build_safe_http_client,
    read_limited_response,
)

ROOM_LABELS = {
    "living_room": "living room",
    "master_bedroom": "master bedroom",
}

logger = logging.getLogger(__name__)
REQUEST_TRANSFORM_VERSION = "ali-multimodal-request-v1"

# 按型号登记当前单场景渲染允许的参数，不把协议相同视为参数能力相同。
# 依据阿里云万相 2.7 / 2.6 与 Qwen-Image 编辑 API；日期快照沿用对应系列。
# n、组图/混排/流式开关、bbox_list 由场景合同控制，不开放自由覆盖。
_COMMON_IMAGE_PARAMETERS = frozenset({"size", "seed", "watermark"})
_WAN27_PARAMETERS = _COMMON_IMAGE_PARAMETERS | {"color_palette", "thinking_mode"}
_NEGATIVE_PROMPT_PARAMETERS = _COMMON_IMAGE_PARAMETERS | {"negative_prompt", "prompt_extend"}
_MODEL_PARAMETERS = {
    "wan2.7-image": _WAN27_PARAMETERS,
    "wan2.7-image-pro": _WAN27_PARAMETERS,
    "wan2.6-image": _NEGATIVE_PROMPT_PARAMETERS,
    "qwen-image-2.0": _NEGATIVE_PROMPT_PARAMETERS,
    "qwen-image-2.0-pro": _NEGATIVE_PROMPT_PARAMETERS,
    "qwen-image-edit-max": _NEGATIVE_PROMPT_PARAMETERS,
    "qwen-image-edit-plus": _NEGATIVE_PROMPT_PARAMETERS,
}


def _model_parameter_names(model: str) -> frozenset[str]:
    model_family = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model)
    # 未登记型号仍可使用协议基础尺寸/单张输出，负面约束通过正文传递；
    # 其他扩展参数须先确认该型号支持，再加入白名单。
    return _MODEL_PARAMETERS.get(model_family, frozenset({"size"}))


class AliMultimodalRenderAdapter:
    def __init__(
        self,
        *,
        api_key: str,
        endpoint_url: str,
        model: str,
        size: str,
        timeout_seconds: float,
        extra_parameters: dict[str, Any] | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key.strip().strip("\"'“”‘’")
        self.endpoint_url = endpoint_url
        self.model = model
        self.size = size.replace("x", "*")
        allowed_parameters = _model_parameter_names(model)
        self._supports_negative_prompt = "negative_prompt" in allowed_parameters
        configured_parameters = extra_parameters or {}
        # 负面约束始终与场景约束合并，不能由运营扩展参数覆盖结构/机位约束。
        extra_negative_prompt = configured_parameters.get("negative_prompt")
        self._extra_negative_prompt = (
            extra_negative_prompt.strip() if isinstance(extra_negative_prompt, str) else ""
        )
        self.extra_parameters = {
            key: value for key, value in configured_parameters.items()
            if key in allowed_parameters and key != "negative_prompt"
        }
        ignored_parameters = configured_parameters.keys() - allowed_parameters - {"negative_prompt"}
        if ignored_parameters:
            # 只记录键名，不记录参数值或图片/提示词内容。
            logger.warning(
                "AI render model %s ignored unsupported or scene-controlled parameters: %s",
                model, ", ".join(sorted(ignored_parameters)),
            )
        self._owns_client = client is None
        self.client = client or build_safe_http_client(timeout_seconds=timeout_seconds)

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        endpoint_url = validate_public_https_url(self.endpoint_url)
        request_payload = self._request_payload(request)
        if request.on_provider_request_prepared is not None:
            # 图片由既有 control_maps 留痕；禁止把 Base64、签名 URL 或密钥存入调用数据。
            request.on_provider_request_prepared(deepcopy({
                "transform_version": REQUEST_TRANSFORM_VERSION,
                "model": self.model,
                "prompt": request_payload["input"]["messages"][0]["content"][-1]["text"],
                "parameters": request_payload["parameters"],
                "image_roles": [item.role for item in request.control_maps],
            }))
        try:
            with self.client.stream(
                "POST",
                endpoint_url,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=request_payload,
            ) as response:
                if not 200 <= response.status_code < 300:
                    if response.status_code == 429 or response.status_code >= 500:
                        raise AiRenderTransientError(
                            "Alibaba multimodal generation failed with transient status "
                            f"{response.status_code}"
                        )
                    raise AiRenderError(
                        "Alibaba multimodal generation failed with status "
                        f"{response.status_code}"
                    )
                response_bytes = read_limited_response(
                    response,
                    max_bytes=MAX_PROVIDER_JSON_BYTES,
                    label="Alibaba multimodal generation response",
                )
        except httpx.HTTPError:
            raise AiRenderTransientError(
                "Alibaba multimodal generation request failed"
            ) from None

        try:
            payload = json.loads(response_bytes)
        except ValueError as error:
            raise AiRenderError("Alibaba multimodal generation returned invalid JSON") from error
        if not isinstance(payload, dict):
            raise AiRenderError("Alibaba multimodal generation returned invalid JSON")

        image_url = self._extract_image_url(payload)
        if image_url is None:
            raise AiRenderError("Alibaba multimodal generation response missing image URL")

        request_id = str(payload.get("request_id") or request.scene_id)
        # 生成已完成、后续只剩下载；先持久化供应商身份，下载瞬时失败时保护层
        # 会 fail closed，而不是重新发起一次可能重复计费的生成。
        if request.on_provider_request_id is not None:
            request.on_provider_request_id(request_id)
        image_bytes, mime_type = self._download(image_url)
        if request.requested_output_size is not None:
            try:
                width, height = validate_output_image(
                    image_bytes,
                    expected_size=request.requested_output_size,
                )
            except OutputImageValidationError as error:
                raise AiRenderError(error.message) from error
        else:
            width, height = self._dimensions(
                payload,
                fallback=request.requested_output_size,
            )
        usage = payload.get("usage")
        # seed 回显(OPT1-13 遗留闭合):供应商不回显,但请求侧配置的 seed 已知,回填留痕
        requested_seed = self.extra_parameters.get("seed")
        return AiRenderResult(
            image_url=f"ali-multimodal://images/{request_id}",
            image_bytes=image_bytes,
            mime_type=mime_type,
            width=width,
            height=height,
            provider_request_id=request_id,
            usage_json=usage if isinstance(usage, dict) else None,
            seed=requested_seed if isinstance(requested_seed, int) else None,
        )

    def _request_payload(self, request: AiRenderRequest) -> dict[str, Any]:
        content: list[dict[str, str]] = []
        prompt = request.prompt or self._fallback_prompt(request)
        negative_prompt = "、".join(dict.fromkeys(
            text for text in (request.negative_prompt.strip(), self._extra_negative_prompt) if text
        ))
        # 万相 2.7 不支持独立 negative_prompt；改用同一个 text 描述禁止事项，
        # 避免供应商忽略约束。保留支持独立负面提示词的型号原生参数形式。
        if negative_prompt and not self._supports_negative_prompt:
            prompt = f"{prompt}\n禁止出现以下内容或变化：{negative_prompt}。"
        if request.control_maps:
            roles = "；".join(
                f"图{index}={self._control_map_role_label(control_map.role)}"
                for index, control_map in enumerate(request.control_maps, start=1)
            )
            prompt = f"输入图角色（按发送顺序）：{roles}。{prompt}"
        # 按供应商计数方式校验最终正文，包含角色前缀及合并后的负面约束。
        # 超限不得静默截断关键约束；在图片下载和付费 POST 之前拒绝。
        model_family = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", self.model)
        limit = {"wan2.7-image": 5000, "wan2.7-image-pro": 5000, "wan2.6-image": 2000}.get(
            model_family
        )
        if limit is not None and len(prompt) > limit:
            raise AiRenderError(
                f"模型 {self.model} 最终提示词长度 {len(prompt)} 超过 {limit} 字符，"
                "请缩短风格或光照配置后新建渲染任务"
            )
        if self._supports_negative_prompt and len(negative_prompt) > 500:
            raise AiRenderError(
                f"模型 {self.model} 合并后的负面提示词超过 500 字符，请缩短负面提示词配置"
            )
        # 多图输入：优先使用内存直传字节，避免同进程经公网 HTTPS 回读对象存储。
        for control_map in request.control_maps:
            if control_map.inline_bytes is not None:
                image_bytes = control_map.inline_bytes
                mime_type = control_map.content_type
            else:
                image_bytes, mime_type = self._download(control_map.url)
            encoded = base64.b64encode(image_bytes).decode("ascii")
            content.append({"image": f"data:{mime_type};base64,{encoded}"})
        content.append({"text": prompt})

        parameters: dict[str, Any] = {"size": self.size, "n": 1}
        if "watermark" in _model_parameter_names(self.model):
            parameters["watermark"] = False
        if negative_prompt and self._supports_negative_prompt:
            parameters["negative_prompt"] = negative_prompt
        parameters.update(self.extra_parameters)
        parameters["n"] = 1
        if request.requested_output_size is not None:
            parameters["size"] = (
                f"{request.requested_output_size[0]}"
                f"*{request.requested_output_size[1]}"
            )
        return {
            "model": self.model,
            "input": {"messages": [{"role": "user", "content": content}]},
            "parameters": parameters,
        }

    @staticmethod
    def _control_map_role_label(role: str) -> str:
        labels = {
            "base_image": "三维透视底图",
            "parent_result": "上一版待微调效果图",
            "style_ref": "风格参考图",
        }
        return labels.get(role, role)

    def _download(self, image_url: str) -> tuple[bytes, str]:
        safe_url = validate_public_https_url(image_url)
        try:
            with self.client.stream("GET", safe_url) as response:
                if not 200 <= response.status_code < 300:
                    if response.status_code == 429 or response.status_code >= 500:
                        raise AiRenderTransientError(
                            "Alibaba multimodal image download transient failure with status "
                            f"{response.status_code}"
                        )
                    raise AiRenderError(
                        "Alibaba multimodal image download failed with status "
                        f"{response.status_code}"
                    )
                mime_type = response.headers.get("content-type", "").split(";", maxsplit=1)[0]
                if not mime_type.startswith("image/"):
                    raise AiRenderError(
                        "Alibaba multimodal image download returned non-image content"
                    )
                image_bytes = read_limited_response(
                    response,
                    max_bytes=MAX_IMAGE_BYTES,
                    label="Alibaba multimodal image download",
                )
        except httpx.HTTPError:
            raise AiRenderTransientError(
                "Alibaba multimodal image download request failed"
            ) from None
        if not image_bytes:
            raise AiRenderError("Alibaba multimodal image download returned empty content")
        return image_bytes, mime_type

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def _dimensions(
        self,
        payload: dict[str, Any],
        *,
        fallback: tuple[int, int] | None = None,
    ) -> tuple[int, int]:
        usage = payload.get("usage")
        if isinstance(usage, dict):
            width = usage.get("width")
            height = usage.get("height")
            if isinstance(width, int) and isinstance(height, int):
                return width, height
            usage_size = usage.get("size")
            if isinstance(usage_size, str):
                parsed = self._parse_size(usage_size)
                if parsed is not None:
                    return parsed

        if fallback is not None:
            return fallback
        configured = self._parse_size(self.size)
        if configured is not None:
            return configured
        if self.size.upper() == "2K":
            return 2048, 2048
        return 1024, 1024

    def _parse_size(self, size: str) -> tuple[int, int] | None:
        normalized = size.replace("x", "*")
        if "*" not in normalized:
            return None
        width, height = normalized.split("*", maxsplit=1)
        try:
            return int(width), int(height)
        except ValueError:
            return None

    def _extract_image_url(self, payload: dict[str, Any]) -> str | None:
        output = payload.get("output")
        if not isinstance(output, dict):
            return None
        choices = output.get("choices")
        if not isinstance(choices, list) or not choices:
            return None
        first_choice = choices[0]
        if not isinstance(first_choice, dict):
            return None
        message = first_choice.get("message")
        if not isinstance(message, dict):
            return None
        content = message.get("content")
        if not isinstance(content, list):
            return None
        for item in content:
            if not isinstance(item, dict):
                continue
            image_url = item.get("image") or item.get("image_url")
            if isinstance(image_url, str) and image_url:
                return image_url
        return None

    def _fallback_prompt(self, request: AiRenderRequest) -> str:
        room_label = ROOM_LABELS.get(request.room_type, request.room_type.replace("_", " "))
        style_label = request.style_code.replace("_", " ")
        prompt = (
            f"Create a realistic interior design render for a {room_label}. "
            f"Design style: {style_label}. "
            "Preserve credible room geometry, wall boundaries, doors, and windows. "
            "Use natural light, coherent materials, and a polished residential look. "
            "no text, no watermark, no people."
        )
        if request.control_maps:
            map_names = ", ".join(item.name for item in request.control_maps)
            prompt = (
                f"{prompt} Use the structural control maps ({map_names}) "
                "as layout constraints."
            )
        if request.layout_constraints:
            constraints = " ".join(
                f"{index}. {constraint}"
                for index, constraint in enumerate(request.layout_constraints, start=1)
            )
            prompt = f"{prompt} Floor-plan constraints: {constraints}"
        return prompt
