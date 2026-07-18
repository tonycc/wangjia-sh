import json
import struct
import zlib
from pathlib import Path

from app.core.storage import StorageObject
from app.domains.rendering.control_maps import (
    ControlMapRenderer,
    LayoutConstraintBuilder,
    SpatialModelBuilder,
    store_control_maps,
)
from app.integrations.kujiale.mock import _load_mock_meshes

FIXTURE_PATH = Path(__file__).parents[1] / "fixtures" / "kujiale_structure_infos_sample.json"


def load_structure_infos_sample() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def decode_simple_rgb_png(png_bytes: bytes) -> tuple[int, int, bytes]:
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    offset = 8
    width = height = 0
    idat_chunks: list[bytes] = []
    while offset < len(png_bytes):
        length = struct.unpack(">I", png_bytes[offset : offset + 4])[0]
        chunk_type = png_bytes[offset + 4 : offset + 8]
        data = png_bytes[offset + 8 : offset + 8 + length]
        offset += 12 + length
        if chunk_type == b"IHDR":
            width, height = struct.unpack(">II", data[:8])
        elif chunk_type == b"IDAT":
            idat_chunks.append(data)
        elif chunk_type == b"IEND":
            break

    raw = zlib.decompress(b"".join(idat_chunks))
    rows = []
    stride = width * 3
    for row_index in range(height):
        row_start = row_index * (stride + 1)
        assert raw[row_start] == 0
        rows.append(raw[row_start + 1 : row_start + 1 + stride])
    return width, height, b"".join(rows)


def assert_png_has_drawn_pixels(png_bytes: bytes) -> None:
    width, height, pixels = decode_simple_rgb_png(png_bytes)

    assert (width, height) == (512, 512)
    assert any(pixel != 255 for pixel in pixels)


def test_spatial_model_builder_parses_structure_infos_sample() -> None:
    model = SpatialModelBuilder().build(load_structure_infos_sample())

    assert len(model.rooms) == 1
    assert model.rooms[0].id == "843"
    assert len(model.rooms[0].polygon) == 6
    assert len(model.walls) == 5
    assert model.walls[-1].curve_type == "ARC2"
    assert len(model.walls[-1].points) > 2
    assert {opening.kind for opening in model.openings} == {"opening", "door", "window"}
    assert {element.kind for element in model.structural_elements} == {
        "beam",
        "floorHole",
        "pillar",
    }


def test_spatial_model_builder_keeps_mock_mesh_element_summary() -> None:
    mesh = _load_mock_meshes()["kjl-sz-sunshine-a2"].model_dump()

    model = SpatialModelBuilder().build(mesh)

    assert model.rooms
    assert model.walls
    assert model.openings
    assert model.structural_elements


def test_control_map_renderer_generates_non_empty_pngs() -> None:
    model = SpatialModelBuilder().build(load_structure_infos_sample())

    maps = ControlMapRenderer(width=512, height=512).render(model)

    assert [control_map.name for control_map in maps] == [
        "room-mask",
        "wall-lines",
        "opening-overlay",
    ]
    for control_map in maps:
        assert control_map.content_type == "image/png"
        assert_png_has_drawn_pixels(control_map.data)


def test_layout_constraint_builder_summarizes_structure_infos_sample() -> None:
    model = SpatialModelBuilder().build(load_structure_infos_sample())

    constraints = LayoutConstraintBuilder().build(model, room_type="living_room")

    assert constraints[0] == (
        "Target room from floor plan: 未命名, type 未命名, area 35.8 sqm, "
        "approximate footprint 7.3m x 5.0m."
    )
    assert "Keep 5 structural wall segment(s) as hard room boundaries." in constraints
    assert "Preserve opening layout: 1 door(s), 1 window(s), 1 opening(s)." in constraints
    assert "Avoid covering fixed structural elements: 1 beam, 1 floorHole, 1 pillar." in constraints


def test_store_control_maps_writes_stable_storage_paths() -> None:
    model = SpatialModelBuilder().build(load_structure_infos_sample())
    maps = ControlMapRenderer(width=512, height=512).render(model)
    put_calls: list[tuple[str, str, bytes]] = []

    class RecordingStorage:
        def put_json(self, path: str, data: object) -> StorageObject:
            raise AssertionError("control maps should be stored as bytes")

        def put_bytes(
            self,
            path: str,
            content_type: str,
            data: bytes,
            *,
            public_read: bool = False,
        ) -> StorageObject:
            put_calls.append((path, content_type, data))
            return StorageObject(
                path=path,
                url=f"http://assets.test/{path}",
                content_type=content_type,
                size_bytes=len(data),
            )

        def signed_url(self, path: str, expires_seconds: int) -> str:
            return f"http://assets.test/{path}?expires={expires_seconds}"

    stored = store_control_maps(
        storage=RecordingStorage(),
        job_id="job-001",
        control_maps=maps,
    )

    assert [path for path, _, _ in put_calls] == [
        "render-jobs/job-001/control-maps/room-mask.png",
        "render-jobs/job-001/control-maps/wall-lines.png",
        "render-jobs/job-001/control-maps/opening-overlay.png",
    ]
    assert all(content_type == "image/png" for _, content_type, _ in put_calls)
    assert [control_map.url for control_map in stored] == [
        f"http://assets.test/{path}" for path, _, _ in put_calls
    ]


def test_select_target_room_prefers_id_then_type_then_single() -> None:
    from app.domains.rendering.control_maps import (
        Point2D,
        RoomGeometry,
        select_target_room,
    )

    poly = [Point2D(0, 0), Point2D(1, 0), Point2D(1, 1)]
    a = RoomGeometry(id="A", name="客厅", room_type="living_room", area=None, polygon=poly)
    b = RoomGeometry(id="B", name="主卧", room_type="master_bedroom", area=None, polygon=poly)

    assert select_target_room([a, b], "B", "living_room") is b      # id wins
    assert select_target_room([a, b], None, "主卧") is b            # name match
    assert select_target_room([a, b], "nope", "master_bedroom") is b  # type match
    assert select_target_room([a], "nope", "nope") is a            # single room
    assert select_target_room([a, b], "nope", "nope") is None      # multi, no match
    assert select_target_room([], "A", "x") is None                # empty
