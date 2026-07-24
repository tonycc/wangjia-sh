"""渲染尺寸契约对象(阶段 A / Task A2,设计 §6.3「分辨率与重采样契约」)。

为什么需要三尺寸分离:现状(base.py 的 ``control_canvas_for_image_size`` + 适配器
``size`` 字符串)只表达"控制图长边 1280、比例跟随输出"这一件事,把三个不同含义的
尺寸混为一个值——

- ``logical_viewport``:相机投影与所有确定性控制图(线稿/深度/语义)共用的逻辑画布,
  决定几何与构图,必须与最终输出同宽高比,否则模型按错误比例理解空间;
- ``provider_input``:实际发给供应商的控制图像素尺寸,受供应商像素预算与对齐
  (16 的倍数)约束,可能与 logical_viewport 不同;
- ``requested_output``:请求供应商返回的目标尺寸,是计费与交付的契约。

只传"宽高比"而不冻结这三个像素值,重采样规则就无处挂载,排障时也无法回放"当时
到底按什么尺寸发的"。因此每个渲染任务必须显式冻结三尺寸 + ``resize_policy_version``
(重采样规则演进时旧任务仍可解释)。

为何独立成模块:它被 camera 投影、控制图构建、pipeline 装配、落库留痕多方消费,
放进任何一方都会形成循环依赖;且本身是纯值对象 + 纯函数,无 I/O、不读库、不接
供应商(YAGNI:旋转/裁切矩阵不在本契约范围,接线到 pipeline 属后续 Task)。
"""

from dataclasses import dataclass

from app.integrations.ai_render.base import parse_image_size

# 重采样规则版本:对齐规则、缩放顺序、回退策略演进时递增,旧任务凭此字段回放。
# v1 规则:logical_viewport 长边 = long_edge 且比例跟随 requested_output;
# provider_input 首版 == logical_viewport(同预算内),宽高对齐到 16 的倍数。
RESIZE_POLICY_V1 = "resize-policy-v1"

# 命名档位 → 方图边长(供应商像素预算的速记)。
_NAMED_TIER_SQUARE_EDGE: dict[str, int] = {
    "1k": 1024,
    "2k": 2048,
    "4k": 4096,
}

# 供应商对齐要求:控制图宽高必须是 16 的倍数。
_PROVIDER_ALIGNMENT = 16


@dataclass(frozen=True)
class SizeContract:
    """一次渲染任务冻结的三尺寸 + 重采样策略版本(不可变值对象)。"""

    logical_viewport: tuple[int, int]  # 相机投影与所有确定性控制图用的逻辑画布
    provider_input: tuple[int, int]  # 发给供应商的控制图尺寸
    requested_output: tuple[int, int]  # 请求供应商返回的目标尺寸
    resize_policy_version: str  # 重采样规则版本

    @property
    def aspect_ratio(self) -> float:
        """requested_output 的宽/高。"""
        width, height = self.requested_output
        return width / height

    def to_dict(self) -> dict[str, object]:
        """序列化为可落库/留痕的 plain dict。"""
        return {
            "logical_viewport": list(self.logical_viewport),
            "provider_input": list(self.provider_input),
            "requested_output": list(self.requested_output),
            "resize_policy_version": self.resize_policy_version,
        }


def _resolve_requested_output(value: str | None, long_edge: int) -> tuple[int, int]:
    """requested_output:优先显式宽高,其次命名档位方图,最后回退 (long_edge, long_edge)。"""
    parsed = parse_image_size(value)
    if parsed is not None:
        return parsed
    if value:
        edge = _NAMED_TIER_SQUARE_EDGE.get(value.strip().lower())
        if edge is not None:
            return edge, edge
    return long_edge, long_edge


def _align_to(value: int, multiple: int = _PROVIDER_ALIGNMENT) -> int:
    """向下对齐到 multiple 的倍数,且不低于 multiple 本身。"""
    return max(round(value / multiple) * multiple, multiple)


def _scale_to_long_edge(size: tuple[int, int], long_edge: int) -> tuple[int, int]:
    """与 base.control_canvas_for_image_size 同语义:比例不变,长边取 long_edge。

    额外把两边对齐到 16 的倍数(供应商对齐要求写进 resize-policy-v1)。
    """
    width, height = size
    if width >= height:
        canvas = (long_edge, max(round(long_edge * height / width), 1))
    else:
        canvas = (max(round(long_edge * width / height), 1), long_edge)
    return _align_to(canvas[0]), _align_to(canvas[1])


def build_size_contract(image_size: str | None, long_edge: int = 1280) -> SizeContract:
    """从 image_size 规格("2048*2048" / "1024x1024" / "2K" / "auto" …)构建尺寸契约。

    - requested_output:可解析出具体宽高则用之;"1K"/"2K"/"4K" → 对应方图;
      "auto"/非法/缺省 → 回退 (long_edge, long_edge)。
    - logical_viewport:与 requested_output 同宽高比、长边取 long_edge,
      两边对齐到 16 的倍数。
    - provider_input:首版 == logical_viewport(同像素预算内,已满足 16 对齐)。
    """
    requested_output = _resolve_requested_output(image_size, long_edge)
    logical_viewport = _scale_to_long_edge(requested_output, long_edge)
    provider_input = logical_viewport
    return SizeContract(
        logical_viewport=logical_viewport,
        provider_input=provider_input,
        requested_output=requested_output,
        resize_policy_version=RESIZE_POLICY_V1,
    )
