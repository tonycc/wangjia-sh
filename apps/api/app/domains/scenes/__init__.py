"""当前 SceneSpec V2 领域公开接口。"""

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
    "SceneSpecFreezeError",
    "SceneSpecSnapshotNotFoundError",
    "SceneSpecSnapshotService",
    "SceneSpecV2",
    "SceneSpecValidationError",
    "build_scene_spec_v2",
    "canonical_json",
    "content_hash",
    "freeze_job_scenes",
    "validate_scene_spec",
    "with_content_hash",
]
