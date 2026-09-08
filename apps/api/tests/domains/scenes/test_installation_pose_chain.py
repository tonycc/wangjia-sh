"""合成几何的四类安装姿态同源检查，不代表设备自动生成或实模验收。"""

import math
from dataclasses import replace
from itertools import product

import numpy as np
import pytest

from app.domains.rendering.glb_rasterizer import GlbMesh
from app.domains.rendering.pipeline import _layout_from_spec
from app.domains.rendering.placement_rules import PlacementEvidence, resolve_item_placement
from app.domains.rendering.semantic_map import _draw_furniture
from app.domains.scene_compiler.geometry import build_floor_mesh
from app.domains.scene_compiler.glb import build_preview_glb, parse_glb_json_chunk
from app.domains.scenes.builder_v2 import build_scene_spec_v2
from tests.domains.scenes.conftest import current_v2_contract, current_v2_input


@pytest.mark.parametrize(
    "category,mode,base",
    [
        ("floor_lamp", "floor", 0),
        ("wall_lamp", "wall", 1400),
        ("ceiling_lamp", "ceiling", 2600),
        ("table_lamp", "tabletop", 750),
    ],
)
@pytest.mark.parametrize("yaw", [0, 30, 90])
def test_installed_pose_survives_spec_preview_and_control_geometry(
    rect_input,
    monkeypatch,
    category,
    mode,
    base,
    yaw,
):
    template = rect_input.furniture_layout.items[0]
    lamp = resolve_item_placement(
        replace(
            template,
            name=category,
            required_category=category,
            width_mm=300,
            depth_mm=200,
            height_mm=200,
            orientation_deg=yaw,
            default_orientation_deg=90,
        ),
        PlacementEvidence(
            mounting_mode=mode,
            installation_confirmed=True,
            wall_support_available=True,
            ceiling_support_available=True,
            wall_mount_elevation_mm=1400,
            ceiling_height_mm=2800,
            support_slot_id="desk" if mode == "tabletop" else None,
            support_top_elevation_mm=750 if mode == "tabletop" else None,
            confirmed_conditions=frozenset({"passage_clearance"}),
        ),
    )
    items = [lamp]
    if mode == "tabletop":
        items.append(
            resolve_item_placement(
                replace(
                    template,
                    slot_id="desk",
                    name="书桌",
                    required_category="desk",
                    width_mm=1200,
                    depth_mm=800,
                    height_mm=750,
                ),
                PlacementEvidence(
                    confirmed_conditions=frozenset({"user_clearance", "passage_clearance"})
                ),
            )
        )
    inp = current_v2_input(
        replace(
            rect_input,
            furniture_layout=replace(rect_input.furniture_layout, items=items),
        )
    )
    spec = build_scene_spec_v2(
        inp,
        input_contract=current_v2_contract(inp),
        style_name="测试",
        room_type="客厅",
    )
    restored = _layout_from_spec(spec)
    restored_lamp = next(item for item in restored.items if item.slot_id == lamp.slot_id)
    assert restored_lamp.base_elevation_mm == base
    assert restored_lamp.mounting_mode == mode
    assert restored_lamp.support_slot_id == lamp.support_slot_id
    assert restored_lamp.default_orientation_deg == 90

    target = next(room for room in spec.structure.rooms if room.is_target)
    preview = build_preview_glb(
        spec,
        floor=build_floor_mesh(target),
        wall_solids=[],
        openings=[],
        structural_proxies=[],
        furniture_bindings=[],
    )
    node = next(
        node
        for node in parse_glb_json_chunk(preview.glb_bytes)["nodes"]
        if node["name"] == f"furniture:{lamp.slot_id}"
    )
    assert node["translation"][1] == pytest.approx((base + lamp.height_mm / 2) / 1000)
    assert node["scale"][1] == pytest.approx(lamp.height_mm / 1000)

    # 非底面原点、非正方形模型，控制图的生产变换必须补偿原点并保留朝向。
    mesh = GlbMesh(
        vertices=np.array(list(product([-0.3, 0.3], [0.25, 1.25], [-0.2, 0.2])), dtype=np.float32),
        triangles=np.array([[0, 1, 2]], dtype=np.int64),
    )
    captured = []
    monkeypatch.setattr(
        "app.domains.rendering.glb_rasterizer.rasterize_mesh_solid",
        lambda canvas, zbuffer, vertices, *args, **kwargs: captured.append(vertices),
    )
    _draw_furniture(
        None,
        [],
        replace(restored, items=[restored_lamp]),
        None,
        None,
        64,
        64,
        furniture_meshes={lamp.slot_id: mesh},
    )
    vertices = captured[0]
    assert vertices[:, 1].min() == pytest.approx(base / 1000)
    assert vertices[:, 1].max() == pytest.approx((base + lamp.height_mm) / 1000)
    s, c = abs(math.sin(math.radians(yaw))), abs(math.cos(math.radians(yaw)))
    expected_xz = (s * 0.3 + c * 0.2, c * 0.3 + s * 0.2)
    assert np.ptp(vertices[:, [0, 2]], axis=0) == pytest.approx(expected_xz)
    assert vertices.mean(axis=0) == pytest.approx(node["translation"])
    # glTF 代理的世界足迹必须与同一 SceneSpec 的控制图足迹一致。
    _, qy, _, qw = node["rotation"]
    cosine, sine = 1 - 2 * qy * qy, 2 * qy * qw
    sx, _, sz = node["scale"]
    proxy_xz = [abs(cosine) * sx + abs(sine) * sz, abs(sine) * sx + abs(cosine) * sz]
    assert proxy_xz == pytest.approx(expected_xz)
    from shapely.geometry import MultiPoint

    cx, _, cz = node["translation"]
    corners = [
        (cx + cosine * x + sine * z, cz - sine * x + cosine * z)
        for x, z in product([-sx / 2, sx / 2], [-sz / 2, sz / 2])
    ]
    assert (
        MultiPoint(corners).convex_hull.hausdorff_distance(
            MultiPoint(vertices[:, [0, 2]]).convex_hull,
        )
        < 1e-6
    )
