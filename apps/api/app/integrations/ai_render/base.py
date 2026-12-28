from collections.abc import Callable
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field


class AiRenderControlMap(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    url: str
    content_type: str
    size_bytes: int
    # 控制图角色声明:whitebox | semantic | instance | depth | style_ref(真实角色,
    # 阶段 D 起不再有 lineart 兼容默认值——调用方必须显式声明真实 role)。
    role: str
    # §7.1 完整字段(阶段 A / Task A8):对象存储路径(留档/对账)与投递方式。
    # R6 审计确认 ali_multimodal 没有逐图 strength 参数，禁止保留仅在本地存在、
    # 供应商实际未消费的伪控制字段。
    object_path: str | None = None
    delivery: str = "model_input"
    # 直通生图路径由 Worker 直接传入内存字节，避免重复走公网 HTTPS 回读对象存储。
    inline_bytes: bytes | None = Field(default=None, exclude=True, repr=False)
    # 便捷别名:内容上传后经 storage.signed_url 得到的公网 URL 即 url 字段本身。
    @property
    def signed_url(self) -> str:
        return self.url


class AiRenderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    scene_id: str
    room_type: str
    style_code: str
    prompt: str = ""
    negative_prompt: str = ""
    control_maps: list[AiRenderControlMap] = Field(default_factory=list)
    layout_constraints: list[str] = Field(default_factory=list)
    requested_output_size: tuple[int, int] | None = None
    # 请求组装完成后、提交供应商前持久化有效文本/参数；不序列化进供应商请求。
    on_provider_request_prepared: Callable[[dict], None] | None = Field(
        default=None, exclude=True, repr=False,
    )
    # 异步供应商提交成功后立即回传任务 ID。该回调只用于进程内 write-ahead
    # 持久化，不属于供应商请求载荷，也不参与 Pydantic 序列化。
    on_provider_request_id: Callable[[str], None] | None = Field(
        default=None,
        exclude=True,
        repr=False,
    )


class AiRenderResult(BaseModel):
    image_url: str
    image_bytes: bytes | None = None
    mime_type: str = "image/jpeg"
    width: int
    height: int
    provider_request_id: str
    # 供应商返回的 usage(token/尺寸计费明细)与 seed;留痕数据源(OPT1-13)
    usage_json: dict | None = None
    seed: int | None = None


class AiRenderError(Exception):
    pass


class AiRenderTimeoutError(AiRenderError):
    """供应商轮询/等待超时(映射 error_codes.PROVIDER_TIMEOUT,见 A1 分组表)。"""


class AiRenderTransientError(AiRenderError):
    """可安全进入有限重试策略的供应商瞬时错误。"""


class AiRenderGuardError(AiRenderError):
    def __init__(self, message: str, *, usage_json: dict) -> None:
        super().__init__(message)
        self.usage_json = usage_json


class AiRenderRetryExhaustedError(AiRenderGuardError):
    def __init__(
        self,
        cause: AiRenderTransientError,
        *,
        attempts: int,
        circuit_opened: bool,
    ) -> None:
        super().__init__(
            f"AI 供应商瞬时错误重试已停止: {cause}",
            usage_json={
                "provider_guard": {
                    "attempts": attempts,
                    "retries": max(attempts - 1, 0),
                    "circuit_opened": circuit_opened,
                    "provider_error_code": cause.__class__.__name__,
                }
            },
        )


class AiRenderCircuitOpenError(AiRenderGuardError):
    def __init__(self, guard_key: str) -> None:
        super().__init__(
            "AI 供应商短时熔断中，请稍后重试",
            usage_json={
                "provider_guard": {
                    "attempts": 0,
                    "retries": 0,
                    "circuit_opened": True,
                    "guard_key": guard_key,
                }
            },
        )


class AiRenderCapacityError(AiRenderGuardError):
    def __init__(self, guard_key: str) -> None:
        super().__init__(
            "AI 供应商并发已满，等待许可超时",
            usage_json={
                "provider_guard": {
                    "attempts": 0,
                    "retries": 0,
                    "capacity_timeout": True,
                    "guard_key": guard_key,
                }
            },
        )


class AiRenderAdapter(Protocol):
    def render_scene(self, request: AiRenderRequest) -> AiRenderResult:
        pass


def parse_image_size(value: str | None) -> tuple[int, int] | None:
    """解析 "1024x1024" / "1280*720" 形式的输出尺寸;命名档位("2K"/"auto")与非法值返回 None。"""
    if not value:
        return None
    text = value.strip().lower().replace("*", "x").replace("×", "x")
    parts = [part.strip() for part in text.split("x")]
    if len(parts) != 2:
        return None
    try:
        width, height = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    if width <= 0 or height <= 0:
        return None
    return width, height


def control_canvas_for_image_size(value: str | None, long_edge: int = 1280) -> tuple[int, int]:
    """控制图画布尺寸:纵横比跟随输出 image_size、长边取 long_edge;无法解析回退方图。

    控制图与产出图比例不一致会导致模型按错误比例理解几何(方案 §2 问题 #4)。
    """
    parsed = parse_image_size(value)
    if parsed is None:
        return long_edge, long_edge
    width, height = parsed
    if width >= height:
        return long_edge, max(round(long_edge * height / width), 1)
    return max(round(long_edge * width / height), 1), long_edge
