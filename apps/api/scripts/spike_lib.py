"""阶段 0 spike 共用库:构造多图渲染请求、落盘证据、复用 eval_lib 夹具链。

只做"夹具 → 控制图 → AiRenderRequest"的组装与结果记录;真实调用在 run_spike.py。
"""

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.integrations.ai_render.base import (
    AiRenderAdapter,
    AiRenderControlMap,
    AiRenderRequest,
    AiRenderResult,
)


@dataclass
class SpikeCaseResult:
    case: str
    ok: bool
    latency_ms: float
    http_status: int | None = None
    width: int | None = None
    height: int | None = None
    seed: int | None = None
    usage: dict[str, Any] | None = None
    error: str | None = None
    notes: list[str] = field(default_factory=list)


class SpikeControlStorage:
    """把生成的控制图写到本地目录,返回 file:// 形式的伪 URL 供适配器下载。

    spike 期间适配器 _download 走 validate_public_https_url,只接受公网 https。
    故 spike 用真实调用时,控制图需先传对象存储取预签名 URL;本地 dry-run 用
    fake 渲染器,不消费 URL。这里只负责把 PNG 落盘供人工核对。
    """

    def __init__(self, out_dir: Path) -> None:
        self.out_dir = out_dir
        self.out_dir.mkdir(parents=True, exist_ok=True)

    def put(self, name: str, png_bytes: bytes) -> Path:
        path = self.out_dir / name
        path.write_bytes(png_bytes)
        return path


def build_control_maps(urls: dict[str, str]) -> list[AiRenderControlMap]:
    """按固定顺序组装三图控制包:whitebox → semantic → style_ref(顺序即图1/2/3)。"""
    order = ("whitebox", "semantic", "style_ref")
    maps: list[AiRenderControlMap] = []
    for role in order:
        url = urls.get(role)
        if not url:
            continue
        maps.append(
            AiRenderControlMap(
                name=role,
                url=url,
                content_type="image/png",
                size_bytes=0,
                role=role,
            )
        )
    return maps


def build_primary_prompt(room_label: str, style_label: str) -> str:
    return (
        f"根据图1的白模结构、图2的语义分区、图3的{style_label}风格参考,"
        f"生成一张真实感{room_label}效果图。"
        "严格保持图1的墙体、门窗位置、相机视角和家具摆放;"
        "不改变房间类型,不新增或删除门窗,不移动家具。"
        "画面照片级真实,材质、光照自然,无文字、无水印、无人物。"
    )


def run_case(
    adapter: AiRenderAdapter,
    case: str,
    request: AiRenderRequest,
    out_dir: Path,
    notes: list[str] | None = None,
) -> SpikeCaseResult:
    started = time.perf_counter()
    try:
        result: AiRenderResult = adapter.render_scene(request)
    except Exception as error:  # noqa: BLE001 - spike 需记录任意失败形态
        latency_ms = (time.perf_counter() - started) * 1000
        return SpikeCaseResult(
            case=case,
            ok=False,
            latency_ms=round(latency_ms, 1),
            error=f"{error.__class__.__name__}: {error}",
            notes=notes or [],
        )
    latency_ms = (time.perf_counter() - started) * 1000
    if result.image_bytes:
        (out_dir / f"{case}.png").write_bytes(result.image_bytes)
    return SpikeCaseResult(
        case=case,
        ok=True,
        latency_ms=round(latency_ms, 1),
        width=result.width,
        height=result.height,
        seed=result.seed,
        usage=result.usage_json,
        notes=notes or [],
    )
