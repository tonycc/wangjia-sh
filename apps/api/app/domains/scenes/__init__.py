"""当前 SceneSpec V2 领域公开接口。"""

from app.domains.scenes.canonical import (
    CanonicalError,
    canonical_json,
    content_hash,
    with_content_hash,
)
from app.domains.scenes.schemas_v2 import CanonicalOpeningV2, SceneSpecV2
from app.domains.scenes.service import (
    SceneSpecSnapshotNotFoundError,
    SceneSpecSnapshotService,
)
from app.domains.scenes.validation import SceneSpecValidationError, validate_scene_spec

__all__ = [
    "CanonicalError",
    "CanonicalOpeningV2",
    "SceneSpecSnapshotNotFoundError",
    "SceneSpecSnapshotService",
    "SceneSpecV2",
    "SceneSpecValidationError",
    "canonical_json",
    "content_hash",
    "validate_scene_spec",
    "with_content_hash",
]
