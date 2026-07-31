from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RasterCanvas,
    RoomGeometry,
    SpatialModel,
)
from app.domains.rendering.furniture_layout import solve_room_layout
from app.domains.rendering.semantic_map import (
    PALETTE,
    _dilate_black,
)
from app.domains.rendering.semantic_map import (
    build_solid_canvas as _build_solid_canvas,
)
from app.domains.rendering.semantic_map import (
    render_room_solid as _render_room_solid,
)

_CAMERA_KWARGS: dict[str, object] = {
    "camera_xy": ((375.0, 375.0), (2000.0, 2000.0)),
    "camera_eye_height_m": 1.5,
    "camera_target_height_m": 1.2,
    "camera_fov_horizontal_deg": 74.0,
}


def build_solid_canvas(*args: object, **kwargs: object) -> RasterCanvas | None:
    for key, value in _CAMERA_KWARGS.items():
        kwargs.setdefault(key, value)
    return _build_solid_canvas(*args, **kwargs)  # type: ignore[arg-type]


def render_room_solid(*args: object, **kwargs: object) -> bytes | None:
    for key, value in _CAMERA_KWARGS.items():
        kwargs.setdefault(key, value)
    return _render_room_solid(*args, **kwargs)  # type: ignore[arg-type]


def _square_room(size: float = 4000.0) -> RoomGeometry:
    return RoomGeometry(
        id="r", name="客厅", room_type="living_room", area=16.0,
        polygon=[Point2D(0, 0), Point2D(size, 0), Point2D(size, size), Point2D(0, size)],
    )


def _model(door: bool = True, window: bool = True) -> SpatialModel:
    # 与 test_semantic_map 同布局:相机落左下角,远墙为顶(y=4000)与右(x=4000)
    openings: list[OpeningGeometry] = []
    if door:
        openings.append(OpeningGeometry(
            id="d", kind="door", points=[Point2D(4000, 1000), Point2D(4000, 2200)], host_ids=[]
        ))
    if window:
        openings.append(OpeningGeometry(
            id="w", kind="window", points=[Point2D(1000, 4000), Point2D(2200, 4000)], host_ids=[]
        ))
    return SpatialModel(
        rooms=[_square_room()], walls=[], openings=openings, structural_elements=[]
    )


def _count_black(canvas: RasterCanvas) -> int:
    total = 0
    for y in range(canvas.height):
        for x in range(canvas.width):
            index = (y * canvas.width + x) * 3
            if canvas.pixels[index : index + 3] == bytearray((0, 0, 0)):
                total += 1
    return total


def test_render_room_solid_returns_png() -> None:
    png = render_room_solid(_model(), "living_room", 128, 128)
    assert png is not None
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


def test_render_room_solid_none_when_no_room() -> None:
    empty = SpatialModel(rooms=[], walls=[], openings=[], structural_elements=[])
    assert render_room_solid(empty, "x", 64, 64) is None


def test_door_filled_window_outlined() -> None:
    # 门=实心黑块(远超线宽像素量级),窗=描边框(黑量与纯线稿同级)
    base = _count_black(build_solid_canvas(_model(door=False, window=False),
                                           "living_room", 128, 128))
    with_window = _count_black(build_solid_canvas(_model(door=False, window=True),
                                                  "living_room", 128, 128))
    with_door = _count_black(build_solid_canvas(_model(door=True, window=False),
                                                "living_room", 128, 128))
    window_delta = with_window - base
    door_delta = with_door - base
    assert window_delta > 0  # 窗描边有增量
    assert door_delta > window_delta * 3  # 门实心填充远大于窗描边增量


def test_floor_window_whitebox_regression_uses_snapshot_height() -> None:
    room = _square_room()
    default_window = OpeningGeometry(
        id="w",
        kind="window",
        points=[Point2D(1000, 4000), Point2D(3000, 4000)],
        host_ids=[],
    )
    floor_window = OpeningGeometry(
        id="w",
        kind="window",
        points=default_window.points,
        host_ids=[],
        raw_type="FloorWindow",
        subtype="FloorWindow",
        sill_mm=0.0,
        head_mm=2300.0,
    )
    default_canvas = build_solid_canvas(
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
    floor_canvas = build_solid_canvas(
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

    assert bytes(floor_canvas.pixels) != bytes(default_canvas.pixels)
    assert _count_black(floor_canvas) > _count_black(default_canvas)


def test_no_semantic_colors_in_solid() -> None:
    # solid 是黑白控制图:不得混入语义色板颜色(门蓝/窗绿/地棕)
    canvas = build_solid_canvas(_model(), "living_room", 128, 128)
    semantic_colors = {PALETTE["door"], PALETTE["window"], PALETTE["floor"], PALETTE["wall"]}
    for y in range(canvas.height):
        for x in range(canvas.width):
            index = (y * canvas.width + x) * 3
            pixel = tuple(canvas.pixels[index : index + 3])
            assert pixel not in semantic_colors


def test_palette_untouched_by_solid_render() -> None:
    before = dict(PALETTE)
    render_room_solid(_model(), "living_room", 96, 96)
    assert PALETTE == before


def test_dilate_black_grows_stroke() -> None:
    canvas = RasterCanvas(5, 5, (255, 255, 255))
    canvas.set_pixel(2, 2, (0, 0, 0))
    _dilate_black(canvas, radius=1)
    for y in range(1, 4):
        for x in range(1, 4):
            index = (y * 5 + x) * 3
            assert canvas.pixels[index] == 0
    assert canvas.pixels[0] == 255  # 角落仍白


# ---- LI-4 硬约束 spike: 家具体块进 solid 控制图 ----


def _living_layout():
    return solve_room_layout(_square_room(), "h", room_label="客厅")


def _count_gray(canvas: RasterCanvas) -> int:
    total = 0
    for y in range(canvas.height):
        for x in range(canvas.width):
            index = (y * canvas.width + x) * 3
            if tuple(canvas.pixels[index : index + 3]) == (128, 128, 128):
                total += 1
    return total


def test_furniture_none_is_byte_identical_to_no_furniture() -> None:
    # 默认 none: OPT4-2 定稿配方逐字节不变(传布局但不画)
    without = build_solid_canvas(_model(), "living_room", 128, 128)
    with_none = build_solid_canvas(
        _model(), "living_room", 128, 128,
        furniture_layout=_living_layout(), furniture_style="none",
    )
    assert bytes(without.pixels) == bytes(with_none.pixels)


def test_furniture_footprint_adds_strokes() -> None:
    base = _count_black(build_solid_canvas(_model(), "living_room", 128, 128))
    foot = _count_black(build_solid_canvas(
        _model(), "living_room", 128, 128,
        furniture_layout=_living_layout(), furniture_style="footprint",
    ))
    assert foot > base  # 家具地面占位框描边增加黑像素


def test_furniture_wireframe_denser_than_footprint() -> None:
    layout = _living_layout()
    foot = _count_black(build_solid_canvas(
        _model(), "living_room", 128, 128,
        furniture_layout=layout, furniture_style="footprint",
    ))
    wire = _count_black(build_solid_canvas(
        _model(), "living_room", 128, 128,
        furniture_layout=layout, furniture_style="wireframe",
    ))
    assert wire > foot  # 3D 盒线框(顶边+竖边)比纯底框密


def test_furniture_filled_paints_gray_faces() -> None:
    none_gray = _count_gray(build_solid_canvas(_model(), "living_room", 128, 128))
    filled_gray = _count_gray(build_solid_canvas(
        _model(), "living_room", 128, 128,
        furniture_layout=_living_layout(), furniture_style="filled",
    ))
    assert none_gray == 0 and filled_gray > 0  # filled 画出灰家具面(区别门实心黑)
