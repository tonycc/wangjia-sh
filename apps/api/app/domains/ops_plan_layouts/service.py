"""按结构内容读写运营布局种子。快照 UUID 只在这里换成内容键。"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Self
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import StructureSnapshot
from app.domains.ops_plan_layouts.models import OpsPlanLayout
from app.domains.ops_plan_layouts.schemas import PlanLayoutSeed
from app.domains.rendering.layout_model import layout_structure_hash
from app.domains.rendering.structure_validation import structure_snapshot_source


class PlanLayoutSnapshotNotFound(LookupError):
    pass


class PlanLayoutVersionConflict(Exception):
    pass


class PlanLayoutSeedCorrupt(Exception):
    pass


class StructureHash:
    """16 位结构摘要。调用方不能传入自己算的字符串。"""

    __slots__ = ("_digest",)

    def __new__(cls, *_args: object, **_kwargs: object) -> Self:
        raise TypeError("StructureHash 只能由结构快照内容构造")

    @classmethod
    def from_structure(cls, structure: object) -> Self:
        instance = object.__new__(cls)
        instance._digest = layout_structure_hash(structure_snapshot_source(structure))
        return instance

    @property
    def digest(self) -> str:
        return self._digest

    def __eq__(self, other: object) -> bool:
        return isinstance(other, StructureHash) and self._digest == other._digest

    def __hash__(self) -> int:
        return hash(self._digest)


@dataclass(frozen=True, slots=True)
class SeedHit:
    seed: PlanLayoutSeed
    version: int


def read_for_snapshot(db: Session, structure_snapshot_id: str) -> SeedHit | None:
    plan_id, content_hash = _content_key(db, structure_snapshot_id)
    row = _load_row(db, plan_id, content_hash)
    if row is None:
        return None
    try:
        seed = PlanLayoutSeed.model_validate(row.payload)
    except ValidationError as error:
        raise PlanLayoutSeedCorrupt(structure_snapshot_id) from error
    return SeedHit(seed=seed, version=row.version)


def write_for_snapshot(
    db: Session,
    structure_snapshot_id: str,
    seed: PlanLayoutSeed,
    expected_version: int | None,
    actor_id: str,
) -> int | None:
    plan_id, content_hash = _content_key(db, structure_snapshot_id)
    row = _load_row(db, plan_id, content_hash)
    if not seed.furniture:
        return _delete_empty(db, row, expected_version)
    if row is None:
        if expected_version is not None:
            raise PlanLayoutVersionConflict
        return _insert(db, plan_id, content_hash, seed, actor_id)
    if expected_version is None or row.version != expected_version:
        raise PlanLayoutVersionConflict
    if _same_seed(row.payload, seed):
        return row.version
    next_version = expected_version + 1
    result = db.execute(
        update(OpsPlanLayout)
        .where(
            OpsPlanLayout.id == row.id,
            OpsPlanLayout.version == expected_version,
        )
        .values(
            payload=seed.model_dump(mode="json"),
            version=next_version,
            updated_by=actor_id,
            updated_at=datetime.now(UTC),
        )
    )
    if result.rowcount != 1:
        raise PlanLayoutVersionConflict
    return next_version


def _content_key(db: Session, structure_snapshot_id: str) -> tuple[str, StructureHash]:
    structure = db.get(StructureSnapshot, structure_snapshot_id)
    if structure is None or structure.floor_plan_snapshot is None:
        raise PlanLayoutSnapshotNotFound
    return structure.floor_plan_snapshot.source_plan_id, StructureHash.from_structure(structure)


def _load_row(db: Session, plan_id: str, content_hash: StructureHash) -> OpsPlanLayout | None:
    statement = select(OpsPlanLayout).where(
        OpsPlanLayout.kujiale_plan_id == plan_id,
        OpsPlanLayout.structure_content_hash == content_hash.digest,
    )
    if db.get_bind().dialect.name == "postgresql":
        statement = statement.with_for_update()
    return db.scalar(statement)


def _delete_empty(
    db: Session,
    row: OpsPlanLayout | None,
    expected_version: int | None,
) -> None:
    # 空家具与缺行同义：没有运营偏好，所以写入就是删行。
    if row is None:
        if expected_version is None:
            return None
        raise PlanLayoutVersionConflict
    if expected_version is None or row.version != expected_version:
        raise PlanLayoutVersionConflict
    result = db.execute(
        delete(OpsPlanLayout).where(
            OpsPlanLayout.id == row.id,
            OpsPlanLayout.version == expected_version,
        )
    )
    if result.rowcount != 1:
        raise PlanLayoutVersionConflict
    return None


def _insert(
    db: Session,
    plan_id: str,
    content_hash: StructureHash,
    seed: PlanLayoutSeed,
    actor_id: str,
) -> int:
    row = OpsPlanLayout(
        id=str(uuid4()),
        kujiale_plan_id=plan_id,
        structure_content_hash=content_hash.digest,
        payload=seed.model_dump(mode="json"),
        version=1,
        updated_by=actor_id,
    )
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError as error:
        raise PlanLayoutVersionConflict from error
    return 1


def _same_seed(stored: object, seed: PlanLayoutSeed) -> bool:
    # 相同内容的重试停在当前版本，避免重复请求把 CAS 版本推高。
    try:
        current = PlanLayoutSeed.model_validate(stored)
    except ValidationError:
        return False
    return _canonical(current) == _canonical(seed)


def _canonical(seed: PlanLayoutSeed) -> str:
    return json.dumps(
        seed.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
