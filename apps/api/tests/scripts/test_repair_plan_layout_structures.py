import copy
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.models import FloorPlanSnapshot, KujialeStructure, StructureSnapshot
from app.domains.floorplans.service import FloorPlanService
from app.domains.ops_plan_layouts.models import OpsPlanLayout
from app.domains.ops_plan_layouts.service import StructureHash, list_saved, read_for_snapshot
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.mock import MockKujialeAdapter
from scripts.repair_plan_layout_structures import repair_plan_layout_structures

PLAN = "kjl-sz-sunshine-a2"
START = datetime(2026, 10, 1, tzinfo=UTC)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine, autoflush=False) as session:
        yield session
    engine.dispose()


def _mesh(offset: int):
    mesh = MockKujialeAdapter().get_structure_mesh(PLAN).model_copy(deep=True)
    for room in mesh.roomInfoList:
        curves = room["roomContour"]["curves"]
        room["roomContour"]["curves"] = curves[offset:] + curves[:offset]
    return mesh


def _snapshot(db, name: str, mesh, day: int) -> StructureSnapshot:
    db.add(
        FloorPlanSnapshot(
            id=f"floor-{name}",
            source_plan_id=PLAN,
            city="深圳",
            community_name="阳光花园",
            name="A2",
            area_square_meters=Decimal("88.00"),
            room_summary="3室",
        )
    )
    snapshot = StructureSnapshot(
        id=f"snap-{name}",
        floor_plan_snapshot_id=f"floor-{name}",
        rooms=mesh.roomInfoList,
        walls=mesh.wallProfile,
        openings=mesh.holeInfoList,
        element_mesh_summary=mesh.elementMeshInfoList,
        created_at=START + timedelta(days=day),
    )
    db.add(snapshot)
    db.commit()
    return snapshot


def _layout(db, name: str, content_hash: str, day: int, count: int) -> None:
    item = {
        "categoryId": "sofa", "presetId": "sofa-1", "x": 1, "y": 1, "rotation": 0,
        "width": 1, "depth": 1, "height": 1, "locked": False, "origin": "auto",
    }
    db.add(
        OpsPlanLayout(
            id=name,
            kujiale_plan_id=PLAN,
            structure_content_hash=content_hash,
            payload={
                "schemaVersion": 1, "catalogVersion": "1", "generatorVersion": "1",
                "furniture": {f"item-{index}": item for index in range(count)},
            },
            version=3,
            updated_at=START + timedelta(days=day),
        )
    )
    db.commit()


def _stored_hash(snapshot) -> str:
    return StructureHash.from_structure_as_stored(snapshot).digest


def _state(db):
    db.expire_all()
    return {
        row.id: (row.structure_content_hash, copy.deepcopy(row.payload), row.version,
                 row.updated_at)
        for row in db.scalars(select(OpsPlanLayout))
    }


def _duplicate_rows(db):
    raw = [_snapshot(db, str(i), _mesh(i), i) for i in (1, 2, 3)]
    assert len({_stored_hash(item) for item in raw}) == 3
    _layout(db, "old", _stored_hash(raw[0]), 1, 2)
    _layout(db, "new", _stored_hash(raw[1]), 2, 3)
    KujialeCache(db).save_structure(PLAN, _mesh(3))
    db.commit()
    return raw


def test_dry_run_reports_duplicates_without_writing(db) -> None:
    _duplicate_rows(db)
    before = _state(db)
    report = repair_plan_layout_structures(db)
    db.commit()
    assert (report["duplicate_plan_count"], report["repair_count"]) == (1, 1)
    assert _state(db) == before


def test_latest_layout_matches_and_every_row_is_kept(db) -> None:
    _duplicate_rows(db)
    before = _state(db)
    repair_plan_layout_structures(db, apply=True)
    db.commit()

    after = _state(db)
    assert after["old"] == before["old"]
    assert after["new"][1:] == before["new"][1:]
    assert list_saved(db).total == 2

    service = FloorPlanService(db, MockKujialeAdapter(), KujialeCache(db))
    opened = service.create_snapshots(PLAN).structure_snapshot
    # 当前快照和迁移前的旧快照都命中最近更新的布局。
    for snapshot_id in (opened.id, "snap-1", "snap-2", "snap-3"):
        assert len(read_for_snapshot(db, snapshot_id).seed.furniture) == 3

    again = repair_plan_layout_structures(db, apply=True)
    db.commit()
    assert (again["repair_count"], again["unchanged_count"]) == (0, 1)
    assert _state(db) == after


def test_changed_structure_returns_to_the_layout_source(db) -> None:
    source = _snapshot(db, "source", _mesh(1), 1)
    _layout(db, "layout", _stored_hash(source), 1, 2)
    changed = _mesh(2)
    changed.elementMeshInfoList = [*changed.elementMeshInfoList, {"id": "new-element"}]
    _snapshot(db, "changed", changed, 2)
    KujialeCache(db).save_structure(PLAN, changed)
    db.commit()

    repair_plan_layout_structures(db, apply=True)
    db.commit()
    service = FloorPlanService(db, MockKujialeAdapter(), KujialeCache(db))
    opened = service.create_snapshots(PLAN).structure_snapshot
    assert len(read_for_snapshot(db, opened.id).seed.furniture) == 2


def test_unmigrated_layout_still_matches_its_own_snapshot(db) -> None:
    raw = _duplicate_rows(db)
    assert len(read_for_snapshot(db, raw[0].id).seed.furniture) == 2
    assert len(read_for_snapshot(db, raw[1].id).seed.furniture) == 3


@pytest.mark.parametrize("case", ["snapshot_not_found", "snapshot_invalid", "hash_in_use"])
def test_uncertain_plan_is_skipped(db, case: str) -> None:
    mesh = _mesh(1)
    if case == "snapshot_invalid":
        mesh.wallProfile = []
    source = _snapshot(db, "source", mesh, 1)
    content_hash = "0" * 16 if case == "snapshot_not_found" else _stored_hash(source)
    _layout(db, "layout", content_hash, 2, 2)
    if case == "hash_in_use":
        _layout(db, "older", StructureHash.from_structure(source).digest, 1, 1)
    before = _state(db)

    report = repair_plan_layout_structures(db, apply=True)
    db.commit()
    assert report["plans"][0]["status"] == "skipped"
    assert report["plans"][0]["reason"] == case
    assert _state(db) == before
    assert db.scalar(select(func.count()).select_from(KujialeStructure)) == 0
