"""SceneSpecSnapshot 插入式持久化与按租户读取（SCENE-002）。"""

from __future__ import annotations

import json
from uuid import uuid4

from sqlalchemy.orm import Session

from app.db import models as db_models
from app.domains.scenes.canonical import canonical_json, content_hash
from app.domains.scenes.schemas_v2 import SCHEMA_VERSION_V2, SceneSpecV2
from app.domains.scenes.validation import SceneSpecValidationError, validate_scene_spec


class SceneSpecSnapshotNotFoundError(Exception):
    def __init__(self, snapshot_id: str) -> None:
        self.snapshot_id = snapshot_id
        super().__init__(f"scene_spec_snapshot not found: {snapshot_id}")


class SceneSpecSnapshotService:
    """insert-only 快照服务：无 update/delete。"""

    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def create(
        self,
        *,
        tenant_id: str,
        spec: SceneSpecV2,
    ) -> db_models.SceneSpecSnapshot:
        if not tenant_id:
            raise SceneSpecValidationError("missing_tenant_id", "tenant_id empty")
        if not isinstance(spec, SceneSpecV2):
            raise SceneSpecValidationError(
                "unsupported_schema_version",
                "only SceneSpec V2 can be persisted",
            )
        validate_scene_spec(spec)
        if not spec.metadata.content_hash:
            raise SceneSpecValidationError(
                "missing_content_hash", "spec.metadata.content_hash required before persist"
            )
        target = next((room for room in spec.structure.rooms if room.is_target), None)
        if target is None:
            raise SceneSpecValidationError("invalid_target_room", "no target room in spec")

        stored_json = canonical_json(spec)
        # 落库文本不得含 content_hash；读取时再注入
        payload = json.loads(stored_json)
        if "content_hash" in (payload.get("metadata") or {}):
            raise SceneSpecValidationError(
                "canonical_contains_content_hash",
                "canonical_json must not embed content_hash",
            )
        expected_hash = content_hash(spec)
        if spec.metadata.content_hash != expected_hash:
            raise SceneSpecValidationError(
                "content_hash_mismatch",
                f"provided={spec.metadata.content_hash!r} expected={expected_hash!r}",
            )

        row = db_models.SceneSpecSnapshot(
            id=str(uuid4()),
            tenant_id=tenant_id,
            structure_snapshot_id=spec.metadata.structure_snapshot_id,
            target_room_id=target.id,
            schema_version=int(spec.metadata.schema_version),
            canonical_rules_version=spec.metadata.canonical_rules_version,
            content_hash=spec.metadata.content_hash,
            canonical_json=stored_json,
            revision=int(spec.metadata.layout_revision),
        )
        self.db_session.add(row)
        self.db_session.flush()
        return row

    def get(
        self,
        *,
        tenant_id: str,
        snapshot_id: str,
    ) -> db_models.SceneSpecSnapshot:
        row = self.db_session.get(db_models.SceneSpecSnapshot, snapshot_id)
        if row is None or row.tenant_id != tenant_id:
            raise SceneSpecSnapshotNotFoundError(snapshot_id)
        return row

    def load_spec(
        self,
        *,
        tenant_id: str,
        snapshot_id: str,
    ) -> SceneSpecV2:
        row = self.get(tenant_id=tenant_id, snapshot_id=snapshot_id)
        try:
            data = json.loads(row.canonical_json)
        except json.JSONDecodeError as exc:
            raise SceneSpecValidationError(
                "corrupt_canonical_json",
                f"snapshot {snapshot_id}: invalid JSON",
            ) from exc
        metadata = dict(data.get("metadata") or {})
        metadata["content_hash"] = row.content_hash
        data["metadata"] = metadata
        if row.schema_version != SCHEMA_VERSION_V2:
            raise SceneSpecValidationError(
                "unsupported_schema_version",
                f"snapshot {snapshot_id}: schema_version={row.schema_version}",
            )
        spec = SceneSpecV2.model_validate(data)
        validate_scene_spec(spec)
        if (
            spec.metadata.structure_snapshot_id != row.structure_snapshot_id
            or spec.metadata.layout_revision != row.revision
            or spec.metadata.schema_version != row.schema_version
            or spec.metadata.canonical_rules_version != row.canonical_rules_version
        ):
            raise SceneSpecValidationError(
                "snapshot_metadata_mismatch",
                f"snapshot {snapshot_id} row metadata diverges from canonical payload",
            )
        target = next(room for room in spec.structure.rooms if room.is_target)
        if target.id != row.target_room_id:
            raise SceneSpecValidationError(
                "snapshot_target_mismatch",
                f"snapshot {snapshot_id} target_room_id mismatch",
            )
        return spec
