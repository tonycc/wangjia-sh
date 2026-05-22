from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from app.integrations.ai_render.base import AiRenderError, AiRenderRequest, AiRenderResult

TOKEN_PLAN_IMAGE_ENDPOINT_PATH = "/api/v1/services/aigc/multimodal-generation/generation"
DEFAULT_TOKEN_PLAN_IMAGE_ENDPOINT = (
    "https://token-plan.cn-beijing.maas.aliyuncs.com"
    f"{TOKEN_PLAN_IMAGE_ENDPOINT_PATH}"
)

ROOM_LABELS = {
    "living_room": "living room",
    "master_bedroom": "master bedroom",
}


class TokenPlanImagesRenderAdapter:
    def __init__(
        self,
        api_key: str,
        client: httpx.Client | None = None,
        endpoint_url: str = DEFAULT_TOKEN_PLAN_IMAGE_ENDPOINT,
        model: str = "qwen-image-2.0-pro",
        size: str = "1024x1024",
        timeout_seconds: float = 120.0,
    ) -> None:
        self.api_key = api_key.strip().strip("\"'“”‘’")
        self.client = client or httpx.Client(timeout=timeout_seconds)
        self.endpoint_url = endpoint_url
        self.model = model
        self.size = size

    @classmethod
    def endpoint_from_compatible_base_url(cls, base_url: str) -> str:
        parsed = urlsplit(base_url)
        return urlunsplit(
            (
                parsed.scheme,
                parsed.netloc,
                TOKEN_PLAN_IMAGE_ENDPOINT_PATH,
                "",
                "",
            )
        )

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        response = self.client.post(
            self.endpoint_url,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "input": {
                    "messages": [
                        {
                            "role": "user",
                            "content": [{"text": self._build_prompt(request)}],
                        }
                    ]
                },
                "parameters": {"size": self._token_plan_size()},
            },
        )
        if response.status_code >= 400:
            raise AiRenderError(
                f"Token Plan image generation failed with status {response.status_code}: "
                f"{self._extract_error_message(response)}"
            )

        payload = response.json()
        image_url = self._extract_image_url(payload)
        if image_url is None:
            raise AiRenderError("Token Plan image generation response missing image URL")

        image_response = self.client.get(image_url)
        if image_response.status_code >= 400:
            raise AiRenderError(
                f"Token Plan image download failed with status {image_response.status_code}"
            )
        if not image_response.content:
            raise AiRenderError("Token Plan image download returned empty content")

        width, height = self._dimensions(payload)
        provider_request_id = str(payload.get("request_id") or request.scene_id)
        return AiRenderResult(
            image_url=f"token-plan://images/{provider_request_id}",
            image_bytes=image_response.content,
            mime_type=image_response.headers.get("content-type") or "image/jpeg",
            width=width,
            height=height,
            provider_request_id=provider_request_id,
        )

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
                f"{prompt} Use the structural control maps ({map_names}) "
                "as layout constraints."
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

    def _token_plan_size(self) -> str:
        return self.size.replace("x", "*")

    def _dimensions(self, payload: dict[str, Any]) -> tuple[int, int]:
        usage = payload.get("usage")
        if isinstance(usage, dict):
            width = usage.get("width")
            height = usage.get("height")
            if isinstance(width, int) and isinstance(height, int):
                return width, height

        if "*" in self._token_plan_size():
            width, height = self._token_plan_size().split("*", maxsplit=1)
            try:
                return int(width), int(height)
            except ValueError:
                pass
        return 1024, 1024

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

    def _extract_error_message(self, response: httpx.Response) -> str:
        try:
            payload = response.json()
        except ValueError:
            return response.text

        message = payload.get("message")
        if isinstance(message, str):
            return message
        return str(payload)
