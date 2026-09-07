"""SceneCompiler preview/render 契约与确定性编译。

保持公共导出懒加载，避免 rendering 的纯布局模块引入独立空间上下文时触发
``scene_compiler -> assets -> furniture_layout`` 的循环导入。
"""

from typing import Any

__all__ = [
    "ARTIFACT_KIND_PREVIEW",
    "COMPILER_VERSION",
    "CompileResult",
    "PreviewManifestV1",
    "compile_preview_scene",
]


def __getattr__(name: str) -> Any:
    if name in {"CompileResult", "compile_preview_scene"}:
        from app.domains.scene_compiler.compiler import CompileResult, compile_preview_scene

        return {
            "CompileResult": CompileResult,
            "compile_preview_scene": compile_preview_scene,
        }[name]
    if name in {"ARTIFACT_KIND_PREVIEW", "COMPILER_VERSION", "PreviewManifestV1"}:
        from app.domains.scene_compiler.schemas import (
            ARTIFACT_KIND_PREVIEW,
            COMPILER_VERSION,
            PreviewManifestV1,
        )

        return {
            "ARTIFACT_KIND_PREVIEW": ARTIFACT_KIND_PREVIEW,
            "COMPILER_VERSION": COMPILER_VERSION,
            "PreviewManifestV1": PreviewManifestV1,
        }[name]
    raise AttributeError(name)
