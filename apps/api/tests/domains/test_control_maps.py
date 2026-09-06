import json
import math
import struct
import zlib
from pathlib import Path

import pytest
from shapely.geometry import Point, Polygon

from app.core.storage import StorageObject
from app.domains.rendering.control_maps import (
    ControlMapRenderer,
    LayoutConstraintBuilder,
    Point2D,
    SpatialModelBuilder,
    store_control_maps,
)
from app.integrations.kujiale.mock import _load_mock_meshes

FIXTURE_PATH = Path(__file__).parents[1] / "fixtures" / "kujiale_structure_infos_sample.json"
OPENING_VARIANTS_FIXTURE = (
    Path(__file__).parents[1] / "fixtures" / "kujiale_opening_variants.json"
)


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


@pytest.mark.parametrize("element_type", ["room", "pillar"])
def test_spatial_model_builder_preserves_quarter_circle_contour(element_type: str) -> None:
    radius = 4000.0
    contour = {
        "curves": [
            {"tp": "LS2", "p0": {"x": 0, "y": 0}, "p1": {"x": radius, "y": 0}},
            {
                "tp": "ARC2",
                "circle": {"c": {"x": 0, "y": 0}, "r": radius},
                "s": 0,
                "e": math.pi / 2,
            },
            {"tp": "LS2", "p0": {"x": 0, "y": radius}, "p1": {"x": 0, "y": 0}},
        ],
    }
    source = {
        "structureInfos": [
            {
                "tp": element_type,
                "id": "quarter-circle",
                "roomContour" if element_type == "room" else "geomLoop2d": contour,
            }
        ],
    }

    model = SpatialModelBuilder().build(source)

    element = model.rooms[0] if element_type == "room" else model.structural_elements[0]
    polygon = Polygon([(point.x, point.y) for point in element.polygon])
    assert polygon.is_valid
    assert polygon.area == pytest.approx(math.pi * radius**2 / 4, rel=0.002)
    # 弧与弦之间仍属于真实扇形，不能在解析时被截掉。
    assert polygon.covers(Point(radius * 0.6, radius * 0.6))
    assert not polygon.covers(Point(radius * 0.9, radius * 0.9))


def test_spatial_model_builder_joins_consecutive_arcs_and_line_without_duplicate_vertices() -> None:
    radius = 4000.0
    source = {
        "structureInfos": [
            {
                "tp": "room",
                "id": "semicircle",
                "roomContour": {
                    "curves": [
                        {
                            "tp": "ARC2",
                            "circle": {"c": {"x": 0, "y": 0}, "r": radius},
                            "s": 0,
                            "e": math.pi / 2,
                        },
                        {
                            "tp": "ARC2",
                            "circle": {"c": {"x": 0, "y": 0}, "r": radius},
                            "s": math.pi / 2,
                            "e": math.pi,
                        },
                        {
                            "tp": "LS2",
                            "p0": {"x": -radius, "y": 0},
                            "p1": {"x": radius, "y": 0},
                        },
                    ],
                },
            },
        ],
    }

    model = SpatialModelBuilder().build(source)

    coordinates = [(point.x, point.y) for point in model.rooms[0].polygon]
    polygon = Polygon(coordinates)
    assert polygon.is_valid
    assert polygon.area == pytest.approx(math.pi * radius**2 / 2, rel=0.002)
    # 两段弧的共同端点、弧线接缝与末尾闭合点均只保留一次。
    assert len({(round(x, 6), round(y, 6)) for x, y in coordinates}) == len(coordinates)
    assert any(abs(x) < 1e-6 and abs(y - radius) < 1e-6 for x, y in coordinates)
    assert all(
        math.dist(first, second) > 1e-6
        for first, second in zip(coordinates, [*coordinates[1:], coordinates[0]], strict=True)
    )


def test_spatial_model_builder_keeps_mock_mesh_element_summary() -> None:
    mesh = _load_mock_meshes()["kjl-sz-sunshine-a2"].model_dump()

    model = SpatialModelBuilder().build(mesh)

    assert model.rooms
    assert model.walls
    assert model.openings
    assert model.structural_elements


def test_spatial_model_builder_normalizes_real_world_window_variants() -> None:
    source = {
        "wallProfile": [
            {
                "wallId": "wall-window",
                "start": [0, 0],
                "end": [2000, 0],
            },
            {
                "wallId": "wall-door",
                "start": [2000, 0],
                "end": [3000, 0],
            },
        ],
        "holeInfoList": [
            {
                "holeId": "window-mixed-case",
                "type": "FloorWindow",
                "wallId": "wall-window",
                "segmentInfos": [
                    {
                        "curve3d": {
                            "curves": [
                                {
                                    "p0": {"x": 200, "y": 0, "z": 0},
                                    "p1": {"x": 900, "y": 0, "z": 0},
                                }
                            ]
                        }
                    }
                ],
            },
            {
                "holeId": "window-field-only",
                "windowType": 2,
                "wallId": "wall-window",
                "segmentInfos": [
                    {
                        "curve3d": {
                            "curves": [
                                {
                                    "p0": {"x": 1100, "y": 0, "z": 900},
                                    "p1": {"x": 1800, "y": 0, "z": 900},
                                }
                            ]
                        }
                    }
                ],
            },
            {
                "holeId": "door-mixed-case",
                "tp": "SlidingDoor",
                "wallId": "wall-door",
                "segmentInfos": [
                    {
                        "curve3d": {
                            "curves": [
                                {
                                    "p0": {"x": 2100, "y": 0, "z": 0},
                                    "p1": {"x": 2900, "y": 0, "z": 0},
                                }
                            ]
                        }
                    }
                ],
            },
        ],
    }

    model = SpatialModelBuilder().build(source)

    assert [(opening.id, opening.kind) for opening in model.openings] == [
        ("window-mixed-case", "window"),
        ("window-field-only", "window"),
        ("door-mixed-case", "door"),
    ]
    assert model.openings[0].points == [Point2D(200, 0), Point2D(900, 0)]
    assert model.openings[0].points != model.walls[0].points


def test_spatial_model_builder_never_uses_whole_wall_as_opening_fallback() -> None:
    source = {
        "wallProfile": [
            {"wallId": "wall-1", "start": [0, 0], "end": [4000, 0]},
        ],
        "holeInfoList": [
            {
                "holeId": "missing-own-geometry",
                "type": "Window",
                "wallId": "wall-1",
            }
        ],
    }

    model = SpatialModelBuilder().build(source)

    assert model.walls[0].points == [Point2D(0, 0), Point2D(4000, 0)]
    assert model.openings == []


def test_spatial_model_builder_accepts_singular_curve_and_explicit_height() -> None:
    source = {
        "wallProfile": [
            {"wallId": "wall-1", "start": [0, 0], "end": [4000, 0]},
        ],
        "holeInfoList": [
            {
                "holeId": "window-1",
                "type": "Window",
                "sillHeight": 800,
                "openingHeight": 1600,
                "wallHeight": 2300,
                "segmentInfos": [
                    {
                        "hosts": [{"id": "wall-1"}],
                        "curve": {
                            "p0": {"x": 1000, "y": 0, "z": 800},
                            "p1": {"x": 2000, "y": 0, "z": 800},
                        },
                    }
                ],
            }
        ],
    }

    model = SpatialModelBuilder().build(source)

    opening = model.openings[0]
    assert opening.points == [Point2D(1000, 0), Point2D(2000, 0)]
    assert opening.host_ids == ["wall-1"]
    assert (opening.sill_mm, opening.head_mm) == (800.0, 2300.0)


def test_spatial_model_builder_normalizes_structure_info_window_variants() -> None:
    source = {
        "structureInfos": [
            {
                "tp": "BayWindow",
                "id": "window-1",
                "windowType": 2,
                "segmentInfos": [
                    {
                        "curve3d": {
                            "curves": [
                                {
                                    "tp": "LS",
                                    "p0": {"x": 0, "y": 0, "z": 0},
                                    "p1": {"x": 2000, "y": 0, "z": 0},
                                }
                            ]
                        }
                    }
                ],
            }
        ]
    }

    model = SpatialModelBuilder().build(source)

    assert len(model.openings) == 1
    assert model.openings[0].kind == "window"


def test_spatial_model_builder_parses_variant_fixture_from_one_geometry_source() -> None:
    source = json.loads(OPENING_VARIANTS_FIXTURE.read_text(encoding="utf-8"))

    model = SpatialModelBuilder().build(source)

    assert len(model.rooms[0].polygon) == 6
    assert len(model.walls) == 6
    openings = {opening.id: opening for opening in model.openings}
    assert set(openings) == {
        "floor-window",
        "bay-window",
        "sliding-door",
        "normal-window",
        "plain-opening",
    }
    floor_window = openings["floor-window"]
    assert floor_window.kind == "window"
    assert floor_window.raw_type == "FloorWindow"
    assert floor_window.subtype == "FloorWindow"
    assert floor_window.host_ids == ["wall-bottom"]
    assert floor_window.points == [Point2D(500, 0), Point2D(1700, 0)]
    assert (floor_window.sill_mm, floor_window.head_mm) == (0.0, 2300.0)
    bay_window = openings["bay-window"]
    assert bay_window.points == [Point2D(2200, 0), Point2D(3200, 0)]
    assert (bay_window.sill_mm, bay_window.head_mm) == (700.0, 2100.0)
    assert openings["sliding-door"].kind == "door"
    assert openings["normal-window"].host_ids == ["wall-top"]
    assert (
        openings["normal-window"].sill_mm,
        openings["normal-window"].head_mm,
    ) == (900.0, 2200.0)


def test_spatial_model_builder_warns_when_host_geometry_does_not_match(
    caplog,
) -> None:
    source = {
        "wallProfile": [
            {"wallId": "wall-1", "start": [0, 0], "end": [4000, 0]},
        ],
        "holeInfoList": [
            {
                "holeId": "off-wall",
                "type": "Window",
                "wallId": "wall-1",
                "plan_span": [
                    {"x": 1000, "y": 1000},
                    {"x": 2000, "y": 1000},
                ],
            }
        ],
    }

    with caplog.at_level("WARNING"):
        model = SpatialModelBuilder().build(source)

    assert len(model.openings) == 1
    assert "opening_host_mismatch" in caplog.text
    assert "off-wall" in caplog.text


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
