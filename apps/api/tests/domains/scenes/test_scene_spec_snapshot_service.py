"""SceneSpecSnapshotService：持久化、hash 重验、租户隔离与不可变语义。"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as db_models
from app.db.base import Base
from app.domains.scenes.builder import SceneSpecBuildInput, build_scene_spec
from app.domains.scenes.builder_v2 import build_scene_spec_v2
from app.domains.scenes.canonical import canonical_json
from app.domains.scenes.service import (
    SceneSpecSnapshotNotFoundError,
    SceneSpecSnapshotService,
)
from app.domains.scenes.validation import SceneSpecValidationError
from tests.domains.scenes.conftest import (
    current_v2_contract,
    current_v2_input,
    rect_room,
    rect_spatial_model,
    sample_layout,
)


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def structure_row(db_session: Session) -> db_models.StructureSnapshot:
    from decimal import Decimal

    plan = db_models.FloorPlanSnapshot(
        id="fps-1",
        source_plan_id="plan-1",
        city="深圳",
        community_name="测试",
        name="A户型",
        area_square_meters=Decimal("89.0"),
        room_summary="2室1厅",
    )
    row = db_models.StructureSnapshot(
        id="struct-1",
        floor_plan_snapshot_id=plan.id,
        rooms=[{"id": "room-living"}],
        walls=[],
        openings=[],
        element_mesh_summary=[],
    )
    db_session.add_all([plan, row])
    db_session.commit()
    return row


def _build_spec(structure_snapshot_id: str = "struct-1"):
    room = rect_room()
    inp = current_v2_input(
        SceneSpecBuildInput(
            structure_snapshot_id=structure_snapshot_id,
            structure_hash="struct-hash-1",
            spatial_model=rect_spatial_model(room=room),
            target_room_id=room.id,
            furniture_layout=sample_layout(room),
            style_template_id="style-1",
            style_template_code="modern_minimal",
            style_prompt_config={"keywords": ["现代"]},
        )
    )
    return build_scene_spec_v2(
        inp,
        input_contract=current_v2_contract(inp),
        style_name="现代简约",
        room_type="客厅",
    )


def _build_internal_v1(structure_snapshot_id: str = "struct-1"):
    room = rect_room()
    return build_scene_spec(
        SceneSpecBuildInput(
            structure_snapshot_id=structure_snapshot_id,
            structure_hash="struct-hash-1",
            spatial_model=rect_spatial_model(room=room),
            target_room_id=room.id,
            furniture_layout=sample_layout(room),
            style_template_id="style-1",
            style_template_code="modern_minimal",
            style_prompt_config={"keywords": ["现代"]},
        )
    )


def test_scene_spec_snapshots_table_has_no_updated_at(db_session: Session) -> None:
    columns = {c["name"] for c in inspect(db_session.bind).get_columns("scene_spec_snapshots")}
    assert "created_at" in columns
    assert "updated_at" not in columns
    assert "canonical_json" in columns
    assert "content_hash" in columns


def test_create_and_load_round_trip(
    db_session: Session,
    structure_row: db_models.StructureSnapshot,
) -> None:
    service = SceneSpecSnapshotService(db_session)
    spec = _build_spec(structure_row.id)
    row = service.create(tenant_id="tenant-a", spec=spec)
    db_session.commit()

    assert "content_hash" not in json.loads(row.canonical_json)["metadata"]
    assert row.content_hash == spec.metadata.content_hash
    assert row.canonical_json == canonical_json(spec)
    assert row.revision == spec.metadata.layout_revision
    assert row.schema_version == 4

    loaded = service.load_spec(tenant_id="tenant-a", snapshot_id=row.id)
    assert loaded.metadata.content_hash == spec.metadata.content_hash
    assert canonical_json(loaded) == canonical_json(spec)


def test_create_rejects_internal_v1_intermediate(
    db_session: Session,
    structure_row: db_models.StructureSnapshot,
) -> None:
    service = SceneSpecSnapshotService(db_session)
    with pytest.raises(SceneSpecValidationError) as exc:
        service.create(
            tenant_id="tenant-a",
            spec=_build_internal_v1(structure_row.id),  # type: ignore[arg-type]
        )
    assert exc.value.code == "unsupported_schema_version"


def test_load_rejects_tampered_canonical_or_hash(
    db_session: Session,
    structure_row: db_models.StructureSnapshot,
) -> None:
    service = SceneSpecSnapshotService(db_session)
    row = service.create(tenant_id="tenant-a", spec=_build_spec(structure_row.id))
    db_session.commit()

    row.content_hash = "deadbeef" * 8
    db_session.commit()
    with pytest.raises(SceneSpecValidationError) as exc:
        service.load_spec(tenant_id="tenant-a", snapshot_id=row.id)
    assert exc.value.code == "content_hash_mismatch"

    row.content_hash = _build_spec(structure_row.id).metadata.content_hash
    payload = json.loads(row.canonical_json)
    payload["metadata"]["layout_revision"] = 999
    row.canonical_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    # 重新算一个与篡改后 payload 不一致的 hash 已在上面覆盖；这里故意保留旧 hash
    db_session.commit()
    with pytest.raises(SceneSpecValidationError):
        service.load_spec(tenant_id="tenant-a", snapshot_id=row.id)


def test_tenant_isolation(
    db_session: Session,
    structure_row: db_models.StructureSnapshot,
) -> None:
    service = SceneSpecSnapshotService(db_session)
    row = service.create(tenant_id="tenant-a", spec=_build_spec(structure_row.id))
    db_session.commit()
    with pytest.raises(SceneSpecSnapshotNotFoundError):
        service.get(tenant_id="tenant-b", snapshot_id=row.id)


def test_create_is_insert_only_no_update_api(
    db_session: Session,
    structure_row: db_models.StructureSnapshot,
) -> None:
    service = SceneSpecSnapshotService(db_session)
    assert not hasattr(service, "update")
    assert not hasattr(service, "delete")
    row = service.create(tenant_id="tenant-a", spec=_build_spec(structure_row.id))
    first_json = row.canonical_json
    db_session.commit()
    # 再次 create 产生新行，不改旧行
    row2 = service.create(tenant_id="tenant-a", spec=_build_spec(structure_row.id))
    db_session.commit()
    assert row2.id != row.id
    reloaded = service.get(tenant_id="tenant-a", snapshot_id=row.id)
    assert reloaded.canonical_json == first_json
