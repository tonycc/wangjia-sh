import time
from collections.abc import Callable
from typing import Any

import httpx

from app.integrations.ai_render.base import AiRenderError, AiRenderRequest, AiRenderResult

SUBMIT_PATH = "/api/v1/services/aigc/text2image/image-synthesis"
TASK_PATH_PREFIX = "/api/v1/tasks/"


class WanxiangImageRenderAdapter:
    def __init__(
        self,
        api_key: str,
        client: httpx.Client | None = None,
        endpoint: str = "https://dashscope.aliyuncs.com",
        model: str = "",
        size: str = "1280*960",
        poll_interval_seconds: float = 3.0,
        timeout_seconds: float = 120.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api_key = api_key.strip().strip("\"'“”‘’")
        self.endpoint = endpoint.rstrip("/")
        self.client = client or httpx.Client(timeout=timeout_seconds)
        self.model = model
        self.size = size
        self.poll_interval_seconds = poll_interval_seconds
        self.timeout_seconds = timeout_seconds
        self._sleep = sleep

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        task_id = self._submit_task(request)
        image_url = self._poll_task(task_id)
        image_bytes, mime_type = self._download(image_url)
        width, height = self._parse_size()
        return AiRenderResult(
            image_url=f"wanxiang://images/{task_id}",
            image_bytes=image_bytes,
            mime_type=mime_type,
            width=width,
            height=height,
            provider_request_id=task_id,
        )

    def _submit_task(self, request: AiRenderRequest) -> str:
        prompt = request.prompt or self._fallback_prompt(request)
        response = self.client.post(
            f"{self.endpoint}{SUBMIT_PATH}",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "X-DashScope-Async": "enable",
            },
            json={
                "model": self.model,
                "input": {"prompt": prompt, "negative_prompt": request.negative_prompt},
                "parameters": {"size": self.size, "n": 1},
            },
        )
        if response.status_code >= 400:
            raise AiRenderError(
                f"Wanxiang task submit failed with status {response.status_code}: "
                f"{self._error_message(response)}"
            )
        output = response.json().get("output") or {}
        task_id = output.get("task_id")
        if not task_id:
            raise AiRenderError("Wanxiang task submit response missing task_id")
        return str(task_id)

    def _poll_task(self, task_id: str) -> str:
        deadline = time.monotonic() + self.timeout_seconds
        while True:
            response = self.client.get(
                f"{self.endpoint}{TASK_PATH_PREFIX}{task_id}",
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
            if response.status_code >= 400:
                raise AiRenderError(
                    f"Wanxiang task query failed with status {response.status_code}: "
                    f"{self._error_message(response)}"
                )
            output = response.json().get("output") or {}
            status = output.get("task_status")
            if status == "SUCCEEDED":
                image_url = self._extract_image_url(output)
                if image_url is None:
                    raise AiRenderError("Wanxiang task succeeded but response missing image URL")
                return image_url
            if status == "FAILED":
                raise AiRenderError(f"Wanxiang task failed: {output.get('message') or task_id}")
            if time.monotonic() >= deadline:
                raise AiRenderError(
                    f"Wanxiang task did not complete within {self.timeout_seconds}s"
                )
            self._sleep(self.poll_interval_seconds)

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

    def _extract_image_url(self, output: dict[str, Any]) -> str | None:
        results = output.get("results")
        if not isinstance(results, list) or not results:
            return None
        first = results[0]
        if not isinstance(first, dict):
            return None
        url = first.get("url")
        return url if isinstance(url, str) and url else None

    def _parse_size(self) -> tuple[int, int]:
        if "*" not in self.size:
            return 1024, 1024
        width, height = self.size.split("*", maxsplit=1)
        try:
            return int(width), int(height)
        except ValueError:
            return 1024, 1024

    def _fallback_prompt(self, request: AiRenderRequest) -> str:
        return f"为{request.room_type}生成一张写实室内设计效果图，风格：{request.style_code}。"

    def _error_message(self, response: httpx.Response) -> str:
        try:
            payload = response.json()
        except ValueError:
            return response.text
        message = payload.get("message")
        return message if isinstance(message, str) else str(payload)
