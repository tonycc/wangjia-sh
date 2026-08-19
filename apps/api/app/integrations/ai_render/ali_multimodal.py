import base64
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
    MAX_IMAGE_BYTES,
    MAX_PROVIDER_JSON_BYTES,
    build_safe_http_client,
    read_limited_response,
)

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
        extra_parameters: dict[str, Any] | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key.strip().strip("\"'“”‘’")
        self.endpoint_url = endpoint_url
        self.model = model
        self.size = size.replace("x", "*")
        # 编辑模型的自由参数通道(OPT1-11):prompt_extend / seed / watermark 等经此下发,
        # 型号与参数由 AiModelConfig 配置,不写死(能力发现后运营配置)。同键覆盖内置三键。
        self.extra_parameters = extra_parameters or {}
        self._owns_client = client is None
        self.client = client or build_safe_http_client(timeout_seconds=timeout_seconds)

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        endpoint_url = validate_public_https_url(self.endpoint_url)
        try:
            with self.client.stream(
                "POST",
                endpoint_url,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=self._request_payload(request),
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
        width, height = self._dimensions(
            payload,
            fallback=request.requested_output_size,
        )
        if (
            request.requested_output_size is not None
            and (width, height) != request.requested_output_size
        ):
            raise AiRenderError(
                "Alibaba multimodal generation returned an output size that "
                "does not match the frozen viewport contract"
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
        # 多图控制包:按 control_maps 顺序下载并内联,顺序即供应商"图1/图2/..."语义。
        for control_map in request.control_maps:
            image_bytes, mime_type = self._download(control_map.url)
            encoded = base64.b64encode(image_bytes).decode("ascii")
            content.append({"image": f"data:{mime_type};base64,{encoded}"})
        prompt = request.prompt or self._fallback_prompt(request)
        if request.control_maps:
            roles = "；".join(
                f"图{index}={self._control_map_role_label(control_map.role)}"
                for index, control_map in enumerate(request.control_maps, start=1)
            )
            prompt = f"输入图角色（按发送顺序）：{roles}。{prompt}"
        content.append({"text": prompt})

        parameters: dict[str, Any] = {"size": self.size, "n": 1}
        if request.negative_prompt:
            parameters["negative_prompt"] = request.negative_prompt
        parameters.update(self.extra_parameters)
        # 冻结场景显式携带的尺寸合同优先于模型配置与自由参数，避免运营侧
        # ``extra_parameters.size`` 再次把冻结的 3:4 画幅改回模型默认画幅。
        if request.requested_output_size is not None:
            parameters["size"] = (
                f"{request.requested_output_size[0]}"
                f"*{request.requested_output_size[1]}"
            )
        if request.repair is not None:
            x1, y1, x2, y2 = request.repair.region.pixel_bbox
            parameters["bbox_list"] = [[[x1, y1, x2, y2]]]
        return {
            "model": self.model,
            "input": {"messages": [{"role": "user", "content": content}]},
            "parameters": parameters,
        }

    @staticmethod
    def _control_map_role_label(role: str) -> str:
        labels = {
            "whitebox": "白模结构控制图",
            "semantic": "语义分区控制图",
            "instance": "实例分区控制图",
            "depth": "深度控制图",
            "normal": "法线控制图",
            "silhouette": "轮廓控制图",
            "style_ref": "风格参考图",
            "appearance_ref": "外观参考图",
            "base_image": "待编辑底图",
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
