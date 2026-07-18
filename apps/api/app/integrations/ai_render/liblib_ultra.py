"""LiblibAI 星流 ultra 渲染适配器(OPT4-3 / L4 托管硬约束)。

工作流配方(OPT4-2 spike 四轮定稿):star-3 旗舰 ultra 端点 + 平台内置 controlType=line
线稿控制。控制图为 solid 消隐图(门实心黑/窗描边),经公网签名 URL 传入(ultra 的
controlImage 只收 URL,不收 base64——spike 实测)。异步:提交拿 generateUuid → 轮询 status
→ 下载产出图。凭据 api_key_ciphertext 存 "AccessKey:SecretKey" 拼接密文。
"""

import base64
import hashlib
import hmac
import json
import time
import uuid as uuid_lib
from typing import Any

import httpx

from app.core.logging import log_event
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

ULTRA_PATH = "/api/generate/webui/text2img/ultra"
STATUS_PATH = "/api/generate/webui/status"
# star-3 旗舰简易模式模板(spike 定稿);随平台版本演进,故配置化可覆盖
DEFAULT_ULTRA_TEMPLATE = "5d7e67009b344550bc1aa6ccbfa1d7f4"
# 终态:5 成功 / 6 失败 / 10 过期
_TERMINAL_STATUS = frozenset({5, 6, 10})
_SUCCESS_STATUS = 5


def sign_query(uri: str, secret_key: str) -> dict[str, str]:
    """LiblibAI AK/SK 签名:HMAC-SHA1(uri&timestamp&nonce) → urlsafe base64 去填充。"""
    timestamp = str(int(time.time() * 1000))
    nonce = uuid_lib.uuid4().hex
    content = "&".join((uri, timestamp, nonce))
    digest = hmac.new(secret_key.encode(), content.encode(), hashlib.sha1).digest()
    signature = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return {"Signature": signature, "Timestamp": timestamp, "SignatureNonce": nonce}


def split_credentials(api_key: str) -> tuple[str, str]:
    """解析 "AccessKey:SecretKey" 拼接凭据。"""
    access_key, sep, secret_key = api_key.partition(":")
    if not sep or not access_key.strip() or not secret_key.strip():
        raise AiRenderError("LiblibAI 凭据格式应为 AccessKey:SecretKey")
    return access_key.strip(), secret_key.strip()


class LiblibUltraRenderAdapter:
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        size: str,
        timeout_seconds: float,
        control_type: str = "line",
        ultra_template: str = DEFAULT_ULTRA_TEMPLATE,
        poll_interval_seconds: float = 2.0,
        submit_retries: int = 0,
        client: httpx.Client | None = None,
    ) -> None:
        self.access_key, self.secret_key = split_credentials(api_key)
        self.base_url = base_url.rstrip("/")
        self.width, self.height = self._parse_size(size)
        self.timeout_seconds = timeout_seconds
        self.control_type = control_type
        self.ultra_template = ultra_template
        self.poll_interval_seconds = poll_interval_seconds
        self.submit_retries = submit_retries
        self._owns_client = client is None
        self.client = client or build_safe_http_client(timeout_seconds=60.0)

    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        control_url = self._control_url(request)
        started = time.perf_counter()
        generate_uuid = self._submit(request.prompt, control_url)
        # submit 已产生上游任务/可能开始计费，必须在轮询前把回执交给 pipeline
        # write-ahead 落库；即使随后超时或 worker 崩溃，也保留对账身份。
        if request.on_provider_request_id is not None:
            try:
                request.on_provider_request_id(generate_uuid)
            except Exception as error:  # noqa: BLE001 — 回执观测失败不能触发重复提交
                log_event(
                    "ai_render.liblib.provider_request_id_callback_failed",
                    error_code=error.__class__.__name__,
                )
        submitted = time.perf_counter()
        data = self._poll(generate_uuid)
        generated = time.perf_counter()

        return self._build_result(
            generate_uuid,
            data,
            latency_submit_ms=int((submitted - started) * 1000),
            latency_generate_ms=int((generated - submitted) * 1000),
            generated_at=generated,
        )

    def resume_scene(self, provider_request_id: str) -> AiRenderResult:
        """按持久化的 generateUuid 恢复轮询，不重新调用 submit。"""
        started = time.perf_counter()
        data = self._poll(provider_request_id)
        generated = time.perf_counter()
        return self._build_result(
            provider_request_id,
            data,
            latency_submit_ms=0,
            latency_generate_ms=int((generated - started) * 1000),
            generated_at=generated,
            resumed=True,
        )

    def _build_result(
        self,
        generate_uuid: str,
        data: dict[str, Any],
        *,
        latency_submit_ms: int,
        latency_generate_ms: int,
        generated_at: float,
        resumed: bool = False,
    ) -> AiRenderResult:
        """把轮询终态下载并转换为统一结果。"""

        image = self._first_image(data)
        image_url = image.get("imageUrl")
        if not isinstance(image_url, str) or not image_url:
            raise AiRenderError("LiblibAI 成功状态但缺少 imageUrl")
        image_bytes, mime_type = self._download(image_url)
        downloaded = time.perf_counter()

        seed = image.get("seed")
        usage = {
            "image_count": 1,
            "points_cost": data.get("pointsCost"),
            "account_balance": data.get("accountBalance"),
            # 分段时延(ms):为 OPT4-4 时长维度采数
            "latency_submit_ms": latency_submit_ms,
            "latency_generate_ms": latency_generate_ms,
            "latency_download_ms": int((downloaded - generated_at) * 1000),
        }
        if resumed:
            usage["resumed"] = True
        return AiRenderResult(
            image_url=f"liblib-ultra://images/{generate_uuid}",
            image_bytes=image_bytes,
            mime_type=mime_type,
            width=self.width,
            height=self.height,
            provider_request_id=generate_uuid,
            usage_json=usage,
            seed=seed if isinstance(seed, int) else None,
        )

    def _control_url(self, request: AiRenderRequest) -> str:
        """ultra 只收公网 URL 控制图(不收 base64);取 control_maps 首项 url。"""
        for control in request.control_maps:
            if control.url:
                return validate_public_https_url(control.url)
        raise AiRenderError("LiblibAI ultra 需控制图公网 URL(control_maps[].url),未提供")

    def _submit(self, prompt: str, control_url: str) -> str:
        payload = {
            "templateUuid": self.ultra_template,
            "generateParams": {
                "prompt": prompt or "photorealistic interior render",
                "imageSize": {"width": self.width, "height": self.height},
                "imgCount": 1,
                "controlnet": {
                    "controlType": self.control_type,
                    "controlImage": control_url,
                },
            },
        }
        last: AiRenderError | None = None
        for attempt in range(self.submit_retries + 1):
            try:
                data = self._post(ULTRA_PATH, payload)
                generate_uuid = data.get("generateUuid")
                if not generate_uuid:
                    raise AiRenderError(f"LiblibAI 提交未返回 generateUuid: {data}")
                return str(generate_uuid)
            except AiRenderError as error:
                # 试用/并发配额 QPS 低:429 退避重跑;其余错误立即抛出
                if "429" not in str(error) or attempt >= self.submit_retries:
                    raise
                last = error
                time.sleep(min(10.0 * (2**attempt), 30.0))
        raise last  # pragma: no cover

    def _poll(self, generate_uuid: str) -> dict[str, Any]:
        deadline = time.monotonic() + self.timeout_seconds
        while True:
            data = self._post(STATUS_PATH, {"generateUuid": generate_uuid})
            status = data.get("generateStatus")
            status_int = status if isinstance(status, int) else 0
            if status_int in _TERMINAL_STATUS:
                if status_int != _SUCCESS_STATUS:
                    msg = data.get("generateMsg") or f"status={status_int}"
                    raise AiRenderError(f"LiblibAI 生成失败: {msg}")
                return data
            if time.monotonic() > deadline:
                raise AiRenderError(
                    f"LiblibAI 轮询超时({self.timeout_seconds}s),末态 status={status_int}"
                )
            time.sleep(self.poll_interval_seconds)

    def _first_image(self, data: dict[str, Any]) -> dict[str, Any]:
        images = data.get("images")
        if not isinstance(images, list) or not images:
            raise AiRenderError("LiblibAI 成功状态但无产出图")
        first = images[0]
        if not isinstance(first, dict):
            raise AiRenderError("LiblibAI 产出图结构非法")
        audit = first.get("auditStatus")
        # auditStatus=3 通过(spike 实测);非通过态视为审核拒绝,结构化归因
        if isinstance(audit, int) and audit not in (1, 3):
            raise AiRenderError(f"LiblibAI 审核未通过(auditStatus={audit})")
        return first

    def _post(self, uri: str, payload: dict[str, Any]) -> dict[str, Any]:
        query = sign_query(uri, self.secret_key)
        url = validate_public_https_url(
            f"{self.base_url}{uri}?AccessKey={self.access_key}"
            f"&Signature={query['Signature']}&Timestamp={query['Timestamp']}"
            f"&SignatureNonce={query['SignatureNonce']}"
        )
        try:
            with self.client.stream(
                "POST", url, headers={"Content-Type": "application/json"}, json=payload
            ) as response:
                if response.status_code == 429:
                    raise AiRenderTransientError("LiblibAI 请求过多(HTTP 429)")
                if not 200 <= response.status_code < 300:
                    if response.status_code >= 500:
                        raise AiRenderTransientError(
                            f"LiblibAI 请求失败 HTTP {response.status_code}"
                        )
                    raise AiRenderError(f"LiblibAI 请求失败 HTTP {response.status_code}")
                body = read_limited_response(
                    response, max_bytes=MAX_PROVIDER_JSON_BYTES, label="LiblibAI 响应"
                )
        except httpx.HTTPError:
            raise AiRenderTransientError("LiblibAI 请求异常") from None

        try:
            envelope = json.loads(body)
        except ValueError as error:
            raise AiRenderError("LiblibAI 返回非法 JSON") from error
        if not isinstance(envelope, dict):
            raise AiRenderError("LiblibAI 返回非法 JSON")
        code = envelope.get("code")
        if code == 429 or (isinstance(code, int) and code == 429):
            raise AiRenderTransientError("LiblibAI 请求过多(code 429)")
        if code not in (0, None):
            raise AiRenderError(f"LiblibAI 业务错误 code={code} msg={envelope.get('msg')}")
        data = envelope.get("data")
        return data if isinstance(data, dict) else {}

    def _download(self, image_url: str) -> tuple[bytes, str]:
        safe_url = validate_public_https_url(image_url)
        try:
            with self.client.stream("GET", safe_url) as response:
                if not 200 <= response.status_code < 300:
                    if response.status_code == 429 or response.status_code >= 500:
                        raise AiRenderTransientError(
                            f"LiblibAI 图片下载失败 HTTP {response.status_code}"
                        )
                    raise AiRenderError(
                        f"LiblibAI 图片下载失败 HTTP {response.status_code}"
                    )
                mime_type = response.headers.get("content-type", "").split(";", 1)[0]
                if not mime_type.startswith("image/"):
                    raise AiRenderError("LiblibAI 图片下载返回非图片内容")
                image_bytes = read_limited_response(
                    response, max_bytes=MAX_IMAGE_BYTES, label="LiblibAI 图片下载"
                )
        except httpx.HTTPError:
            raise AiRenderTransientError("LiblibAI 图片下载异常") from None
        if not image_bytes:
            raise AiRenderError("LiblibAI 图片下载为空")
        return image_bytes, mime_type

    def _parse_size(self, size: str) -> tuple[int, int]:
        text = size.strip().lower().replace("*", "x").replace("×", "x")
        parts = text.split("x")
        if len(parts) == 2:
            try:
                width, height = int(parts[0]), int(parts[1])
                if width > 0 and height > 0:
                    return width, height
            except ValueError:
                pass
        return 1280, 1280

    def close(self) -> None:
        if self._owns_client:
            self.client.close()
