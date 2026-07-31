from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RasterCanvas,
    RoomGeometry,
    SpatialModel,
)
from app.domains.rendering.furniture_layout import FurnitureItem, solve_room_layout
from app.domains.rendering.semantic_map import (
    PALETTE,
    SEMANTIC_PALETTE_V1,
    SEMANTIC_PALETTE_V2,
    _clip_near_polygon,
    _clip_near_segment,
    _fill_triangle,
    _furniture_proxy_boxes,
    _furniture_proxy_boxes_v3,
    _semantic_footprints,
    _semantic_furniture_color,
    _triangulate,
)
from app.domains.rendering.semantic_map import (
    build_semantic_canvas as _build_semantic_canvas,
)
from app.domains.rendering.semantic_map import (
    render_room_semantic as _render_room_semantic,
)

_CAMERA_KWARGS: dict[str, object] = {
    "camera_xy": ((375.0, 375.0), (2000.0, 2000.0)),
    "camera_eye_height_m": 1.5,
    "camera_target_height_m": 1.2,
    "camera_fov_horizontal_deg": 74.0,
}


def build_semantic_canvas(*args: object, **kwargs: object) -> RasterCanvas | None:
    for key, value in _CAMERA_KWARGS.items():
        kwargs.setdefault(key, value)
    return _build_semantic_canvas(*args, **kwargs)  # type: ignore[arg-type]


def render_room_semantic(*args: object, **kwargs: object) -> bytes | None:
    for key, value in _CAMERA_KWARGS.items():
        kwargs.setdefault(key, value)
    return _render_room_semantic(*args, **kwargs)  # type: ignore[arg-type]


def _square_room(size: float = 4000.0) -> RoomGeometry:
    return RoomGeometry(
        id="r", name="客厅", room_type="living_room", area=16.0,
        polygon=[Point2D(0, 0), Point2D(size, 0), Point2D(size, size), Point2D(0, size)],
    )


def _model_with_far_wall_openings() -> SpatialModel:
    # 相机对称方形房落在左下角,远墙为顶(z=4000)与右(x=4000)——开口置于此二墙方可见
    room = _square_room()
    door = OpeningGeometry(
        id="d", kind="door", points=[Point2D(4000, 1000), Point2D(4000, 2200)], host_ids=[]
    )
    window = OpeningGeometry(
        id="w", kind="window", points=[Point2D(1000, 4000), Point2D(2200, 4000)], host_ids=[]
    )
    return SpatialModel(rooms=[room], walls=[], openings=[door, window], structural_elements=[])


def _pixel(canvas: RasterCanvas, x: int, y: int) -> tuple[int, int, int]:
    index = (y * canvas.width + x) * 3
    return tuple(canvas.pixels[index : index + 3])


def _color_pixels(canvas: RasterCanvas, color: tuple[int, int, int]) -> list[tuple[int, int]]:
    found = []
    for y in range(canvas.height):
        for x in range(canvas.width):
            if _pixel(canvas, x, y) == color:
                found.append((x, y))
    return found


def test_render_room_semantic_returns_png() -> None:
    png = render_room_semantic(_model_with_far_wall_openings(), "living_room", 128, 128)
    assert png is not None
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


def test_render_room_semantic_none_when_no_room() -> None:
    empty = SpatialModel(rooms=[], walls=[], openings=[], structural_elements=[])
    assert render_room_semantic(empty, "x", 64, 64) is None


def test_semantic_furniture_control_paints_furniture_palette() -> None:
    model = _model_with_far_wall_openings()
    room = model.rooms[0]
    layout = solve_room_layout(room, "layout-hash", room_label=room.name)
    canvas = build_semantic_canvas(
        model,
        "living_room",
        128,
        128,
        furniture_layout=layout,
        furniture_style="filled",
    )
    assert canvas is not None
    furniture_color = bytearray(PALETTE["furniture"])
    assert any(
        canvas.pixels[index : index + 3] == furniture_color
        for index in range(0, len(canvas.pixels), 3)
    )


def test_bathroom_fixture_semantic_colors_are_distinct() -> None:
    colors = {
        _semantic_furniture_color("马桶"),
        _semantic_furniture_color("洗手台"),
        _semantic_furniture_color("淋浴"),
    }
    assert len(colors) == 3
    assert colors.isdisjoint(
        {PALETTE["door"], PALETTE["window"], PALETTE["wall"], PALETTE["furniture"]}
    )


def test_versioned_filled_styles_use_fixture_palette_while_legacy_replays_generic() -> None:
    model = _model_with_far_wall_openings()
    layout = solve_room_layout(
        model.rooms[0], "layout-hash", room_label="卫生间"
    )
    legacy = build_semantic_canvas(
        model,
        "living_room",
        128,
        128,
        furniture_layout=layout,
        furniture_style="filled",
    )
    current_v2 = build_semantic_canvas(
        model,
        "living_room",
        128,
        128,
        furniture_layout=layout,
        furniture_style="filled_v2",
    )
    current_v3 = build_semantic_canvas(
        model,
        "living_room",
        128,
        128,
        furniture_layout=layout,
        furniture_style="filled_v3",
    )
    assert legacy is not None and current_v2 is not None and current_v3 is not None
    fixture_colors = {
        PALETTE["furniture_toilet"],
        PALETTE["furniture_washbasin"],
        PALETTE["furniture_shower"],
    }
    assert not any(_color_pixels(legacy, color) for color in fixture_colors)
    assert any(_color_pixels(current_v2, color) for color in fixture_colors)
    assert any(_color_pixels(current_v3, color) for color in fixture_colors)


def test_palette_v2_distinguishes_bedroom_furniture_while_v1_replays_generic() -> None:
    model = _model_with_far_wall_openings()
    layout = solve_room_layout(
        model.rooms[0], "layout-hash", room_label="主卧"
    )
    legacy = build_semantic_canvas(
        model,
        "living_room",
        256,
        256,
        furniture_layout=layout,
        furniture_style="filled_v3",
        semantic_palette_version=SEMANTIC_PALETTE_V1,
    )
    current = build_semantic_canvas(
        model,
        "living_room",
        256,
        256,
        furniture_layout=layout,
        furniture_style="filled_v3",
        semantic_palette_version=SEMANTIC_PALETTE_V2,
    )

    assert legacy is not None and current is not None
    category_colors = {
        _semantic_furniture_color("床", SEMANTIC_PALETTE_V2),
        _semantic_furniture_color("床头柜", SEMANTIC_PALETTE_V2),
        _semantic_furniture_color("衣柜", SEMANTIC_PALETTE_V2),
    }
    assert len(category_colors) == 3
    # 默认测试机位可能让部分代理被完整遮挡；可见家具必须使用类别色，且 v2
    # 不再回退通用紫色。三件家具的映射本身在上一断言中保证互异。
    assert any(_color_pixels(current, color) for color in category_colors)
    assert not _color_pixels(current, PALETTE["furniture"])
    assert not any(_color_pixels(legacy, color) for color in category_colors)
    assert _color_pixels(legacy, PALETTE["furniture"])


def test_semantic_footprint_uses_category_outlines_without_filled_proxy_volume() -> None:
    model = _model_with_far_wall_openings()
    layout = solve_room_layout(model.rooms[0], "layout-hash", room_label="客餐厅")
    footprint = build_semantic_canvas(
        model,
        "living_room",
        256,
        256,
        furniture_layout=layout,
        furniture_style="semantic_footprint_v1",
        semantic_palette_version=SEMANTIC_PALETTE_V2,
    )
    filled = build_semantic_canvas(
        model,
        "living_room",
        256,
        256,
        furniture_layout=layout,
        furniture_style="filled_v3",
        semantic_palette_version=SEMANTIC_PALETTE_V2,
    )

    assert footprint is not None and filled is not None
    furniture_colors = {
        _semantic_furniture_color(item.name, SEMANTIC_PALETTE_V2)
        for item in layout.items
    }
    footprint_pixels = sum(
        len(_color_pixels(footprint, color)) for color in furniture_colors
    )
    filled_pixels = sum(len(_color_pixels(filled, color)) for color in furniture_colors)
    assert footprint_pixels > 0
    assert footprint_pixels < filled_pixels


def test_semantic_dining_footprint_separates_table_and_four_chairs() -> None:
    dining = FurnitureItem(
        slot_id="living:central:0",
        name="餐桌",
        role="central",
        x_mm=2000.0,
        y_mm=1500.0,
        width_mm=1400,
        depth_mm=800,
        height_mm=750,
        orientation_deg=0.0,
    )

    footprints = _semantic_footprints(dining, 0.0, 0.0)

    assert len(footprints) == 5
    bounds = [
        (
            min(point.x for point in polygon),
            min(point.y for point in polygon),
            max(point.x for point in polygon),
            max(point.y for point in polygon),
        )
        for polygon in footprints
    ]
    table = bounds[0]
    for chair in bounds[1:]:
        assert (
            chair[2] < table[0]
            or chair[0] > table[2]
            or chair[3] < table[1]
            or chair[1] > table[3]
        )


def test_shower_filled_proxy_is_open_frame_not_opaque_volume() -> None:
    item = solve_room_layout(
        _square_room(), "layout-hash", room_label="卫生间"
    ).items
    shower = next(furniture for furniture in item if furniture.name == "淋浴")
    proxies = _furniture_proxy_boxes(shower)
    proxy_volume = sum(
        width * depth * height
        for width, depth, _base, height, _front, _tangent in proxies
    )
    opaque_volume = shower.width_mm * shower.depth_mm * shower.height_mm
    assert len(proxies) > 1
    assert proxy_volume < opaque_volume * 0.1


def test_filled_v3_bed_proxy_encodes_headboard_direction_without_changing_v2() -> None:
    bed = FurnitureItem(
        slot_id="bedroom:primary:0",
        name="床",
        role="primary",
        x_mm=1800.0,
        y_mm=2200.0,
        width_mm=1800,
        depth_mm=2000,
        height_mm=500,
        orientation_deg=0.0,
    )

    legacy = _furniture_proxy_boxes(bed)
    current = _furniture_proxy_boxes_v3(bed)

    assert len(legacy) == 1
    assert len(current) == 3
    platform, mattress, headboard = current
    assert platform[:2] == (1800.0, 2000.0)
    assert mattress[2] > 0  # 床垫位于床架之上
    assert headboard[1] < bed.depth_mm * 0.1  # 床头板是薄面，不是第二个大体块
    assert headboard[3] > bed.height_mm  # 高度足以在控制图中明确可见
    assert headboard[4] < 0  # 负 front_offset = 家具背面/床头方向


def test_semantic_palette_coverage() -> None:
    canvas = build_semantic_canvas(_model_with_far_wall_openings(), "living_room", 128, 128)
    for name in ("floor", "ceiling", "wall", "door", "window"):
        assert _color_pixels(canvas, PALETTE[name]), f"{name} not rendered"


def test_floor_window_visual_regression_uses_snapshot_height() -> None:
    room = _square_room()
    default_window = OpeningGeometry(
        id="window",
        kind="window",
        points=[Point2D(1000, 4000), Point2D(3000, 4000)],
        host_ids=[],
    )
    floor_window = OpeningGeometry(
        id="window",
        kind="window",
        points=default_window.points,
        host_ids=[],
        raw_type="FloorWindow",
        subtype="FloorWindow",
        sill_mm=0.0,
        head_mm=2300.0,
    )
    default_canvas = build_semantic_canvas(
        SpatialModel(
            rooms=[room],
            walls=[],
            openings=[default_window],
            structural_elements=[],
        ),
        "living_room",
        256,
        256,
    )
    floor_canvas = build_semantic_canvas(
        SpatialModel(
            rooms=[room],
            walls=[],
            openings=[floor_window],
            structural_elements=[],
        ),
        "living_room",
        256,
        256,
    )

    default_pixels = _color_pixels(default_canvas, PALETTE["window"])
    floor_pixels = _color_pixels(floor_canvas, PALETTE["window"])
    assert default_pixels
    assert len(floor_pixels) > len(default_pixels) * 1.4
    assert min(y for _, y in floor_pixels) <= min(y for _, y in default_pixels)
    assert max(y for _, y in floor_pixels) > max(y for _, y in default_pixels)


def test_floor_renders_below_ceiling_in_image() -> None:
    canvas = build_semantic_canvas(_model_with_far_wall_openings(), "living_room", 128, 128)
    floor_ys = [y for _, y in _color_pixels(canvas, PALETTE["floor"])]
    ceiling_ys = [y for _, y in _color_pixels(canvas, PALETTE["ceiling"])]
    # 地面在画幅下方(py 更大),天花在上方——语义方位正确
    assert sum(floor_ys) / len(floor_ys) > sum(ceiling_ys) / len(ceiling_ys)


def test_l_shape_floor_triangulates_and_renders() -> None:
    # 凹口在左下(耳切必须正确,扇形会画错)
    l_room = RoomGeometry(
        id="L", name="客厅", room_type="living_room", area=27.0,
        polygon=[
            Point2D(3000, 0), Point2D(6000, 0), Point2D(6000, 6000),
            Point2D(0, 6000), Point2D(0, 3000), Point2D(3000, 3000),
        ],
    )
    model = SpatialModel(rooms=[l_room], walls=[], openings=[], structural_elements=[])
    canvas = build_semantic_canvas(
        model,
        "living_room",
        128,
        128,
        camera_xy=((5500.0, 500.0), (3000.0, 4000.0)),
    )
    assert canvas is not None
    assert _color_pixels(canvas, PALETTE["floor"])  # 地面渲染出(未崩溃、非空)


def test_opening_on_wall_centerline_renders_after_inset() -> None:
    # 真实数据形态:开口线段在墙中心线,落在房间内壁多边形之外(约半墙厚)。
    # 门在 y=4120(顶墙 y=4000 外 120mm);内插至内壁面后须显蓝色门(否则被墙遮挡)。
    room = RoomGeometry(
        id="r", name="客厅", room_type="living_room", area=24.0,
        polygon=[Point2D(0, 0), Point2D(6000, 0), Point2D(6000, 4000), Point2D(0, 4000)],
    )
    door = OpeningGeometry(
        id="d", kind="door", points=[Point2D(2000, 4120), Point2D(3500, 4120)], host_ids=[]
    )
    model = SpatialModel(rooms=[room], walls=[], openings=[door], structural_elements=[])
    canvas = build_semantic_canvas(model, "客厅", 256, 256)
    assert _color_pixels(canvas, PALETTE["door"])  # 墙外中心线的门经内插落在可见内壁


def test_zbuffer_defeats_draw_order() -> None:
    # z-buffer 正确性核心:近面覆盖远面,与绘制顺序无关(画家算法必错的用例)
    width = height = 20
    canvas = RasterCanvas(width, height, (255, 255, 255))
    zbuffer = [0.0] * (width * height)
    far = (255, 0, 0)
    near = (0, 255, 0)
    farther = (0, 0, 255)
    big = [(0.0, 0.0), (width, 0.0), (width / 2, height)]

    def tri(w: float):
        return [(big[0][0], big[0][1], w), (big[1][0], big[1][1], w), (big[2][0], big[2][1], w)]

    # 先远(w=1)后近(w=2):近覆盖
    _fill_triangle(canvas, zbuffer, *tri(1.0), far, width, height)
    _fill_triangle(canvas, zbuffer, *tri(2.0), near, width, height)
    assert _pixel(canvas, 10, 5) == near
    # 再画更远(w=0.5):z-test 拒绝,仍是近色(画家算法会覆成 farther)
    _fill_triangle(canvas, zbuffer, *tri(0.5), farther, width, height)
    assert _pixel(canvas, 10, 5) == near


def test_triangulate_square_is_two_triangles() -> None:
    tris = _triangulate(_square_room().polygon)
    assert len(tris) == 2
    assert set(i for t in tris for i in t) == {0, 1, 2, 3}


def test_triangulate_l_shape_conserves_vertices() -> None:
    l_polygon = [
        Point2D(3000, 0), Point2D(6000, 0), Point2D(6000, 6000),
        Point2D(0, 6000), Point2D(0, 3000), Point2D(3000, 3000),
    ]
    tris = _triangulate(l_polygon)
    assert len(tris) == 4  # n-2 for a 6-gon
    assert set(i for t in tris for i in t) == set(range(6))


def test_clip_near_polygon_straddling_triangle() -> None:
    near = 0.05
    # 一顶点在近平面之后(zc < near)
    triangle = [(0.0, 0.0, 1.0), (1.0, 0.0, 1.0), (0.5, 1.0, -0.5)]
    clipped = _clip_near_polygon(triangle, near)
    assert len(clipped) == 4  # 裁一个角 → 四边形
    assert all(vertex[2] >= near - 1e-9 for vertex in clipped)


def test_clip_near_segment_one_endpoint_behind() -> None:
    near = 0.05
    result = _clip_near_segment((0.0, 0.0, 1.0), (0.0, 0.0, -1.0), near)
    assert result is not None
    _, crossing = result
    assert abs(crossing[2] - near) < 1e-9


def test_clip_near_segment_fully_behind_is_none() -> None:
    assert _clip_near_segment((0.0, 0.0, -1.0), (0.0, 0.0, -2.0), 0.05) is None
