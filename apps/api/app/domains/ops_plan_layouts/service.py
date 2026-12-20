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

from app.db.models import FloorPlanSnapshot, KujialeCommunity, KujialeFloorplan, StructureSnapshot
from app.domains.floorplans.openings import canonical_openings
from app.domains.floorplans.room_contours import canonical_room_contours
from app.domains.ops_plan_layouts.models import OpsPlanLayout
from app.domains.ops_plan_layouts.schemas import (
    OpsPlanLayoutListItem,
    OpsPlanLayoutListResponse,
    PlanLayoutSeed,
)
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
        """轮廓起点或门窗格式不同、但几何相同的快照得到同一摘要。"""
        source = structure_snapshot_source(structure)
        source["roomInfoList"] = canonical_room_contours(source["roomInfoList"])
        source["holeInfoList"] = canonical_openings(source["holeInfoList"])
        return cls._of(source)

    @classmethod
    def from_structure_as_stored(cls, structure: object) -> Self:
        """按快照原始顺序计算，仅用于匹配统一格式之前保存的布局。"""
        return cls._of(structure_snapshot_source(structure))

    @classmethod
    def _of(cls, source: dict) -> Self:
        instance = object.__new__(cls)
        instance._digest = layout_structure_hash(source)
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


def list_saved(
    db: Session,
    *,
    keyword: str | None = None,
    start: int = 0,
    num: int = 20,
) -> OpsPlanLayoutListResponse:
    """已保存运营布局列表；关键词匹配小区/户型名/城市（依赖同 plan 最近快照展示字段）。"""
    start = max(0, start)
    num = min(max(1, num), 100)
    rows = list(
        db.scalars(select(OpsPlanLayout).order_by(OpsPlanLayout.updated_at.desc())).all()
    )
    plan_ids = {row.kujiale_plan_id for row in rows}
    snapshots = _latest_floor_plans(db, plan_ids)
    cached_plans = _kujiale_floorplans(db, plan_ids)
    community_names = _kujiale_community_names(
        db,
        {item.community_id for item in cached_plans.values() if item.community_id},
    )
    needle = (keyword or "").strip().lower()
    items: list[OpsPlanLayoutListItem] = []
    for row in rows:
        snap = snapshots.get(row.kujiale_plan_id)
        cached = cached_plans.get(row.kujiale_plan_id)
        snap_city = snap.city if snap and snap.city else None
        cached_city = cached.city if cached and cached.city else None
        city = snap_city or cached_city or ""
        snap_community = snap.community_name if snap and snap.community_name else ""
        cached_community = (
            community_names.get(cached.community_id)
            if cached and cached.community_id
            else ""
        )
        community = snap_community or cached_community or ""
        snap_name = snap.name if snap and snap.name else None
        cached_name = cached.name if cached else None
        name = snap_name or cached_name or row.kujiale_plan_id
        if snap:
            area = float(snap.area_square_meters)
        elif cached:
            area = float(cached.area_square_meters)
        else:
            area = 0.0
        snap_rooms = snap.room_summary if snap and snap.room_summary else ""
        room_summary = snap_rooms or (cached.room_summary if cached else "")
        thumbnail = cached.thumbnail_url if cached else None
        haystack = f"{city}{community}{name}{row.kujiale_plan_id}".lower()
        if needle and needle not in haystack:
            continue
        furniture = row.payload.get("furniture") if isinstance(row.payload, dict) else None
        furniture_count = len(furniture) if isinstance(furniture, dict) else 0
        updated = row.updated_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
        items.append(
            OpsPlanLayoutListItem(
                layout_id=row.id,
                plan_id=row.kujiale_plan_id,
                city=city,
                community_name=community,
                name=name,
                area_square_meters=area,
                room_summary=room_summary,
                thumbnail_url=thumbnail,
                version=row.version,
                furniture_count=furniture_count,
                updated_at=updated,
            )
        )
    total = len(items)
    return OpsPlanLayoutListResponse(
        total=total,
        start=start,
        num=num,
        items=items[start : start + num],
    )


def _latest_floor_plans(
    db: Session,
    plan_ids: set[str],
) -> dict[str, FloorPlanSnapshot]:
    if not plan_ids:
        return {}
    # 每个户型取最近一次快照作展示；打开时仍按内容哈希命中种子。
    statement = (
        select(FloorPlanSnapshot)
        .where(FloorPlanSnapshot.source_plan_id.in_(plan_ids))
        .order_by(FloorPlanSnapshot.updated_at.desc())
    )
    latest: dict[str, FloorPlanSnapshot] = {}
    for snap in db.scalars(statement):
        if snap.source_plan_id not in latest:
            latest[snap.source_plan_id] = snap
    return latest


def _kujiale_floorplans(db: Session, plan_ids: set[str]) -> dict[str, KujialeFloorplan]:
    if not plan_ids:
        return {}
    rows = db.scalars(select(KujialeFloorplan).where(KujialeFloorplan.plan_id.in_(plan_ids))).all()
    return {row.plan_id: row for row in rows}


def _kujiale_community_names(db: Session, community_ids: set[str]) -> dict[str, str]:
    if not community_ids:
        return {}
    rows = db.scalars(
        select(KujialeCommunity).where(KujialeCommunity.community_id.in_(community_ids))
    ).all()
    return {row.community_id: row.name for row in rows if row.name}


def delete_by_id(db: Session, layout_id: str, expected_version: int) -> None:
    row = db.get(OpsPlanLayout, layout_id)
    if row is None:
        raise PlanLayoutSnapshotNotFound(layout_id)
    if row.version != expected_version:
        raise PlanLayoutVersionConflict
    result = db.execute(
        delete(OpsPlanLayout).where(
            OpsPlanLayout.id == layout_id,
            OpsPlanLayout.version == expected_version,
        )
    )
    if result.rowcount != 1:
        raise PlanLayoutVersionConflict


def read_for_snapshot(db: Session, structure_snapshot_id: str) -> SeedHit | None:
    plan_id, content_hash, stored_hash = _content_key(db, structure_snapshot_id)
    row = _load_row(db, plan_id, content_hash, stored_hash)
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
    plan_id, content_hash, stored_hash = _content_key(db, structure_snapshot_id)
    row = _load_row(db, plan_id, content_hash, stored_hash)
    if not seed.furniture and not seed.rooms and seed.structure is None:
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
            payload=seed.model_dump(mode="json", exclude_none=True),
            version=next_version,
            updated_by=actor_id,
            updated_at=datetime.now(UTC),
        )
    )
    if result.rowcount != 1:
        raise PlanLayoutVersionConflict
    return next_version


def _content_key(
    db: Session, structure_snapshot_id: str
) -> tuple[str, StructureHash, StructureHash]:
    structure = db.get(StructureSnapshot, structure_snapshot_id)
    if structure is None or structure.floor_plan_snapshot is None:
        raise PlanLayoutSnapshotNotFound
    return (
        structure.floor_plan_snapshot.source_plan_id,
        StructureHash.from_structure(structure),
        StructureHash.from_structure_as_stored(structure),
    )


def _load_row(
    db: Session,
    plan_id: str,
    content_hash: StructureHash,
    stored_hash: StructureHash,
) -> OpsPlanLayout | None:
    # 尚未校正的布局仍按原哈希命中。两种哈希必须在同一条语句里查：校正提交时，
    # 等锁的请求会按改后的哈希重新判断；分两次查会漏掉正在校正的布局。
    statement = (
        select(OpsPlanLayout)
        .where(
            OpsPlanLayout.kujiale_plan_id == plan_id,
            OpsPlanLayout.structure_content_hash.in_({content_hash.digest, stored_hash.digest}),
        )
        .order_by(OpsPlanLayout.updated_at.desc(), OpsPlanLayout.id.desc())
    )
    if db.get_bind().dialect.name == "postgresql":
        statement = statement.with_for_update()
    return db.scalars(statement).first()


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
        payload=seed.model_dump(mode="json", exclude_none=True),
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
        seed.model_dump(mode="json", exclude_none=True),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
