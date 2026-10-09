"""L 型实际轮廓、地毯覆盖和模型感知入口回归。"""

import pytest
from shapely.geometry import Point

from app.domains.rendering import layout_model as f
from app.domains.rendering.sofa_geometry import SofaGeometry


def shape(side="left"):
    return SofaGeometry(
        chaise_side=side,
        source_ref="fixture:sofa-review",
        revision="1",
        confirmed=True,
        width_mm=2800,
        depth_mm=1700,
        height_mm=900,
        main_depth_mm=900,
        chaise_width_mm=900,
    )


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("yaw", [0, 90, 180, 270])
def test_l_shape_has_real_notch(side, yaw):
    import math

    item = f.FurnitureItem(
        "s",
        "沙发",
        "primary",
        0,
        0,
        2800,
        1700,
        900,
        yaw,
        required_category="sofa",
        sofa_geometry=shape(side),
    )
    footprint = f.item_polygon(item)
    assert footprint.area == pytest.approx(2800 * 900 + 900 * 800)
    u, v = (-700 if side == "left" else 700), 450
    a = math.radians(yaw)
    assert not footprint.covers(
        Point(-math.sin(a) * u + math.cos(a) * v, math.cos(a) * u + math.sin(a) * v)
    )


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("yaw", [0, 90, 180, 270])
def test_instance_sofa_faces_preserve_notch(monkeypatch, side, yaw):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    from app.domains.rendering import instance_map as im

    item = f.FurnitureItem(
        "s",
        "沙发",
        "primary",
        200,
        300,
        2800,
        1700,
        900,
        yaw,
        required_category="sofa",
        sofa_geometry=shape(side),
        base_elevation_mm=100,
    )
    faces = []
    monkeypatch.setattr(im, "_raster_triangle", lambda c, z, tri, *args: faces.append(tri))
    im._raster_furniture(None, [], item, 1200, 2300, (1, 2, 3), None, None, 100, 100)
    assert len(faces) == 16  # 四个顶面三角形、六个侧面各两个三角形。
    top_faces = [tri for tri in faces if all(v[1] == 1.0 for v in tri)]
    assert len(top_faces) == 4
    top = unary_union(
        [Polygon([(v[0] * 1000 - 1200, v[2] * 1000 - 2300) for v in tri]) for tri in top_faces]
    )
    assert top.symmetric_difference(f.item_polygon(item)).area < 0.001
