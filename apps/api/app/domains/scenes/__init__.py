"""SceneSpec 领域（Scene-first 渲染架构）。

SCENE-001：契约、Builder、canonical hash、校验。
SCENE-002：SceneSpecSnapshot 持久化与 RenderScene 冻结绑定（旁路，不改 AI 主链）。
"""

from app.domains.scenes.builder import SceneSpecBuildInput, build_scene_spec
from app.domains.scenes.canonical import (
    CanonicalError,
    canonical_json,
    content_hash,
    with_content_hash,
)
from app.domains.scenes.freezing import (
    CLIENT_SCENE_SPEC_FREEZE_CODES,
    SceneSpecFreezeError,
    freeze_job_scenes,
)
from app.domains.scenes.schemas import SceneSpecV1
from app.domains.scenes.service import (
    SceneSpecSnapshotNotFoundError,
    SceneSpecSnapshotService,
)
from app.domains.scenes.validation import SceneSpecValidationError, validate_scene_spec

__all__ = [
    "CLIENT_SCENE_SPEC_FREEZE_CODES",
    "CanonicalError",
    "SceneSpecBuildInput",
    "SceneSpecFreezeError",
    "SceneSpecSnapshotNotFoundError",
    "SceneSpecSnapshotService",
    "SceneSpecV1",
    "SceneSpecValidationError",
    "build_scene_spec",
    "canonical_json",
    "content_hash",
    "freeze_job_scenes",
    "validate_scene_spec",
    "with_content_hash",
]
