from decimal import Decimal

from app.db import models as db_models
from app.domains.rendering.service import RenderJobService


def test_to_floor_plan_and_structure_schema_maps_orm_fields() -> None:
    service = RenderJobService(db_session=None)  # type: ignore[arg-type]

    floor_plan = db_models.FloorPlanSnapshot(
        id="fp-1",
        source_plan_id="plan-123",
        city="上海",
        community_name="示范小区",
        name="三室两厅",
        area_square_meters=Decimal("108.50"),
        room_summary="3室2厅2卫",
        raw_snapshot_url="https://cdn.example.com/fp.png",
    )
    structure = db_models.StructureSnapshot(
        id="st-1",
        floor_plan_snapshot_id="fp-1",
        rooms=[{"id": "r1", "type": "living_room"}],
        walls=[],
        openings=[],
        element_mesh_summary=[{"kind": "sofa"}],
        raw_snapshot_url="https://cdn.example.com/st.json",
    )

    fp_schema = service._to_floor_plan_schema(floor_plan)
    assert fp_schema is not None
    assert fp_schema.id == "fp-1"
    assert fp_schema.source_plan_id == "plan-123"
    assert fp_schema.area_square_meters == 108.5
    assert fp_schema.raw_snapshot_url == "https://cdn.example.com/fp.png"

    st_schema = service._to_structure_schema(structure)
    assert st_schema is not None
    assert st_schema.id == "st-1"
    assert st_schema.floor_plan_snapshot_id == "fp-1"
    assert st_schema.rooms == [{"id": "r1", "type": "living_room"}]
    assert st_schema.element_mesh_summary == [{"kind": "sofa"}]
    assert st_schema.raw_snapshot_url == "https://cdn.example.com/st.json"
