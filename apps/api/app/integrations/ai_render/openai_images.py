import base64
import binascii
import json
from typing import Any

import httpx

from app.core.outbound_url import validate_public_https_url
from app.integrations.ai_render.base import (
    AiRenderError,
    AiRenderRequest,
    AiRenderResult,
    AiRenderTransientError,
)
from app.integrations.ai_render.safe_http import (
    MAX_PROVIDER_JSON_BYTES,
    build_safe_http_client,
    read_limited_response,
)

ROOM_LABELS = {
    "living_room": "living room",
    "master_bedroom": "master bedroom",
}


class OpenAIImagesRenderAdapter:
    def __init__(
        self,
        api_key: str,
        client: httpx.Client | None = None,
        base_url: str = "https://api.openai.com/v1",
        model: str = "gpt-image-2",
        size: str = "1024x1024",
        quality: str = "low",
        output_format: str = "jpeg",
        timeout_seconds: float = 120.0,
        generation_url: str | None = None,
    ) -> None:
        self.api_key = api_key.strip().strip("\"'“”‘’")
        self._owns_client = client is None
        self.client = client or build_safe_http_client(
            base_url=base_url, timeout_seconds=timeout_seconds
        )
        self.generation_url = generation_url
        self.model = model
        self.size = size
        self.quality = quality
        self.output_format = output_format

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        prompt = self._resolve_prompt(request)
        if request.control_image_bytes:
            response_bytes = self._post_edit(request, prompt)
        else:
            response_bytes = self._post_generation(prompt)
        return self._parse_response(response_bytes, request.scene_id)

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def _resolve_prompt(self, request: AiRenderRequest) -> str:
        prompt = request.prompt if request.prompt else self._fallback_prompt(request)
        if request.negative_prompt:
            prompt = f"{prompt}\n避免出现：{request.negative_prompt}"
        return prompt

    def _resolve_generations_url(self) -> str:
        url = self.generation_url or str(
            self.client.build_request("POST", "/images/generations").url
        )
        return validate_public_https_url(url)

    def _resolve_edits_url(self) -> str:
        if self.generation_url is None:
            url = str(self.client.build_request("POST", "/images/edits").url)
        elif self.generation_url.endswith("/images/generations"):
            url = (
                self.generation_url.rsplit("/images/generations", 1)[0]
                + "/images/edits"
            )
        else:
            raise AiRenderError(
                "当前模型配置为 full_url 模式且地址不以 /images/generations 结尾，"
                "无法推导编辑接口地址。请改用 base_url 模式以支持控制图传入。"
            )
        return validate_public_https_url(url)

    def _post_generation(self, prompt: str) -> bytes:
        url = self._resolve_generations_url()
        payload = {
            "model": self.model,
            "prompt": prompt,
            "size": self.size,
            "quality": self.quality,
            "output_format": self.output_format,
            "n": 1,
        }
        return self._stream_request(url, json=payload)

    def _post_edit(self, request: AiRenderRequest, prompt: str) -> bytes:
        url = self._resolve_edits_url()
        form_fields = {
            "model": self.model,
            "prompt": prompt,
            "size": self.size,
            "quality": self.quality,
            "n": "1",
        }
        files = [
            (
                "image[]",
                ("control.png", request.control_image_bytes, request.control_image_mime),
            )
        ]
        return self._stream_request(url, data=form_fields, files=files)

    def _stream_request(self, url: str, **kwargs: Any) -> bytes:
        try:
            with self.client.stream(
                "POST",
                url,
                headers={"Authorization": f"Bearer {self.api_key}"},
                **kwargs,
            ) as response:
                if not 200 <= response.status_code < 300:
                    if response.status_code == 429 or response.status_code >= 500:
                        raise AiRenderTransientError(
                            "OpenAI image generation failed with transient status "
                            f"{response.status_code}"
                        )
                    raise AiRenderError(
                        f"OpenAI image generation failed with status {response.status_code}"
                    )
                return read_limited_response(
                    response,
                    max_bytes=MAX_PROVIDER_JSON_BYTES,
                    label="OpenAI image generation response",
                )
        except httpx.HTTPError:
            raise AiRenderTransientError(
                "OpenAI image generation request failed"
            ) from None

    def _parse_response(self, response_bytes: bytes, scene_id: str) -> AiRenderResult:
        try:
            payload = json.loads(response_bytes)
        except ValueError as error:
            raise AiRenderError("OpenAI image generation returned invalid JSON") from error
        if not isinstance(payload, dict):
            raise AiRenderError("OpenAI image generation returned invalid JSON")
        encoded_image = self._extract_b64_image(payload)
        if encoded_image is None:
            raise AiRenderError("OpenAI image generation response missing image data")

        try:
            image_bytes = base64.b64decode(encoded_image, validate=True)
        except (binascii.Error, ValueError) as error:
            raise AiRenderError(
                "OpenAI image generation returned invalid image data"
            ) from error
        if not image_bytes:
            raise AiRenderError("OpenAI image generation returned empty image data")

        provider_request_id = str(payload.get("id") or f"openai-{scene_id}")
        width, height = self._parse_size()
        usage = payload.get("usage")
        return AiRenderResult(
            image_url=f"openai://images/{provider_request_id}",
            image_bytes=image_bytes,
            mime_type=self._mime_type(),
            width=width,
            height=height,
            provider_request_id=provider_request_id,
            usage_json=usage if isinstance(usage, dict) else None,
        )

    def _fallback_prompt(self, request: AiRenderRequest) -> str:
        room_label = ROOM_LABELS.get(
            request.room_type, request.room_type.replace("_", " ")
        )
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
                f"{i}. {c}" for i, c in enumerate(request.layout_constraints, start=1)
            )
            prompt = f"{prompt} Floor-plan constraints: {constraints}"
        return prompt

    def _parse_size(self) -> tuple[int, int]:
        if "x" not in self.size:
            return 1024, 1024
        width, height = self.size.split("x", maxsplit=1)
        try:
            return int(width), int(height)
        except ValueError:
            return 1024, 1024

    def _mime_type(self) -> str:
        if self.output_format == "png":
            return "image/png"
        if self.output_format == "webp":
            return "image/webp"
        return "image/jpeg"

    def _extract_b64_image(self, payload: dict[str, Any]) -> str | None:
        data = payload.get("data")
        if not isinstance(data, list) or not data:
            return None
        first_item = data[0]
        if not isinstance(first_item, dict):
            return None
        encoded_image = first_item.get("b64_json")
        if not isinstance(encoded_image, str) or not encoded_image:
            return None
        return encoded_image
