"""顶面事实与旧快照兼容回归。"""

import json
from pathlib import Path

import pytest

from app.domains.floorplans.schemas import StructureSnapshot
from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.rendering.semantic_map import PALETTE, _assemble_faces

CASES = json.loads((Path(__file__).parents[2] / "fixtures/room_ceiling_v1.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_room_ceiling_source_snapshot_and_control_faces(case):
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
    # 旧缓存反序列化、以及含过期字段的重建也会基于当前结构重新算事实。
    payload = snapshot.model_dump()
    payload["room_ceilings"] = []
    assert StructureSnapshot.model_validate(payload).room_ceilings == snapshot.room_ceilings
    for room, expected in zip(model.rooms, case["expected"], strict=True):
        faces = _assemble_faces(model, room, 2.8)
        ceilings = [face for face, color, _ in faces if color == PALETTE["ceiling"]]
        assert bool(ceilings) == expected["closed"]
        if ceilings:
            assert {vertex[1] for face in ceilings for vertex in face} == {
                expected["height_mm"] / 1000,
            }


def _build_frozen_case(case):
    from tests.helpers.frozen_scene import frozen_scene

    return frozen_scene("surface_" + case["name"] + "_v2")


@pytest.mark.parametrize(
    "name",
    [
        "source_3200",
        "mixed_heights_open",
        "floor_hole_open",
        "neighbor_height_independent",
    ],
)
def test_frozen_spec_and_worker_preserve_room_surfaces(name):
    from app.domains.rendering.pipeline import _spatial_model_from_v2
    from app.domains.scenes.canonical import content_hash
    from app.domains.scenes.schemas_v2 import SceneSpecV2

    case = next(case for case in CASES if case["name"] == name)
    spec = _build_frozen_case(case)
    assert [room.ceiling.model_dump() for room in spec.structure.rooms] == case["expected"]
    assert spec.structure.ceiling_height_mm.value == case["expected"][0]["height_mm"]
    assert spec.structure.ceiling_height_mm.source.value == "source_snapshot"
    assert spec.structure.ceiling_height_mm.rule_version == "room-ceiling-v1"
    restored = SceneSpecV2.model_validate_json(spec.model_dump_json())
    assert content_hash(restored) == spec.metadata.content_hash
    model = _spatial_model_from_v2(restored)
    assert [room.ceiling.model_dump() for room in model.rooms] == case["expected"]
    assert [wall.top_mm for wall in model.walls] == [
        wall["interval"]["e"] for wall in case["source"]["wallProfile"]
    ]
    faces = _assemble_faces(model, model.rooms[0], 2.8)
    ceilings = [face for face, color, _ in faces if color == PALETTE["ceiling"]]
    assert bool(ceilings) == case["expected"][0]["closed"]


def test_old_frozen_room_surfaces_do_not_change_canonical_hash():
    from app.domains.scenes.canonical import content_hash, hash_payload
    from app.domains.scenes.schemas_v2 import SceneSpecV2

    spec = _build_frozen_case(CASES[0])
    payload = spec.model_dump(mode="json")
    for room in payload["structure"]["rooms"]:
        room.pop("ceiling")
    for wall in payload["structure"]["walls"]:
        wall.pop("bottom_mm")
        wall.pop("top_mm")
    old = SceneSpecV2.model_validate(payload)
    normalized = hash_payload(old)
    assert all("ceiling" not in room for room in normalized["structure"]["rooms"])
    assert all("top_mm" not in wall for wall in normalized["structure"]["walls"])
    assert content_hash(SceneSpecV2.model_validate_json(old.model_dump_json())) == content_hash(old)


@pytest.mark.parametrize("name", ["rect_room", "l_room"])
def test_persisted_legacy_golden_hash_is_unchanged(name):
    from app.domains.scenes.canonical import canonical_json, content_hash
    from app.domains.scenes.schemas import SceneSpecV1

    root = Path(__file__).parents[1] / "scenes/golden"
    raw = (root / f"{name}.canonical.json").read_text().strip()
    expected_hash = (root / f"{name}.content_hash.txt").read_text().strip()
    spec = SceneSpecV1.model_validate_json(raw)
    assert content_hash(spec) == expected_hash
    assert canonical_json(spec) == raw


def test_wall_bottom_top_and_wireframe_do_not_revert_to_default_height():
    from copy import deepcopy

    from app.domains.rendering.perspective import build_room_edges

    case = deepcopy(next(case for case in CASES if case["name"] == "source_3200"))
    for wall in case["source"]["wallProfile"]:
        wall["interval"]["s"] = 150
    model = SpatialModelBuilder().build(case["source"])
    edges = build_room_edges(model, "living_room", 2.8, room_id="r1")
    assert {vertex[1] for edge in edges for vertex in edge} == {0.15, 3.2}
    wall_faces = [
        face
        for face, color, _ in _assemble_faces(model, model.rooms[0], 2.8)
        if color == PALETTE["wall"]
    ]
    assert {vertex[1] for face in wall_faces for vertex in face} == {0.15, 3.2}


@pytest.mark.parametrize(
    "change,code",
    [
        ({"room_id": "other"}, "room_ceiling_identity_mismatch"),
        ({"closed": False}, "room_ceiling_state_mismatch"),
    ],
)
def test_frozen_surface_identity_and_state_are_validated(change, code):
    from app.domains.scenes.validation import SceneSpecValidationError, validate_scene_spec

    spec = _build_frozen_case(CASES[0])
    target = next(room for room in spec.structure.rooms if room.is_target)
    target.ceiling = target.ceiling.model_copy(update=change)
    with pytest.raises(SceneSpecValidationError, match=code):
        validate_scene_spec(spec)
