import base64
from typing import Any

import httpx

from app.integrations.ai_render.base import AiRenderError, AiRenderRequest, AiRenderResult

GENERATION_PATH = "/api/v1/services/aigc/multimodal-generation/generation"


class WanxiangImageRenderAdapter:
    """Aliyun DashScope 万相 image generation (wan2.6/2.7 image series).

    Uses the synchronous multimodal-generation protocol: a single POST returns the
    generated image URL directly (no task polling). Request carries the prompt as a
    user message; the response exposes the image at
    output.choices[0].message.content[].image.
    """

    def __init__(
        self,
        api_key: str,
        client: httpx.Client | None = None,
        endpoint: str = "https://dashscope.aliyuncs.com",
        model: str = "wan2.7-image-pro",
        size: str = "1280*1280",
        timeout_seconds: float = 300.0,
    ) -> None:
        self.api_key = api_key.strip().strip("\"'“”‘’")
        self.endpoint = endpoint.rstrip("/")
        self.client = client or httpx.Client(timeout=timeout_seconds)
        self.model = model
        self.size = size

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        prompt = request.prompt or self._fallback_prompt(request)
        content: list[dict[str, str]] = []
        if request.control_image_bytes:
            encoded = base64.b64encode(request.control_image_bytes).decode("ascii")
            content.append({"image": f"data:{request.control_image_mime};base64,{encoded}"})
        content.append({"text": prompt})
        parameters: dict[str, Any] = {"size": self.size, "n": 1}
        if request.negative_prompt:
            parameters["negative_prompt"] = request.negative_prompt

        response = self.client.post(
            f"{self.endpoint}{GENERATION_PATH}",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "input": {"messages": [{"role": "user", "content": content}]},
                "parameters": parameters,
            },
        )
        if response.status_code >= 400:
            raise AiRenderError(
                f"Wanxiang image generation failed with status {response.status_code}: "
                f"{self._error_message(response)}"
            )
        payload = response.json()
        image_url = self._extract_image_url(payload)
        if image_url is None:
            raise AiRenderError("Wanxiang image generation response missing image URL")
        image_bytes, mime_type = self._download(image_url)
        width, height = self._dimensions(payload)
        provider_request_id = str(payload.get("request_id") or request.scene_id)
        return AiRenderResult(
            image_url=f"wanxiang://images/{provider_request_id}",
            image_bytes=image_bytes,
            mime_type=mime_type,
            width=width,
            height=height,
            provider_request_id=provider_request_id,
        )

    def _download(self, image_url: str) -> tuple[bytes, str]:
        # DashScope returns a pre-signed OSS URL (valid ~24h); fetch it without the
        # API bearer token so the key is never sent to the asset host.
        response = self.client.get(image_url)
        if response.status_code >= 400:
            raise AiRenderError(
                f"Wanxiang image download failed with status {response.status_code}"
            )
        if not response.content:
            raise AiRenderError("Wanxiang image download returned empty content")
        return response.content, response.headers.get("content-type") or "image/png"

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

    def _dimensions(self, payload: dict[str, Any]) -> tuple[int, int]:
        size = self.size
        usage = payload.get("usage")
        if isinstance(usage, dict) and isinstance(usage.get("size"), str):
            size = usage["size"]
        if "*" in size:
            width, height = size.split("*", maxsplit=1)
            try:
                return int(width), int(height)
            except ValueError:
                pass
        return 1280, 1280

    def _fallback_prompt(self, request: AiRenderRequest) -> str:
        return f"为{request.room_type}生成一张写实室内设计效果图，风格：{request.style_code}。"

    def _error_message(self, response: httpx.Response) -> str:
        try:
            payload = response.json()
        except ValueError:
            return response.text
        message = payload.get("message")
        return message if isinstance(message, str) else str(payload)
