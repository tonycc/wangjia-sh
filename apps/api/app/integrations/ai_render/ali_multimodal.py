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


class AliMultimodalRenderAdapter:
    def __init__(
        self,
        *,
        api_key: str,
        endpoint_url: str,
        model: str,
        size: str,
        timeout_seconds: float,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key.strip().strip("\"'“”‘’")
        self.endpoint_url = endpoint_url
        self.model = model
        self.size = size.replace("x", "*")
        self.client = client or build_safe_http_client(timeout_seconds=timeout_seconds)

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        endpoint_url = validate_public_https_url(self.endpoint_url)
        response = self.client.post(
            endpoint_url,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json=self._request_payload(request),
        )
        if not 200 <= response.status_code < 300:
            raise AiRenderError(
                "Alibaba multimodal generation failed with status "
                f"{response.status_code}: {self._error_message(response)}"
            )

        try:
            payload = response.json()
        except ValueError as error:
            raise AiRenderError("Alibaba multimodal generation returned invalid JSON") from error
        if not isinstance(payload, dict):
            raise AiRenderError("Alibaba multimodal generation returned invalid JSON")

        image_url = self._extract_image_url(payload)
        if image_url is None:
            raise AiRenderError("Alibaba multimodal generation response missing image URL")

        image_bytes, mime_type = self._download(image_url)
        width, height = self._dimensions(payload)
        request_id = str(payload.get("request_id") or request.scene_id)
        return AiRenderResult(
            image_url=f"ali-multimodal://images/{request_id}",
            image_bytes=image_bytes,
            mime_type=mime_type,
            width=width,
            height=height,
            provider_request_id=request_id,
        )

    def _request_payload(self, request: AiRenderRequest) -> dict[str, Any]:
        content: list[dict[str, str]] = []
        if request.control_image_bytes:
            encoded = base64.b64encode(request.control_image_bytes).decode("ascii")
            content.append(
                {"image": f"data:{request.control_image_mime};base64,{encoded}"}
            )
        content.append({"text": request.prompt or self._fallback_prompt(request)})

        parameters: dict[str, Any] = {"size": self.size, "n": 1}
        if request.negative_prompt:
            parameters["negative_prompt"] = request.negative_prompt
        return {
            "model": self.model,
            "input": {"messages": [{"role": "user", "content": content}]},
            "parameters": parameters,
        }

    def _download(self, image_url: str) -> tuple[bytes, str]:
        safe_url = validate_public_https_url(image_url)
        response = self.client.get(safe_url)
        if not 200 <= response.status_code < 300:
            raise AiRenderError(
                f"Alibaba multimodal image download failed with status {response.status_code}"
            )
        if not response.content:
            raise AiRenderError("Alibaba multimodal image download returned empty content")
        mime_type = response.headers.get("content-type", "").split(";", maxsplit=1)[0]
        if not mime_type.startswith("image/"):
            raise AiRenderError("Alibaba multimodal image download returned non-image content")
        return response.content, mime_type

    def _dimensions(self, payload: dict[str, Any]) -> tuple[int, int]:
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

    def _error_message(self, response: httpx.Response) -> str:
        try:
            payload = response.json()
        except ValueError:
            return response.text
        if isinstance(payload, dict):
            message = payload.get("message")
            if isinstance(message, str):
                return message
        return str(payload)
