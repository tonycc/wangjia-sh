import base64
from typing import Any

import httpx

from app.core.outbound_url import validate_public_https_url
from app.integrations.ai_render.base import AiRenderError, AiRenderRequest, AiRenderResult
from app.integrations.ai_render.safe_http import build_safe_http_client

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
        self.client = client or build_safe_http_client(
            base_url=base_url, timeout_seconds=timeout_seconds
        )
        self.generation_url = generation_url
        self.model = model
        self.size = size
        self.quality = quality
        self.output_format = output_format

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        endpoint, payload = self._build_request(request)
        request_url = self.generation_url or str(self.client.build_request("POST", endpoint).url)
        request_url = validate_public_https_url(request_url)
        response = self.client.post(
            request_url,
            headers={"Authorization": f"Bearer {self.api_key}"},
            json=payload,
        )
        if response.status_code >= 400:
            raise AiRenderError(
                f"OpenAI image generation failed with status {response.status_code}: "
                f"{self._extract_error_message(response)}"
            )

        payload = response.json()
        encoded_image = self._extract_b64_image(payload)
        if encoded_image is None:
            raise AiRenderError("OpenAI image generation response missing image data")

        try:
            image_bytes = base64.b64decode(encoded_image)
        except ValueError as error:
            raise AiRenderError("OpenAI image generation returned invalid image data") from error

        provider_request_id = str(payload.get("id") or f"openai-{request.scene_id}")
        width, height = self._parse_size()
        return AiRenderResult(
            image_url=f"openai://images/{provider_request_id}",
            image_bytes=image_bytes,
            mime_type=self._mime_type(),
            width=width,
            height=height,
            provider_request_id=provider_request_id,
        )

    def _build_request(self, request: AiRenderRequest) -> tuple[str, dict[str, Any]]:
        payload: dict[str, Any] = {
            "model": self.model,
            "prompt": self._build_prompt(request),
            "size": self.size,
            "quality": self.quality,
            "output_format": self.output_format,
            "n": 1,
        }
        if not request.control_maps:
            return "/images/generations", payload

        payload["images"] = [
            {"image_url": control_map.url} for control_map in request.control_maps
        ]
        return "/images/edits", payload

    def _build_prompt(self, request: AiRenderRequest) -> str:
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
            map_names = ", ".join(control_map.name for control_map in request.control_maps)
            prompt = (
                f"{prompt} Use the attached structural control maps ({map_names}) "
                "as layout constraints; keep room boundaries, walls, doors, and windows aligned."
            )
        if request.layout_constraints:
            prompt = (
                f"{prompt} Floor-plan constraints: "
                f"{self._format_layout_constraints(request.layout_constraints)}"
            )
        return prompt

    def _format_layout_constraints(self, constraints: list[str]) -> str:
        return " ".join(
            f"{index}. {constraint}" for index, constraint in enumerate(constraints, start=1)
        )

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

    def _extract_error_message(self, response: httpx.Response) -> str:
        try:
            payload = response.json()
        except ValueError:
            return response.text

        error = payload.get("error")
        if isinstance(error, dict):
            message = error.get("message")
            if isinstance(message, str):
                return message
        return str(payload)
