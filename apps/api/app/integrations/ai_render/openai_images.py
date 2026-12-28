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
from app.domains.rendering.image_validation import validate_output_image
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
REQUEST_TRANSFORM_VERSION = "openai-images-request-v1"
MAX_INLINE_IMAGE_JSON_BYTES = 40 * 1024 * 1024

_ALLOWED_EXTRA_PARAMETERS = frozenset(
    {"quality", "output_format", "background", "input_fidelity", "moderation"}
)
_MIME_BY_FORMAT = {
    "png": "image/png",
    "jpeg": "image/jpeg",
    "jpg": "image/jpeg",
    "webp": "image/webp",
}
_EXT_BY_MIME = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
}


class OpenAiImagesRenderAdapter:
    def __init__(
        self,
        *,
        api_key: str,
        endpoint_url: str,
        edits_url: str | None = None,
        model: str,
        size: str = "1024x1024",
        quality: str | None = None,
        output_format: str | None = None,
        timeout_seconds: float = 180.0,
        extra_parameters: dict[str, Any] | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key.strip().strip("\"'“”‘’")
        self.endpoint_url = endpoint_url
        self.edits_url = edits_url or endpoint_url
        self.model = model
        self.size = size.replace("*", "x").strip()
        self.quality = quality.strip() if isinstance(quality, str) and quality.strip() else None
        self.output_format = (
            output_format.strip().lower()
            if isinstance(output_format, str) and output_format.strip()
            else None
        )
        configured = extra_parameters or {}
        self.extra_parameters = {
            key: value
            for key, value in configured.items()
            if key in _ALLOWED_EXTRA_PARAMETERS and value is not None
        }
        ignored = configured.keys() - _ALLOWED_EXTRA_PARAMETERS
        if ignored:
            logger.warning(
                "OpenAI Images model %s ignored unsupported parameters: %s",
                model,
                ", ".join(sorted(ignored)),
            )
        self._owns_client = client is None
        self.client = client or build_safe_http_client(timeout_seconds=timeout_seconds)

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        allow_private = get_settings().ai_model_allow_private_ips
        is_edit = bool(request.control_maps)
        target_url = validate_public_https_url(
            self.edits_url if is_edit else self.endpoint_url,
            allow_private_ips=allow_private,
        )
        prompt = self._build_prompt(request)
        params = self._build_parameters(request)

        if request.on_provider_request_prepared is not None:
            request.on_provider_request_prepared(
                deepcopy(
                    {
                        "transform_version": REQUEST_TRANSFORM_VERSION,
                        "model": self.model,
                        "mode": "edits" if is_edit else "generations",
                        "prompt": prompt,
                        "parameters": params,
                        "image_roles": [item.role for item in request.control_maps],
                    }
                )
            )

        headers = {"Authorization": f"Bearer {self.api_key}"}
        if is_edit:
            files = self._build_multipart_images(request)
            form_data = {
                "model": self.model,
                "prompt": prompt,
                "n": "1",
                **{key: str(value) for key, value in params.items()},
            }
            response_bytes, header_request_id = self._send_request(
                target_url,
                headers=headers,
                data=form_data,
                files=files,
            )
        else:
            json_payload: dict[str, Any] = {
                "model": self.model,
                "prompt": prompt,
                "n": 1,
                **params,
            }
            response_bytes, header_request_id = self._send_request(
                target_url,
                headers={**headers, "Content-Type": "application/json"},
                json_payload=json_payload,
            )

        try:
            payload = json.loads(response_bytes)
        except ValueError as error:
            raise AiRenderError("OpenAI Images returned invalid JSON") from error
        if not isinstance(payload, dict):
            raise AiRenderError("OpenAI Images returned invalid JSON")

        data = payload.get("data")
        if not isinstance(data, list) or not data or not isinstance(data[0], dict):
            raise AiRenderError("OpenAI Images response missing image data")
        first = data[0]

        request_id = str(
            header_request_id
            or payload.get("id")
            or payload.get("created")
            or request.scene_id
        )
        if request.on_provider_request_id is not None:
            request.on_provider_request_id(request_id)

        b64_json = first.get("b64_json")
        image_url = first.get("url")
        if isinstance(b64_json, str) and b64_json:
            cleaned_b64 = b64_json.strip()
            if cleaned_b64.startswith("data:") and "," in cleaned_b64:
                cleaned_b64 = cleaned_b64.split(",", maxsplit=1)[1]
            try:
                image_bytes = base64.b64decode(cleaned_b64, validate=False)
            except (binascii.Error, ValueError) as error:
                raise AiRenderError("OpenAI Images returned invalid base64 image") from error
            if not image_bytes:
                raise AiRenderError("OpenAI Images returned empty image content")
            mime_type = self._detect_mime_type(image_bytes)
        elif isinstance(image_url, str) and image_url:
            image_bytes, mime_type = self._download(image_url)
        else:
            raise AiRenderError("OpenAI Images response missing b64_json and url")

        if request.requested_output_size is not None:
            # OpenAI Images 只支持固定档位（如 1536x1024 / 1024x1024），不强卡 1536x1152 像素容差，
            # 仅校验成品图非损坏、非空白，并透传 OutputImageValidationError 保留真实错误码。
            width, height = validate_output_image(
                image_bytes,
                expected_size=None,
            )
        else:
            width, height = self._read_dimensions(
                image_bytes,
                fallback=parse_image_size(params.get("size")),
            )

        usage = payload.get("usage")
        return AiRenderResult(
            image_url=f"openai-images://images/{request_id}",
            image_bytes=image_bytes,
            mime_type=mime_type,
            width=width,
            height=height,
            provider_request_id=request_id,
            usage_json=usage if isinstance(usage, dict) else None,
            seed=None,
        )

    def _send_request(
        self,
        url: str,
        *,
        headers: dict[str, str],
        json_payload: dict[str, Any] | None = None,
        data: dict[str, str] | None = None,
        files: list[tuple[str, tuple[str, bytes, str]]] | None = None,
    ) -> tuple[bytes, str | None]:
        try:
            with self.client.stream(
                "POST",
                url,
                headers=headers,
                json=json_payload,
                data=data,
                files=files,
            ) as response:
                if not 200 <= response.status_code < 300:
                    if response.status_code == 429 or response.status_code >= 500:
                        raise AiRenderTransientError(
                            "OpenAI Images generation failed with transient status "
                            f"{response.status_code}"
                        )
                    raise AiRenderError(
                        "OpenAI Images generation failed with status "
                        f"{response.status_code}"
                    )
                response_bytes = read_limited_response(
                    response,
                    max_bytes=MAX_INLINE_IMAGE_JSON_BYTES,
                    label="OpenAI Images response",
                )
                return response_bytes, response.headers.get("x-request-id")
        except httpx.HTTPError:
            raise AiRenderTransientError("OpenAI Images request failed") from None

    def _build_parameters(self, request: AiRenderRequest) -> dict[str, Any]:
        params: dict[str, Any] = dict(self.extra_parameters)
        if request.requested_output_size is not None:
            req_w, req_h = request.requested_output_size
            # OpenAI Images 原生仅支持 1536x1024 / 1024x1536 / 1024x1024 / auto，
            # 按横竖构图映射到最接近的合法尺寸，避免传 1536x1152 被上游拒绝或退回方图。
            if req_w > req_h:
                params["size"] = "1536x1024"
            elif req_h > req_w:
                params["size"] = "1024x1536"
            else:
                params["size"] = "1024x1024"
        elif self.size:
            params["size"] = self.size
        if self.quality and "quality" not in params:
            params["quality"] = self.quality
        if self.output_format and "output_format" not in params:
            params["output_format"] = self.output_format
        return params

    def _build_multipart_images(
        self,
        request: AiRenderRequest,
    ) -> list[tuple[str, tuple[str, bytes, str]]]:
        field_name = "image[]" if len(request.control_maps) > 1 else "image"
        files: list[tuple[str, tuple[str, bytes, str]]] = []
        for index, control_map in enumerate(request.control_maps, start=1):
            if control_map.inline_bytes is not None:
                image_bytes = control_map.inline_bytes
                mime_type = control_map.content_type
            else:
                image_bytes, mime_type = self._download(control_map.url)
            ext = _EXT_BY_MIME.get(mime_type, "png")
            filename = control_map.name or f"control_{index}.{ext}"
            if "." not in filename:
                filename = f"{filename}.{ext}"
            files.append((field_name, (filename, image_bytes, mime_type)))
        return files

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
                            "OpenAI Images download transient failure with status "
                            f"{response.status_code}"
                        )
                    raise AiRenderError(
                        "OpenAI Images download failed with status "
                        f"{response.status_code}"
                    )
                mime_type = response.headers.get("content-type", "").split(";", maxsplit=1)[0]
                if not mime_type.startswith("image/"):
                    raise AiRenderError("OpenAI Images download returned non-image content")
                image_bytes = read_limited_response(
                    response,
                    max_bytes=MAX_IMAGE_BYTES,
                    label="OpenAI Images download",
                )
        except httpx.HTTPError:
            raise AiRenderTransientError("OpenAI Images download request failed") from None
        if not image_bytes:
            raise AiRenderError("OpenAI Images download returned empty content")
        return image_bytes, mime_type

    def _detect_mime_type(self, image_bytes: bytes) -> str:
        if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if image_bytes.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if image_bytes[:4] == b"RIFF" and image_bytes[8:12] == b"WEBP":
            return "image/webp"
        if self.output_format and self.output_format in _MIME_BY_FORMAT:
            return _MIME_BY_FORMAT[self.output_format]
        return "image/png"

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
