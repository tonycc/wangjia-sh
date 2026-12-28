"""顶面事实与旧快照兼容回归。"""

import json
from pathlib import Path

import pytest

from app.domains.floorplans.schemas import StructureSnapshot
from app.domains.floorplans.spatial_model import SpatialModelBuilder

CASES = json.loads((Path(__file__).parents[2] / "fixtures/room_ceiling_v1.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_room_ceiling_source_snapshot(case):
    source = case["source"]
    model = SpatialModelBuilder().build(source)
    assert [room.ceiling.model_dump() for room in model.rooms] == case["expected"]
    snapshot = StructureSnapshot(
        id="snapshot",
        floor_plan_snapshot_id="floorplan",
        rooms=source["roomInfoList"],
        walls=source["wallProfile"],
        openings=source["holeInfoList"],
        element_mesh_summary=source["elementMeshInfoList"],
    )
    assert [item.model_dump() for item in snapshot.room_ceilings] == case["expected"]
    payload = snapshot.model_dump()
    payload["room_ceilings"] = []
    assert StructureSnapshot.model_validate(payload).room_ceilings == snapshot.room_ceilings
