"""SceneSpec 领域（Scene-first 渲染架构）。

SCENE-001：契约、Builder、canonical hash、校验。
SCENE-002：SceneSpecSnapshot 持久化与 RenderScene 冻结绑定。
AI-RENDER-620 R2：新任务使用 V2 冻结完整输入配方，V1 保持历史回放。
"""

from app.domains.scenes.builder import SceneSpecBuildInput, build_scene_spec
from app.domains.scenes.builder_v2 import build_scene_spec_v2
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
from app.domains.scenes.schemas_v2 import CanonicalOpeningV2, SceneSpecV2
from app.domains.scenes.service import (
    SceneSpecSnapshotNotFoundError,
    SceneSpecSnapshotService,
)
from app.domains.scenes.validation import SceneSpecValidationError, validate_scene_spec

__all__ = [
    "CLIENT_SCENE_SPEC_FREEZE_CODES",
    "CanonicalError",
    "CanonicalOpeningV2",
    "SceneSpecBuildInput",
    "SceneSpecFreezeError",
    "SceneSpecSnapshotNotFoundError",
    "SceneSpecSnapshotService",
    "SceneSpecV1",
    "SceneSpecV2",
    "SceneSpecValidationError",
    "build_scene_spec",
    "build_scene_spec_v2",
    "canonical_json",
    "content_hash",
    "freeze_job_scenes",
    "validate_scene_spec",
    "with_content_hash",
]
