import pytest

from app.domains.ops_plan_layouts.service import StructureHash
from app.domains.rendering.layout_model import layout_structure_hash
from app.domains.rendering.structure_validation import structure_snapshot_source


class _Structure:
    def __init__(self, rooms: list[dict]) -> None:
        self.rooms = rooms
        self.walls: list[dict] = []
        self.openings: list[dict] = []
        self.element_mesh_summary: list[dict] = []


def test_structure_hash_rejects_a_caller_supplied_digest() -> None:
    with pytest.raises(TypeError):
        StructureHash("abcdef0123456789")
    with pytest.raises(TypeError):
        StructureHash()


def test_structure_hash_follows_the_canonical_snapshot_digest() -> None:
    first = _Structure([{"id": "room-1"}])
    copy = _Structure([{"id": "room-1"}])
    changed = _Structure([{"id": "room-2"}])

    assert StructureHash.from_structure(first) == StructureHash.from_structure(copy)
    assert StructureHash.from_structure(first) != StructureHash.from_structure(changed)
    assert StructureHash.from_structure(first).digest == layout_structure_hash(
        structure_snapshot_source(first)
    )
    assert len(StructureHash.from_structure(first).digest) == 16
