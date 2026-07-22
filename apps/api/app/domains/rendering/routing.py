"""ROLLOUT-001 正式渲染链路的冻结契约与 PBR 回退边界。

本模块不负责选择 asset 或调度 worker；它只给创建任务和 worker 提供同一份、可测试
的路由与回退判定。``render_pipeline`` 会在下一步骤写入 RenderJob，运行时租户配置
只能决定新任务的默认值。
"""

from __future__ import annotations

from enum import StrEnum

from app.core.config import Settings


class RenderPipelineRoute(StrEnum):
    AI = "ai"
    PBR = "pbr"


class RenderPipelineUnavailableError(ValueError):
    """运营选择 PBR，但部署级 PBR 能力未开启。"""


# 仅允许“PBR 专有且不会破坏场景所有权/输入完整性”的错误回退旧 AI。
# 未知错误默认不可恢复，避免把 fencing、哈希或并发问题静默变成另一条结果链。
PBR_RECOVERABLE_FAILURE_CODES = frozenset(
    {
        "pre_render_gate_failed",
        "pre_report_write_failed",
        "storage_write_failed",
        "storage_signed_url_failed",
        "artifact_write_failed",
        "renderer_failed",
        "timeout",
        "cancelled",
        "engine_crash",
        "output_invalid",
        "residual_process",
        "license_blocked",
        "unsupported",
        "output_too_large",
        "quality_gate_error",
        "quality_gate_failed",
        "quality_report_write_failed",
        "pbr_pipeline_disabled",
    }
)


def resolve_new_job_render_pipeline(settings: Settings) -> RenderPipelineRoute:
    """返回新任务应冻结的正式链路，并验证部署级安全门。"""

    route = RenderPipelineRoute(settings.render_pipeline)
    if route is RenderPipelineRoute.PBR and not settings.pbr_base_pipeline_enabled:
        raise RenderPipelineUnavailableError(
            "render_pipeline=pbr requires pbr_base_pipeline_enabled=true"
        )
    return route


def is_recoverable_pbr_failure(code: str) -> bool:
    """只有显式白名单内的 PBR 专有故障允许回退一次旧 AI。"""

    return code in PBR_RECOVERABLE_FAILURE_CODES
