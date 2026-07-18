"""SceneSpec 领域（Scene-first 渲染架构）。

SCENE-001：仅提供 SceneSpecV1 契约、纯函数 Builder、canonical hash 与校验。
不持久化、不改正式渲染主链。
"""

from app.domains.scenes.builder import SceneSpecBuildInput, build_scene_spec
from app.domains.scenes.canonical import (
    CanonicalError,
    canonical_json,
    content_hash,
    with_content_hash,
)
from app.domains.scenes.schemas import SceneSpecV1
from app.domains.scenes.validation import SceneSpecValidationError, validate_scene_spec

__all__ = [
    "CanonicalError",
    "SceneSpecBuildInput",
    "SceneSpecV1",
    "SceneSpecValidationError",
    "build_scene_spec",
    "canonical_json",
    "content_hash",
    "validate_scene_spec",
    "with_content_hash",
]
