"""家具实例图(设计 §7.3.3 / 阶段 A Task A5)。

每件家具分配稳定唯一 24-bit RGB ID 色,复用 semantic_map 的同一相机
(camera_for_room/camera_basis)与同一逐像素 z-buffer 光栅化流程,输出无光照、
无抗锯齿、无色彩映射的无损 PNG,并同步产出 RGB→slot 映射、每实例屏幕 bbox、
可见像素数与遮挡比例。

为何实例图默认不发主模型、仅用于质检与局部修复定位:主模型输入(白模/semantic)
已承担空间与语义表达,实例图的价值在机器可读而非模型可读——质检阶段按
color_to_slot 反查"哪件家具缺失/错位"(可见像素为 0 或 bbox 漂移即告警),
局部修复时按 bbox/掩码圈定重绘区域,避免整图重绘。把这张高饱和纯色图塞进
主模型只会增加被误读为材质色的风险,故 delivery 语义为 quality_only。

遮挡比例口径(首版简化估算,见 render_instance_map docstring):
把全部实例盒子先绘入一张"理想"参考画布(共享 z-buffer、但不含房间外壳),
得到每件家具"若无房间外壳遮挡时的自遮挡后可见像素" ideal_visible;
正式画布与理想画布共享同一相机/同一 z-buffer 语义,故家具互遮在两图中一致,
像素差 = 房间外壳(墙/地/顶/门窗)遮挡 + 画幅裁剪。
occlusion_ratio = 1 - visible / ideal_visible(ideal_visible=0 时记 1)。
家具之间的互遮不计入(两画布都有,差为 0)——实例图首要质检问题是
"家具被墙挡住/摆出画幅而缺失",互遮属正常透视,误报比漏报更有害。
"""

import hashlib
from dataclasses import dataclass

from app.domains.rendering.control_maps import RasterCanvas, SpatialModel, select_target_room
from app.domains.rendering.furniture_layout import FurnitureItem, FurnitureLayout
from app.domains.rendering.perspective import (
    Camera,
    CameraXY,
    Vec3,
    camera_basis,
    camera_for_room,
)
from app.domains.rendering.semantic_map import (
    _assemble_faces,
    _furniture_footprint,
    _raster_triangle,
    _to_world,
)

# 实例图背景:黑。24-bit ID 色空间排除背景色,黑色像素恒等于"无实例",
# 反查 color_to_slot 未命中即背景,无需额外透明通道(PNG 保持 RGB8 无损)。
_BACKGROUND = (0, 0, 0)


@dataclass(frozen=True)
class InstanceRecord:
    """单件家具在实例图中的身份与屏幕统计。color 由 slot_id 派生,与位置无关。"""

    slot_id: str
    name: str
    role: str
    color: tuple[int, int, int]  # 该实例唯一 24-bit RGB
    bbox: tuple[int, int, int, int] | None  # 屏幕 x1,y1,x2,y2(可见时;无可见像素为 None)
    visible_pixels: int
    occlusion_ratio: float  # 0~1,被房间外壳/画幅裁剪遮挡占"应可见像素"的比例


@dataclass(frozen=True)
class InstanceMapResult:
    png_bytes: bytes
    width: int
    height: int
    instances: tuple[InstanceRecord, ...]
    color_to_slot: dict[tuple[int, int, int], str]


def instance_color(slot_id: str) -> tuple[int, int, int]:
    """slot_id → 稳定唯一 24-bit RGB:sha256 摘要前 3 字节。

    确定性(同 slot_id 恒同色、跨进程/跨版本一致)且与布局位置、渲染批次无关——
    身份绑定 slot。背景黑保留给"无实例",恒替换为 (0,0,1)(sha256 空间下
    实例色碰撞概率 ~n²/2²⁵,户型家具量级可忽略)。
    """
    digest = hashlib.sha256(slot_id.encode("utf-8")).digest()
    color = (digest[0], digest[1], digest[2])
    return (0, 0, 1) if color == _BACKGROUND else color


def render_instance_map(
    model: SpatialModel,
    room_type: str,
    layout: FurnitureLayout,
    width: int,
    height: int,
    ceiling_height: float = 2.8,
    room_id: str | None = None,
    camera_xy: CameraXY | None = None,
) -> InstanceMapResult | None:
    """目标房间家具实例图 + 每实例统计。找不到目标房间返回 None(与其余渲染器同语义)。

    流程:房间外壳(地/顶/墙/门窗片)先进 z-buffer(不上色,仅供遮挡判定)
    → 全部实例盒子绘入"理想"参考画布(无外壳,统计 ideal_visible)
    → 外壳入正式 z-buffer 后逐实例以其 ID 色光栅化盒子(顶面+4侧面)
    → 按色扫描统计 visible_pixels/bbox/occlusion_ratio。
    """
    room = select_target_room(model.rooms, room_id, room_type)
    if room is None:
        return None
    camera = camera_for_room(room, width, height, eye_height=1.5, override_xy=camera_xy)
    basis = camera_basis(camera)
    origin_x, origin_y = layout.origin_world_x, layout.origin_world_y

    # 理想参考:无房间外壳,仅实例互遮。与正式渲染同相机/同 z-buffer 语义,
    # 差值即房间外壳遮挡 + 画幅裁剪(口径见模块 docstring)。
    ideal_canvas = RasterCanvas(width, height, _BACKGROUND)
    ideal_zbuffer = [0.0] * (width * height)
    for item in layout.items:
        _raster_furniture(
            ideal_canvas, ideal_zbuffer, item, origin_x, origin_y,
            instance_color(item.slot_id), camera, basis, width, height,
        )
    ideal_visible = {
        item.slot_id: _color_stats(ideal_canvas, instance_color(item.slot_id))[0]
        for item in layout.items
    }

    # 正式渲染:外壳先进 z-buffer(颜色不上画布,背景恒黑,仅家具上色)
    canvas = RasterCanvas(width, height, _BACKGROUND)
    zbuffer = [0.0] * (width * height)
    for tri, _color, _is_opening in _assemble_faces(model, room, ceiling_height):
        _raster_triangle(
            canvas, zbuffer, tri, _BACKGROUND, camera, basis, width, height
        )
    for item in layout.items:
        _raster_furniture(
            canvas, zbuffer, item, origin_x, origin_y,
            instance_color(item.slot_id), camera, basis, width, height,
        )

    records: list[InstanceRecord] = []
    color_to_slot: dict[tuple[int, int, int], str] = {}
    for item in layout.items:
        color = instance_color(item.slot_id)
        color_to_slot[color] = item.slot_id
        visible, bbox = _color_stats(canvas, color)
        ideal = ideal_visible[item.slot_id]
        occlusion = 1.0 - visible / ideal if ideal > 0 else 1.0
        records.append(
            InstanceRecord(
                slot_id=item.slot_id,
                name=item.name,
                role=item.role,
                color=color,
                bbox=bbox,
                visible_pixels=visible,
                occlusion_ratio=occlusion,
            )
        )

    return InstanceMapResult(
        png_bytes=canvas.to_png(),
        width=width,
        height=height,
        instances=tuple(records),
        color_to_slot=color_to_slot,
    )


def _raster_furniture(
    canvas: RasterCanvas,
    zbuffer: list[float],
    item: FurnitureItem,
    origin_x: float,
    origin_y: float,
    color: tuple[int, int, int],
    camera: Camera,
    basis: tuple[Vec3, Vec3, Vec3],
    width: int,
    height: int,
) -> None:
    """单件家具盒子(顶面+4侧面)以实例色光栅化,共享 z-buffer 实现遮挡。

    面片装配与 _fill_furniture_box 一致,但颜色逐实例:_fill_furniture_box
    内部写死灰色,故在此重组 base/top 后逐面调用 _raster_triangle。
    """
    foot = _furniture_footprint(item, origin_x, origin_y)
    base = [_to_world(p, 0.0) for p in foot]
    top = [_to_world(p, item.height_mm / 1000) for p in foot]
    faces = [(top[0], top[1], top[2]), (top[0], top[2], top[3])]
    for i in range(4):
        j = (i + 1) % 4
        faces.append((base[i], base[j], top[j]))
        faces.append((base[i], top[j], top[i]))
    for tri in faces:
        _raster_triangle(canvas, zbuffer, tri, color, camera, basis, width, height)


def _color_stats(
    canvas: RasterCanvas, color: tuple[int, int, int]
) -> tuple[int, tuple[int, int, int, int] | None]:
    """该色像素数 + 屏幕 bbox(x1,y1,x2,y2 含端点);无可见像素返回 (0, None)。"""
    target = bytes(color)
    pixels = canvas.pixels
    count = 0
    min_x, min_y = canvas.width, canvas.height
    max_x, max_y = -1, -1
    for y in range(canvas.height):
        row = y * canvas.width * 3
        for x in range(canvas.width):
            offset = row + x * 3
            if pixels[offset:offset + 3] == target:
                count += 1
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
    if count == 0:
        return 0, None
    return count, (min_x, min_y, max_x, max_y)
