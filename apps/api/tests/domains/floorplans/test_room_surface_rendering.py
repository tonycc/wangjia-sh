"""逐墙标高与门窗控制图的真实几何回归。"""

import pytest

from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.rendering.semantic_map import PALETTE, _assemble_faces
from tests.domains.floorplans.test_room_surfaces import CASES, _build_frozen_case


def _split_wall_case(*, right_top=3200, right_bottom=150, reverse_source=False):
    from copy import deepcopy

    case = deepcopy(next(case for case in CASES if case['name'] == 'source_3200'))
    walls = case['source']['wallProfile']
    left, right = deepcopy(walls[0]), deepcopy(walls[0])
    left['wallId'], right['wallId'] = 'split-left', 'split-right'
    left['location']['p1']['x'] = 2000
    left['interval']['e'] = 2800
    right['location']['p0']['x'] = 2000
    right['interval'] = {'s': right_bottom, 'e': right_top}
    walls[0:1] = [left, right]
    if reverse_source:
        walls.reverse()
        for wall in walls:
            location = wall['location']
            location['p0'], location['p1'] = location['p1'], location['p0']
        contour = case['source']['roomInfoList'][0]['roomContour']['curves']
        contour.reverse()
        for curve in contour:
            curve['p0'], curve['p1'] = curve['p1'], curve['p0']
    return case


@pytest.mark.parametrize('reverse_source', [False, True])
def test_collinear_wall_segments_match_compiler_heights(reverse_source):
    from app.domains.rendering.perspective import build_room_edges
    from app.domains.scene_compiler.geometry import build_wall_solids_and_openings

    case = _split_wall_case(reverse_source=reverse_source)
    spec = _build_frozen_case(case)
    solids, _, _ = build_wall_solids_and_openings(
        walls=spec.structure.walls, openings=[], wall_height_mm=2800,
    )
    assert {solid.wall_id: (solid.bottom_mm, solid.bottom_mm + solid.height_mm)
            for solid in solids if solid.wall_id.startswith('split-')} == {
        'split-left': (0, 2800), 'split-right': (150, 3200),
    }
    model = SpatialModelBuilder().build(case['source'])
    wall_faces = [face for face, color, _ in _assemble_faces(model, model.rooms[0], 2.8)
                  if color == PALETTE['wall'] and all(point[2] == 0 for point in face)]
    # 控制图每个面必须落在真实墙段的水平区间和标高内，不能用整边的最大高度。
    assert {(min(p[0] for p in face), max(p[0] for p in face),
             min(p[1] for p in face), max(p[1] for p in face)) for face in wall_faces} == {
        (0, 2, 0, 2.8), (2, 4, 0.15, 3.2),
    }
    edges = build_room_edges(model, 'living_room', 2.8, room_id='r1')
    wall_edges = [edge for edge in edges if all(point[2] == 0 for point in edge)]
    tops = {(min(a[0], b[0]), max(a[0], b[0]), a[1]) for a, b in wall_edges
            if a[1] == b[1] and a[1] > 1}
    assert tops == {(0, 2, 2.8), (2, 4, 3.2)}
    steps = {tuple(sorted((a[1], b[1]))) for a, b in wall_edges if a[0] == b[0] == 2}
    assert steps == {(0, 0.15), (2.8, 3.2)}


def test_equal_height_wall_segments_preserve_existing_wireframe():
    from app.domains.rendering.perspective import build_room_edges

    case = _split_wall_case(right_top=2800, right_bottom=0)
    model = SpatialModelBuilder().build(case['source'])
    edges = build_room_edges(model, 'living_room', 2.8, room_id='r1')
    assert len(edges) == 12
    assert not any(a[0] == b[0] == 2 and a[2] == b[2] == 0 for a, b in edges)


@pytest.mark.parametrize('kind,sill', [('window', 2600), ('door', 0)])
def test_whitebox_hostless_tall_openings_match_hosted_pixels(kind, sill):
    from copy import deepcopy
    from dataclasses import replace

    from app.domains.rendering.semantic_map import build_solid_canvas

    source = deepcopy(next(case['source'] for case in CASES if case['name'] == 'source_3200'))
    source['holeInfoList'] = [{
        'holeId': 'tall-opening', 'type': kind,
        'plan_span': [{'x': 1000, 'y': 0}, {'x': 2500, 'y': 0}],
        'sill_mm': sill, 'head_mm': 3000,
    }]
    model = SpatialModelBuilder().build(source)
    camera = dict(
        camera_xy=((2000, 3600), (2000, 0)),
        camera_eye_height_m=1.6, camera_target_height_m=1.6,
        camera_fov_horizontal_deg=65,
    )
    hostless = build_solid_canvas(model, 'living_room', 160, 160, room_id='r1', **camera)
    hosted = replace(model, openings=[replace(model.openings[0], host_ids=[model.walls[0].id])])
    expected = build_solid_canvas(hosted, 'living_room', 160, 160, room_id='r1', **camera)
    clipped = replace(hosted, openings=[replace(hosted.openings[0], head_mm=2800)])
    shorter = build_solid_canvas(clipped, 'living_room', 160, 160, room_id='r1', **camera)
    # 增补宿主身份不能改变同一个开口的实际图像；缩短真实标高必须改变可见像素。
    assert hostless.pixels == expected.pixels
    assert expected.pixels != shorter.pixels
