"""家具实例图渲染器测试(阶段 A / Task A5,设计 §7.3.3)。

钉住的契约:
- 颜色派生:同 slot_id 恒同色(重跑逐字节一致)、不同实例不同色、颜色非背景黑;
- 统计:可见实例 visible_pixels>0、bbox 在画布内且非空;color_to_slot 覆盖全部实例色;
- 输出:无损 PNG(PNG 魔数开头)、尺寸与请求一致;
- 遮挡:相机与家具沿同一轴线布置时,近处高柜挡住远处矮柜,
  后方实例 occlusion_ratio 严格大于前方,且前方≈0;
- 找不到目标房间 → None(与其余渲染器同语义,须两房间模型防 sole-room 回退)。

只依赖纯几何与纯函数,不触数据库/网络/供应商。
"""

import zlib

from app.domains.rendering.control_maps import Point2D, RoomGeometry, SpatialModel
from app.domains.rendering.furniture_layout import FurnitureItem, FurnitureLayout
from app.domains.rendering.instance_map import (
    InstanceMapResult,
    InstanceRecord,
    render_instance_map,
)
from app.domains.rendering.perspective import CameraXY

WIDTH = 128
HEIGHT = 128

# 固定机位:eye 与两件家具同在 y=2400 轴线上,正对远处矮柜(世界毫米)。
# 近处高柜(2200mm)挡在 eye 与矮柜之间 → 矮柜被完全遮挡;两件轮廓均留画幅内。
CAMERA_XY: CameraXY = ((500.0, 2400.0), (3800.0, 2400.0))


def _rect(x0: float, y0: float, x1: float, y1: float) -> list[Point2D]:
    return [Point2D(x0, y0), Point2D(x1, y0), Point2D(x1, y1), Point2D(x0, y1)]


def _spatial_model() -> SpatialModel:
    """两房间空间模型:客厅 4200x3600 + 卧室 3600x3000(mm),无墙/门窗。

    必须两房间:select_target_room 对单房间模型有 sole-room 回退,
    room_id 不存在时会静默返回唯一房间,钉不住"目标房间不存在 → None"。
    """
    living = RoomGeometry(
        id="room-living",
        name="客厅",
        room_type="living_room",
        area=15.12,
        polygon=_rect(0.0, 0.0, 4200.0, 3600.0),
    )
    bedroom = RoomGeometry(
        id="room-bedroom",
        name="卧室",
        room_type="bedroom",
        area=10.8,
        polygon=_rect(4200.0, 0.0, 7800.0, 3000.0),
    )
    return SpatialModel(rooms=[living, bedroom], walls=[], openings=[], structural_elements=[])


def _item(
    slot_id: str,
    name: str,
    role: str,
    x_mm: float,
    y_mm: float,
    width_mm: int,
    depth_mm: int,
    height_mm: int,
) -> FurnitureItem:
    return FurnitureItem(
        slot_id=slot_id, name=name, role=role, x_mm=x_mm, y_mm=y_mm,
        width_mm=width_mm, depth_mm=depth_mm, height_mm=height_mm,
        orientation_deg=0.0,
    )


def _layout_occluded_pair() -> FurnitureLayout:
    """一前一后沿视线轴布置:front 高柜(近)完全挡住 back 矮柜(远)。"""
    return FurnitureLayout(
        room_id="room-living",
        items=[
            _item("room-living:storage:0", "高柜", "storage",
                  x_mm=1600.0, y_mm=2400.0, width_mm=1600, depth_mm=600, height_mm=2200),
            _item("room-living:central:0", "矮柜", "central",
                  x_mm=3000.0, y_mm=2400.0, width_mm=800, depth_mm=500, height_mm=600),
        ],
        structure_hash="fixture-hash",
        origin_world_x=0.0,
        origin_world_y=0.0,
    )


def _layout_visible_pair() -> FurnitureLayout:
    """两件互不遮挡:仍同轴(与遮挡 fixture 可比),但 front 换矮柜,视线越过柜顶看到 back。"""
    return FurnitureLayout(
        room_id="room-living",
        items=[
            _item("room-living:storage:0", "矮柜", "storage",
                  x_mm=1600.0, y_mm=2400.0, width_mm=1600, depth_mm=600, height_mm=600),
            _item("room-living:central:0", "高柜", "central",
                  x_mm=3000.0, y_mm=2400.0, width_mm=800, depth_mm=500, height_mm=1200),
        ],
        structure_hash="fixture-hash",
        origin_world_x=0.0,
        origin_world_y=0.0,
    )


def _render(**overrides: object) -> InstanceMapResult:
    kwargs: dict[str, object] = {
        "model": _spatial_model(),
        "room_type": "living_room",
        "layout": _layout_occluded_pair(),
        "width": WIDTH,
        "height": HEIGHT,
        "room_id": "room-living",
        "camera_xy": CAMERA_XY,
        "camera_eye_height_m": 1.6,
        "camera_target_height_m": 1.0,
        "camera_fov_horizontal_deg": 65.0,
    }
    kwargs.update(overrides)
    result = render_instance_map(**kwargs)  # type: ignore[arg-type]
    assert result is not None
    return result


def _record(result: InstanceMapResult, slot_id: str) -> InstanceRecord:
    matches = [record for record in result.instances if record.slot_id == slot_id]
    assert len(matches) == 1, f"expected exactly one record for {slot_id}"
    return matches[0]


def _decode_png_pixels(png_bytes: bytes) -> tuple[int, int, list[tuple[int, int, int]]]:
    """最小 PNG 解码(filter 0,RGB8):返回 (width, height, 逐像素 RGB)。

    RasterCanvas.to_png 走 encode_rgb_png 恒输出 filter 0 行,测试只认这条路径;
    解码出的像素用于独立于实现核对 visible_pixels/bbox 统计口径。
    """
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    pos = 8
    width = height = 0
    idat = bytearray()
    while pos < len(png_bytes):
        length = int.from_bytes(png_bytes[pos:pos + 4], "big")
        chunk_type = png_bytes[pos + 4:pos + 8]
        data = png_bytes[pos + 8:pos + 8 + length]
        if chunk_type == b"IHDR":
            width = int.from_bytes(data[0:4], "big")
            height = int.from_bytes(data[4:8], "big")
            assert data[8] == 8 and data[9] == 2  # bit depth 8, color type RGB
        elif chunk_type == b"IDAT":
            idat.extend(data)
        pos += 8 + length + 4
    raw = zlib.decompress(bytes(idat))
    stride = width * 3
    pixels: list[tuple[int, int, int]] = []
    for row in range(height):
        base = row * (stride + 1)
        assert raw[base] == 0  # filter 0
        for x in range(width):
            offset = base + 1 + x * 3
            pixels.append((raw[offset], raw[offset + 1], raw[offset + 2]))
    return width, height, pixels


class TestColorDerivation:
    """稳定唯一 24-bit ID 色:同 slot 同色、异实例异色、非背景色。"""

    def test_distinct_colors_per_instance(self) -> None:
        result = _render()
        colors = [record.color for record in result.instances]
        assert len(set(colors)) == len(colors) == 2

    def test_colors_are_valid_24bit_and_not_background(self) -> None:
        result = _render()
        for record in result.instances:
            assert len(record.color) == 3
            assert all(0 <= channel <= 255 for channel in record.color)
            assert record.color != (0, 0, 0)

    def test_same_slot_id_same_color_across_runs(self) -> None:
        first = _render()
        second = _render()
        assert [r.color for r in first.instances] == [r.color for r in second.instances]

    def test_color_follows_slot_not_position(self) -> None:
        """同一 slot_id 的家具换位置后颜色不变(身份绑定 slot,不绑定几何)。"""
        near = _render()
        moved_layout = FurnitureLayout(
            room_id="room-living",
            items=[
                _item("room-living:storage:0", "高柜", "storage",
                      x_mm=1600.0, y_mm=1200.0, width_mm=1600, depth_mm=600, height_mm=2200),
                _item("room-living:central:0", "矮柜", "central",
                      x_mm=3000.0, y_mm=2400.0, width_mm=800, depth_mm=500, height_mm=600),
            ],
            structure_hash="fixture-hash",
            origin_world_x=0.0,
            origin_world_y=0.0,
        )
        moved = _render(layout=moved_layout)
        assert (
            _record(near, "room-living:storage:0").color
            == _record(moved, "room-living:storage:0").color
        )


class TestInstanceStats:
    """visible_pixels / bbox / color_to_slot 的统计口径(对照独立 PNG 解码)。"""

    def test_visible_front_instance_has_positive_pixels(self) -> None:
        result = _render()
        front = _record(result, "room-living:storage:0")
        assert front.visible_pixels > 0
        assert front.ideal_visible_pixels >= front.visible_pixels

    def test_bbox_within_canvas_and_non_empty_when_visible(self) -> None:
        result = _render()
        front = _record(result, "room-living:storage:0")
        assert front.bbox is not None
        x1, y1, x2, y2 = front.bbox
        assert 0 <= x1 <= x2 < result.width
        assert 0 <= y1 <= y2 < result.height

    def test_fully_occluded_instance_has_empty_bbox(self) -> None:
        result = _render()
        back = _record(result, "room-living:central:0")
        assert back.visible_pixels == 0
        assert back.bbox is None

    def test_color_to_slot_covers_all_instances_and_is_bijective(self) -> None:
        result = _render()
        expected = {record.color: record.slot_id for record in result.instances}
        assert result.color_to_slot == expected
        assert len(result.color_to_slot) == len(result.instances)

    def test_stats_match_independent_png_decode(self) -> None:
        """实现统计(visible_pixels/bbox)与测试侧独立解码的像素扫描一致。"""
        result = _render()
        width, height, pixels = _decode_png_pixels(result.png_bytes)
        assert (width, height) == (result.width, result.height)
        for record in result.instances:
            xs = [i % width for i, px in enumerate(pixels) if px == record.color]
            ys = [i // width for i, px in enumerate(pixels) if px == record.color]
            assert len(xs) == record.visible_pixels
            if not xs:
                assert record.bbox is None
            else:
                assert record.bbox == (min(xs), min(ys), max(xs), max(ys))


class TestPngOutput:
    """无损 PNG 契约:魔数、尺寸、无抗锯齿(图中颜色数 = 实例数 + 背景)。"""

    def test_png_bytes_have_png_magic(self) -> None:
        assert _render().png_bytes.startswith(b"\x89PNG\r\n\x1a\n")

    def test_reported_size_matches_request(self) -> None:
        result = _render()
        assert (result.width, result.height) == (WIDTH, HEIGHT)

    def test_no_antialiasing_flat_colors_only(self) -> None:
        """图中颜色恰好 = 可见实例色 + 背景黑(无渐变/无混合色,逐像素可反查)。

        用互不遮挡 fixture:遮挡 fixture 的近柜会铺满整个画幅(几何正确),
        钉不住"背景存在";互不遮挡时两实例与背景都在。
        """
        result = _render(layout=_layout_visible_pair())
        _, _, pixels = _decode_png_pixels(result.png_bytes)
        palette = set(pixels)
        expected = {record.color for record in result.instances}
        expected.add((0, 0, 0))
        assert palette == expected

    def test_deterministic_bytes_across_runs(self) -> None:
        assert _render().png_bytes == _render().png_bytes


class TestOcclusionRatio:
    """遮挡比例:沿视线一前一后,后方被挡实例 occlusion 严格高于前方(≈0)。"""

    def test_back_instance_more_occluded_than_front(self) -> None:
        result = _render()
        front = _record(result, "room-living:storage:0")
        back = _record(result, "room-living:central:0")
        assert 0.0 <= front.occlusion_ratio <= 1.0
        assert 0.0 <= back.occlusion_ratio <= 1.0
        assert back.occlusion_ratio > front.occlusion_ratio
        assert back.ideal_visible_pixels >= back.visible_pixels

    def test_front_instance_occlusion_is_zero(self) -> None:
        result = _render()
        front = _record(result, "room-living:storage:0")
        assert front.occlusion_ratio == 0.0

    def test_unoccluded_instances_have_zero_occlusion(self) -> None:
        """两件都完整可见时 occlusion_ratio 均为 0(口径:无遮挡 → 无高估)。"""
        result = _render(layout=_layout_visible_pair())
        for record in result.instances:
            assert record.visible_pixels > 0
            assert record.occlusion_ratio == 0.0


class TestMissingRoom:
    def test_returns_none_when_room_not_found(self) -> None:
        result = render_instance_map(
            _spatial_model(), "kitchen", _layout_occluded_pair(),
            WIDTH, HEIGHT, room_id="room-not-exist", camera_xy=CAMERA_XY,
            camera_eye_height_m=1.6,
            camera_target_height_m=1.0,
            camera_fov_horizontal_deg=65.0,
        )
        assert result is None
