import base64
import binascii
import json
import logging
from copy import deepcopy
from io import BytesIO
from typing import Any

import httpx
from PIL import Image, UnidentifiedImageError

from app.core.config import get_settings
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
    parse_image_size,
)
from app.integrations.ai_render.safe_http import (
    MAX_IMAGE_BYTES,
    build_safe_http_client,
    read_limited_response,
)

ROOM_LABELS = {
    "living_room": "living room",
    "master_bedroom": "master bedroom",
}

logger = logging.getLogger(__name__)
REQUEST_TRANSFORM_VERSION = "gemini-image-request-v1"
MAX_INLINE_IMAGE_JSON_BYTES = 40 * 1024 * 1024

_ALLOWED_EXTRA_PARAMETERS = frozenset({"seed", "temperature", "aspect_ratio", "image_size"})
_SUPPORTED_ASPECT_RATIOS: tuple[tuple[str, float], ...] = (
    ("1:1", 1.0),
    ("4:3", 4 / 3),
    ("3:4", 3 / 4),
    ("16:9", 16 / 9),
    ("9:16", 9 / 16),
    ("3:2", 3 / 2),
    ("2:3", 2 / 3),
)
_SUPPORTED_IMAGE_TIERS = frozenset({"1K", "2K", "4K"})


def _closest_aspect_ratio(width: int, height: int) -> str:
    ratio = width / height
    return min(_SUPPORTED_ASPECT_RATIOS, key=lambda item: abs(item[1] - ratio))[0]


def _infer_image_tier(size: str, requested_size: tuple[int, int] | None) -> str | None:
    if requested_size is not None:
        long_edge = max(requested_size)
        if long_edge >= 3072:
            return "4K"
        if long_edge >= 1400:
            return "2K"
        return "1K"
    normalized = size.strip().upper()
    if normalized in _SUPPORTED_IMAGE_TIERS:
        return normalized
    parsed = parse_image_size(size)
    if parsed is None:
        return None
    long_edge = max(parsed)
    if long_edge >= 3072:
        return "4K"
    if long_edge >= 1400:
        return "2K"
    return "1K"


class GeminiImageRenderAdapter:
    def __init__(
        self,
        *,
        api_key: str,
        endpoint_url: str,
        model: str,
        size: str = "2K",
        timeout_seconds: float = 180.0,
        extra_parameters: dict[str, Any] | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key.strip().strip("\"'“”‘’")
        self.endpoint_url = endpoint_url
        self.model = model
        self.size = size.strip()
        configured = extra_parameters or {}
        self.extra_parameters = {
            key: value
            for key, value in configured.items()
            if key in _ALLOWED_EXTRA_PARAMETERS and value is not None
        }
        ignored = configured.keys() - _ALLOWED_EXTRA_PARAMETERS
        if ignored:
            logger.warning(
                "Gemini image model %s ignored unsupported parameters: %s",
                model,
                ", ".join(sorted(ignored)),
            )
        self._owns_client = client is None
        self.client = client or build_safe_http_client(timeout_seconds=timeout_seconds)

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        endpoint_url = validate_public_https_url(
            self.endpoint_url,
            allow_private_ips=get_settings().ai_model_allow_private_ips,
        )
        prompt = self._build_prompt(request)
        generation_config = self._build_generation_config(request)

        if request.on_provider_request_prepared is not None:
            request.on_provider_request_prepared(
                deepcopy(
                    {
                        "transform_version": REQUEST_TRANSFORM_VERSION,
                        "model": self.model,
                        "prompt": prompt,
                        "parameters": generation_config,
                        "image_roles": [item.role for item in request.control_maps],
                    }
                )
            )

        parts = self._build_parts(request, prompt)
        request_payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": generation_config,
        }

        try:
            with self.client.stream(
                "POST",
                endpoint_url,
                headers={
                    "x-goog-api-key": self.api_key,
                    "Content-Type": "application/json",
                },
                json=request_payload,
            ) as response:
                if not 200 <= response.status_code < 300:
                    if response.status_code == 429 or response.status_code >= 500:
                        raise AiRenderTransientError(
                            "Gemini image generation failed with transient status "
                            f"{response.status_code}"
                        )
                    raise AiRenderError(
                        "Gemini image generation failed with status "
                        f"{response.status_code}"
                    )
                response_bytes = read_limited_response(
                    response,
                    max_bytes=MAX_INLINE_IMAGE_JSON_BYTES,
                    label="Gemini image generation response",
                )
                header_request_id = response.headers.get("x-request-id")
        except httpx.HTTPError:
            raise AiRenderTransientError("Gemini image generation request failed") from None

        try:
            payload = json.loads(response_bytes)
        except ValueError as error:
            raise AiRenderError("Gemini image generation returned invalid JSON") from error
        if not isinstance(payload, dict):
            raise AiRenderError("Gemini image generation returned invalid JSON")

        request_id = str(payload.get("responseId") or header_request_id or request.scene_id)
        if request.on_provider_request_id is not None:
            request.on_provider_request_id(request_id)

        image_bytes, mime_type = self._extract_inline_image(payload)

        if request.requested_output_size is not None:
            try:
                width, height = validate_output_image(
                    image_bytes,
                    expected_size=request.requested_output_size,
                )
            except OutputImageValidationError as error:
                raise AiRenderError(error.message) from error
        else:
            width, height = self._read_dimensions(
                image_bytes,
                fallback=parse_image_size(self.size),
            )

        usage = payload.get("usageMetadata")
        requested_seed = generation_config.get("seed")
        return AiRenderResult(
            image_url=f"gemini-image://images/{request_id}",
            image_bytes=image_bytes,
            mime_type=mime_type,
            width=width,
            height=height,
            provider_request_id=request_id,
            usage_json=usage if isinstance(usage, dict) else None,
            seed=requested_seed if isinstance(requested_seed, int) else None,
        )

    def _build_generation_config(self, request: AiRenderRequest) -> dict[str, Any]:
        config: dict[str, Any] = {
            "responseModalities": ["TEXT", "IMAGE"],
        }
        image_config: dict[str, Any] = {}
        aspect_ratio = self.extra_parameters.get("aspect_ratio")
        if isinstance(aspect_ratio, str) and aspect_ratio.strip():
            image_config["aspectRatio"] = aspect_ratio.strip()
        elif request.requested_output_size is not None:
            image_config["aspectRatio"] = _closest_aspect_ratio(
                request.requested_output_size[0],
                request.requested_output_size[1],
            )
        else:
            parsed = parse_image_size(self.size)
            if parsed is not None:
                image_config["aspectRatio"] = _closest_aspect_ratio(parsed[0], parsed[1])

        tier = _infer_image_tier(self.size, request.requested_output_size)
        if tier is not None:
            image_config["imageSize"] = tier

        if image_config:
            config["imageConfig"] = image_config

        seed = self.extra_parameters.get("seed")
        if isinstance(seed, int):
            config["seed"] = seed
        temperature = self.extra_parameters.get("temperature")
        if isinstance(temperature, (int, float)):
            config["temperature"] = float(temperature)
        return config

    def _build_parts(
        self,
        request: AiRenderRequest,
        prompt: str,
    ) -> list[dict[str, Any]]:
        parts: list[dict[str, Any]] = []
        for control_map in request.control_maps:
            if control_map.inline_bytes is not None:
                image_bytes = control_map.inline_bytes
                mime_type = control_map.content_type
            else:
                image_bytes, mime_type = self._download(control_map.url)
            encoded = base64.b64encode(image_bytes).decode("ascii")
            parts.append(
                {
                    "inlineData": {
                        "mimeType": mime_type,
                        "data": encoded,
                    }
                }
            )
        parts.append({"text": prompt})
        return parts

    def _build_prompt(self, request: AiRenderRequest) -> str:
        prompt = request.prompt or self._fallback_prompt(request)
        negative_prompt = request.negative_prompt.strip()
        if negative_prompt:
            prompt = f"{prompt}\n禁止出现以下内容或变化：{negative_prompt}。"
        if request.control_maps:
            roles = "；".join(
                f"图{index}={self._control_map_role_label(control_map.role)}"
                for index, control_map in enumerate(request.control_maps, start=1)
            )
            prompt = f"输入图角色（按发送顺序）：{roles}。{prompt}"
        return prompt

    @staticmethod
    def _control_map_role_label(role: str) -> str:
        labels = {
            "base_image": "三维透视底图",
            "parent_result": "上一版待微调效果图",
            "style_ref": "风格参考图",
        }
        return labels.get(role, role)

    def _extract_inline_image(self, payload: dict[str, Any]) -> tuple[bytes, str]:
        candidates = payload.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise AiRenderError("Gemini image generation response missing candidates")
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            content = candidate.get("content")
            if not isinstance(content, dict):
                continue
            parts = content.get("parts")
            if not isinstance(parts, list):
                continue
            for part in parts:
                if not isinstance(part, dict):
                    continue
                inline = part.get("inlineData") or part.get("inline_data")
                if not isinstance(inline, dict):
                    continue
                mime_type = inline.get("mimeType") or inline.get("mime_type") or ""
                data = inline.get("data")
                if (
                    isinstance(mime_type, str)
                    and mime_type.startswith("image/")
                    and isinstance(data, str)
                    and data
                ):
                    try:
                        image_bytes = base64.b64decode(data, validate=True)
                    except (binascii.Error, ValueError) as error:
                        raise AiRenderError(
                            "Gemini image generation returned invalid base64 image"
                        ) from error
                    if not image_bytes:
                        raise AiRenderError("Gemini image generation returned empty image content")
                    return image_bytes, mime_type
        raise AiRenderError("Gemini image generation response missing image data")

    def _download(self, image_url: str) -> tuple[bytes, str]:
        safe_url = validate_public_https_url(
            image_url,
            allow_private_ips=get_settings().ai_model_allow_private_ips,
        )
        try:
            with self.client.stream("GET", safe_url) as response:
                if not 200 <= response.status_code < 300:
                    if response.status_code == 429 or response.status_code >= 500:
                        raise AiRenderTransientError(
                            "Gemini control image download transient failure with status "
                            f"{response.status_code}"
                        )
                    raise AiRenderError(
                        "Gemini control image download failed with status "
                        f"{response.status_code}"
                    )
                mime_type = response.headers.get("content-type", "").split(";", maxsplit=1)[0]
                if not mime_type.startswith("image/"):
                    raise AiRenderError("Gemini control image download returned non-image content")
                image_bytes = read_limited_response(
                    response,
                    max_bytes=MAX_IMAGE_BYTES,
                    label="Gemini control image download",
                )
        except httpx.HTTPError:
            raise AiRenderTransientError("Gemini control image download request failed") from None
        if not image_bytes:
            raise AiRenderError("Gemini control image download returned empty content")
        return image_bytes, mime_type

    @staticmethod
    def _read_dimensions(
        image_bytes: bytes,
        *,
        fallback: tuple[int, int] | None,
    ) -> tuple[int, int]:
        try:
            with Image.open(BytesIO(image_bytes)) as img:
                return img.size
        except (UnidentifiedImageError, OSError, ValueError):
            return fallback or (1024, 1024)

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
        if request.layout_constraints:
            constraints = " ".join(
                f"{index}. {constraint}"
                for index, constraint in enumerate(request.layout_constraints, start=1)
            )
            prompt = f"{prompt} Floor-plan constraints: {constraints}"
        return prompt

    def close(self) -> None:
        if self._owns_client:
            self.client.close()
