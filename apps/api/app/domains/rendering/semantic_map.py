"""语义平涂控制图(OPT1-10 / 方案 S2)。

房间外壳面片化(地/天/墙/门窗)→ 相机空间 → 近平面裁剪 → 逐像素 z-buffer 光栅化
→ 固定语义配色 + 黑描边。放弃中心距画家算法(大面片互遮/相交面/非凸/跨近裁剪面会错序),
以逐像素深度缓冲定序。独立模块:perspective 提供相机/投影/边线复用,本模块只做光栅化。
"""

import math

from app.domains.rendering.control_maps import (
    Point2D,
    RasterCanvas,
    RoomGeometry,
    SpatialModel,
    opening_height_range_m,
    select_target_room,
)
from app.domains.rendering.layout_model import FurnitureItem, FurnitureLayout
from app.domains.rendering.perspective import (
    Camera,
    CameraXY,
    Vec3,
    build_room_edges,
    camera_basis,
    project_camera_space,
    to_camera_space,
)
from app.domains.rendering.room_openings import openings_for_room

SEMANTIC_PALETTE_V2 = "semantic-palette-v2"
SEMANTIC_PALETTE_VERSION = SEMANTIC_PALETTE_V2
SUPPORTED_SEMANTIC_PALETTE_VERSIONS = frozenset(
    {SEMANTIC_PALETTE_VERSION}
)

# 近裁剪面(相机前 5cm);更近的几何被裁掉,避免除零/翻转
_NEAR = 0.05
# 门窗片朝房间内侧(质心方向)内插量(m):真实数据的开口线段在墙中心线,约半墙厚
# (常见 120mm)落在房间内壁多边形之外——从室内看被墙遮挡而不显色。内插 150mm 使门窗
# 落在可见的内壁面(> 半墙厚 + 余量)。免去墙面开洞的多边形布尔,z-buffer 天然定序。
_OPENING_INSET_M = 0.15
# 门窗片深度测试偏置(相对):内插后门窗清晰位于墙前,此偏置为共面/近共面平局的余量保险。
_OPENING_DEPTH_BIAS = 1e-2
# 描边深度偏置:边线与自身面片共面时仍绘出,但被更近面片遮挡时不穿透
_OUTLINE_DEPTH_BIAS = 1e-3
# solid 消隐描边偏置:大于 _OUTLINE_DEPTH_BIAS 消除墙角共面平局抖动(虚线化),
# 仍小于 _OPENING_DEPTH_BIAS 不会透穿前景墙(OPT4-2 spike 实测取值)
_EDGE_DEPTH_BIAS = 5e-3
# 家具体块深度偏置(LI-4 硬约束 spike):家具在房间内、比后墙近,介于描边与门窗片之间,
# 被前景墙正常遮挡、不透穿。
_FURNITURE_DEPTH_BIAS = 8e-3
_CURRENT_FURNITURE_STYLE = "semantic_footprint_v1"

# 固定语义配色(门/窗沿用 control_maps 既有颜色语言)
PALETTE = {
    "background": (255, 255, 255),
    "floor": (205, 170, 125),
    "ceiling": (245, 245, 245),
    "wall": (185, 185, 185),
    "door": (40, 125, 255),
    # 窗用天空蓝/青(玻璃/天空联想),与门的纯蓝拉开、远离 green(易被读成挂画/绿植,spike 实测翻车)
    "window": (80, 200, 235),
    # 家具用紫色实体块,与门/窗/墙保持高区分度；只表达占位和体量,不是成图材质。
    "furniture": (170, 95, 210),
    # 卫浴洁具必须可按类别辨认，不能让生成模型仅凭三个同色盒体猜身份。
    "furniture_toilet": (225, 75, 140),
    "furniture_washbasin": (75, 180, 105),
    "furniture_shower": (240, 145, 55),
    # v2 常用家具类别色：同一空间内优先保证身份可分辨，避免多个同色代理盒在
    # semantic 图中连成一个无身份的大色块。颜色名称由下方映射同步提供给 Prompt。
    "furniture_bed": (165, 90, 215),
    "furniture_nightstand": (245, 195, 55),
    "furniture_wardrobe": (230, 95, 65),
    "furniture_sofa": (105, 90, 215),
    "furniture_coffee_table": (45, 175, 145),
    "furniture_tv_stand": (235, 135, 45),
    "furniture_dining_table": (145, 185, 65),
    "furniture_sideboard": (215, 75, 155),
    "furniture_desk": (190, 135, 45),
    "furniture_bookshelf": (205, 100, 45),
    "furniture_chair": (65, 165, 95),
    "furniture_cabinet": (210, 115, 55),
    "outline": (0, 0, 0),
}

_FURNITURE_STYLE_V2: dict[str, tuple[str, str]] = {
    "床": ("furniture_bed", "紫色"),
    "儿童床": ("furniture_bed", "紫色"),
    "床头柜": ("furniture_nightstand", "黄色"),
    "衣柜": ("furniture_wardrobe", "橙红色"),
    "沙发": ("furniture_sofa", "靛紫色"),
    "茶几": ("furniture_coffee_table", "青绿色"),
    "电视柜": ("furniture_tv_stand", "橙色"),
    "餐桌": ("furniture_dining_table", "黄绿色"),
    "餐边柜": ("furniture_sideboard", "玫红色"),
    "书桌": ("furniture_desk", "金棕色"),
    "书架": ("furniture_bookshelf", "棕橙色"),
    "座椅": ("furniture_chair", "绿色"),
    "橱柜": ("furniture_cabinet", "棕橙色"),
    "灶台": ("furniture_tv_stand", "橙色"),
    "水槽": ("furniture_coffee_table", "青绿色"),
    "鞋柜": ("furniture_cabinet", "棕橙色"),
    "挂衣架": ("furniture_wardrobe", "橙红色"),
    "储物柜": ("furniture_cabinet", "棕橙色"),
    "马桶": ("furniture_toilet", "粉红色"),
    "洗手台": ("furniture_washbasin", "绿色"),
    "淋浴": ("furniture_shower", "橙色"),
}

# 色板基础图例(自然语言),与 PALETTE 同源。家具类别对应关系由
# semantic_palette_legend() 按当前场景动态追加，避免把无关房间的全部家具词表塞进
# Prompt。**改 PALETTE 或 _FURNITURE_STYLE_V2 须同步检查此句。**
SEMANTIC_PALETTE_LEGEND = (
    "参考图为室内空间的语义分区图，颜色仅用于标注各部分的位置：浅棕色=地面、"
    "浅灰色=天花、中灰色=墙面、蓝色=门、天蓝色=窗（玻璃窗/开口，不是挂画或装饰）、"
    "粉红色=马桶、绿色=洗手台、橙色=淋浴区。"
    "请据此理解房间结构与门窗位置；"
    "实际效果图中门、窗及各表面应采用自然、常见的材质与颜色，"
    "不要把这些标注色当作材质本身的颜色（例如不要把门画成蓝色）。"
)

def _palette_assignments(names: list[str]) -> list[str]:
    return [f"{_furniture_style_v2(name)[1]}={name}" for name in names]


def _dining_table_boundary_note(
    names: list[str], furniture_items: list[FurnitureItem] | None = None,
) -> str:
    if "餐桌" not in names:
        return ""
    if furniture_items is not None and not any(
        item.name == "餐桌" and not item.group_id for item in furniture_items
    ):
        return ""
    scope = "仅对无组合信息的历史餐桌：" if furniture_items is not None else ""
    return scope + (
        "餐桌类别中的中央大轮廓表示桌体，周围小轮廓分别表示配套餐椅；"
        "桌体和每把餐椅都必须保持独立边界，不得合并或重叠。"
    )


def semantic_palette_legend(
    furniture_names: list[str] | None,
    *,
    version: str = SEMANTIC_PALETTE_VERSION,
    furniture_marker_style: str = "filled",
    real_geometry_names: list[str] | None = None,
    footprint_names: list[str] | None = None,
    furniture_items: list[FurnitureItem] | None = None,
) -> str:
    """返回与冻结 semantic palette 版本一致的 Prompt 图例。

    传入 real_geometry_names / footprint_names 时生成混合图例：真几何投影与
    平面落位轮廓分开声明，避免把已接入 ai_control 的实体几何说成粗线矩形。
    """
    if version != SEMANTIC_PALETTE_VERSION:
        raise ValueError(f"unsupported semantic palette version: {version}")
    real = list(dict.fromkeys(real_geometry_names or []))
    footprint = list(dict.fromkeys(footprint_names or []))
    if real_geometry_names is not None or footprint_names is not None:
        parts: list[str] = []
        if real:
            parts.append(
                "以下家具在图2中以真几何实体投影表示（彩色填充体量，不是线框占位），"
                "当前场景颜色对应关系："
                + "、".join(_palette_assignments(real))
                + "；每个色块的屏幕位置、朝向和体量就是对应家具的硬约束，"
                "不得互换或移动。"
            )
        if footprint:
            parts.append(
                "以下家具在图2中以彩色平面落位轮廓表示，当前场景颜色对应关系："
                + "、".join(_palette_assignments(footprint))
                + "；每个轮廓的位置、占地尺寸和旋转方向就是对应家具的落位约束，"
                "不得互换或移动；轮廓不是家具外观。"
            )
            parts.append(_dining_table_boundary_note(footprint, furniture_items))
        furniture_legend = "".join(part for part in parts if part)
        if not furniture_legend:
            furniture_legend = "家具使用按类别区分的彩色平面落位轮廓。"
        return SEMANTIC_PALETTE_LEGEND + furniture_legend

    names = list(dict.fromkeys(furniture_names or []))
    assignments = _palette_assignments(names)
    if assignments and furniture_marker_style == "footprint":
        furniture_legend = (
            "家具使用按类别区分的彩色平面落位轮廓，当前场景颜色对应关系："
            + "、".join(assignments)
            + "；每个轮廓的位置、占地尺寸和旋转方向就是对应家具的落位约束，"
            "不得互换或移动；轮廓不是家具外观。"
        )
        furniture_legend += _dining_table_boundary_note(names, furniture_items)
    elif assignments:
        furniture_legend = (
            "家具使用按类别区分的实体色块，当前场景颜色对应关系："
            + "、".join(assignments)
            + "；每个色块的屏幕位置、朝向和体量就是对应家具的硬约束，"
            "不得互换或移动。"
        )
    elif furniture_marker_style == "footprint":
        furniture_legend = "家具使用按类别区分的彩色平面落位轮廓。"
    else:
        furniture_legend = "紫色=通用家具占位实体。"
    return SEMANTIC_PALETTE_LEGEND + furniture_legend

_Tri = tuple[Vec3, Vec3, Vec3]
_WHITE = (255, 255, 255)
_BLACK = (0, 0, 0)


def control_camera_for_room(
    room: RoomGeometry,
    width: int,
    height: int,
    *,
    camera_xy: CameraXY | None = None,
    eye_height_m: float | None = None,
    target_height_m: float | None = None,
    fov_horizontal_deg: float | None = None,
) -> Camera:
    """从冻结的完整用户相机直接构建控制图相机，不做系统推导。"""
    if (
        camera_xy is None
        or eye_height_m is None
        or target_height_m is None
        or fov_horizontal_deg is None
    ):
        raise ValueError("控制图缺少冻结的完整用户相机")
    (eye_x, eye_z), (target_x, target_z) = camera_xy
    return Camera(
        eye=(eye_x / 1000, eye_height_m, eye_z / 1000),
        target=(target_x / 1000, target_height_m, target_z / 1000),
        up=(0.0, 1.0, 0.0),
        fov_horizontal_rad=math.radians(fov_horizontal_deg),
        width=width,
        height=height,
    )


def render_room_semantic(
    model: SpatialModel, room_type: str, width: int = 1280, height: int = 1280,
    ceiling_height: float = 2.8, room_id: str | None = None,
    camera_xy: CameraXY | None = None,
    furniture_layout: FurnitureLayout | None = None,
    furniture_style: str = _CURRENT_FURNITURE_STYLE,
    semantic_palette_version: str = SEMANTIC_PALETTE_VERSION,
    camera_eye_height_m: float | None = None,
    camera_target_height_m: float | None = None,
    camera_fov_horizontal_deg: float | None = None,
    furniture_meshes: dict[str, object] | None = None,
) -> bytes | None:
    """目标房间语义平涂 PNG。找不到目标房间返回 None(与 render_room_wireframe 同语义)。"""
    canvas = build_semantic_canvas(
        model,
        room_type,
        width,
        height,
        ceiling_height,
        room_id,
        camera_xy,
        furniture_layout,
        furniture_style,
        semantic_palette_version,
        camera_eye_height_m,
        camera_target_height_m,
        camera_fov_horizontal_deg,
        furniture_meshes=furniture_meshes,
    )
    if canvas is None:
        return None
    return canvas.to_png()


def build_semantic_canvas(
    model: SpatialModel, room_type: str, width: int, height: int,
    ceiling_height: float = 2.8, room_id: str | None = None,
    camera_xy: CameraXY | None = None,
    furniture_layout: FurnitureLayout | None = None,
    furniture_style: str = _CURRENT_FURNITURE_STYLE,
    semantic_palette_version: str = SEMANTIC_PALETTE_VERSION,
    camera_eye_height_m: float | None = None,
    camera_target_height_m: float | None = None,
    camera_fov_horizontal_deg: float | None = None,
    furniture_meshes: dict[str, object] | None = None,
) -> RasterCanvas | None:
    """光栅化到 RasterCanvas(供测试逐像素采样);None 语义同上。"""
    room = select_target_room(model.rooms, room_id, room_type)
    if room is None:
        return None
    camera = control_camera_for_room(
        room,
        width,
        height,
        camera_xy=camera_xy,
        eye_height_m=camera_eye_height_m,
        target_height_m=camera_target_height_m,
        fov_horizontal_deg=camera_fov_horizontal_deg,
    )
    basis = camera_basis(camera)
    canvas = RasterCanvas(width, height, PALETTE["background"])
    zbuffer = [0.0] * (width * height)  # 存 w=1/zc,越大越近;0=无穷远

    for tri, color, is_opening in _assemble_faces(model, room, ceiling_height):
        bias = _OPENING_DEPTH_BIAS if is_opening else 0.0
        _raster_triangle(canvas, zbuffer, tri, color, camera, basis, width, height, bias=bias)

    if furniture_style != _CURRENT_FURNITURE_STYLE:
        raise ValueError(f"unsupported furniture style: {furniture_style}")
    if furniture_layout is not None:
        _draw_furniture(
            canvas,
            zbuffer,
            furniture_layout,
            camera,
            basis,
            width,
            height,
            semantic_palette_version=semantic_palette_version,
            furniture_meshes=furniture_meshes,
        )

    _draw_outline(
        canvas, zbuffer, model, room_type, room_id, ceiling_height,
        camera, basis, width, height,
    )
    return canvas


def render_room_solid(
    model: SpatialModel, room_type: str, width: int = 1280, height: int = 1280,
    ceiling_height: float = 2.8, room_id: str | None = None,
    camera_xy: CameraXY | None = None,
    camera_eye_height_m: float | None = None,
    camera_target_height_m: float | None = None,
    camera_fov_horizontal_deg: float | None = None,
) -> bytes | None:
    """目标房间 solid 控制图 PNG(L4 定稿配方,OPT4-2 spike 四轮收敛):
    消隐墙线(z-test 描边)+ 门实心黑矩形("黑洞=门洞",翻转"远墙矩形=窗"先验)
    + 窗描边框。找不到目标房间返回 None(与其余渲染器同语义)。

    当前 whitebox 只表达建筑结构，不叠加家具代理。"""
    canvas = build_solid_canvas(
        model, room_type, width, height, ceiling_height, room_id,
        camera_xy,
        camera_eye_height_m,
        camera_target_height_m,
        camera_fov_horizontal_deg,
    )
    if canvas is None:
        return None
    return canvas.to_png()


def build_solid_canvas(
    model: SpatialModel, room_type: str, width: int, height: int,
    ceiling_height: float = 2.8, room_id: str | None = None,
    camera_xy: CameraXY | None = None,
    camera_eye_height_m: float | None = None,
    camera_target_height_m: float | None = None,
    camera_fov_horizontal_deg: float | None = None,
) -> RasterCanvas | None:
    """光栅化到 RasterCanvas(供测试逐像素采样);None 语义同上。

    实现要点(spike 首版翻车教训,勿回退):不能把门窗面片涂白参与 z-buffer——
    会压制描边;开口原始线段又在墙中心线(墙后 ~120mm)会被墙面剔除。故:
    ①外壳(地/顶/墙,不含门窗片)白面占 z-buffer;②房间边 z-test 描边(消隐);
    ③开口矩形单独内插至内壁面、带门窗级偏置绘制(门填黑/窗描边);④描边加粗。"""
    room = select_target_room(model.rooms, room_id, room_type)
    if room is None:
        return None
    if room.ceiling is not None:
        ceiling_height = room.ceiling.height_mm / 1000
    camera = control_camera_for_room(
        room,
        width,
        height,
        camera_xy=camera_xy,
        eye_height_m=camera_eye_height_m,
        target_height_m=camera_target_height_m,
        fov_horizontal_deg=camera_fov_horizontal_deg,
    )
    basis = camera_basis(camera)
    canvas = RasterCanvas(width, height, _WHITE)
    zbuffer = [0.0] * (width * height)

    for tri, _color, is_opening in _assemble_faces(model, room, ceiling_height):
        if is_opening:
            continue
        _raster_triangle(canvas, zbuffer, tri, _WHITE, camera, basis, width, height)

    for start, end in build_room_edges(model, room_type, ceiling_height, room_id=room_id):
        _draw_zline(
            canvas, zbuffer, start, end, camera, basis, width, height, bias=_EDGE_DEPTH_BIAS
        )

    polygon = room.polygon
    n = len(polygon)
    centroid = (
        sum(p.x for p in polygon) / n / 1000,
        sum(p.y for p in polygon) / n / 1000,
    )
    for opening in openings_for_room(room, model.openings):
        a, b = opening.points[0], opening.points[-1]
        host_tops = [
            wall.top_mm / 1000 for wall in model.walls
            if wall.id in opening.host_ids and wall.top_mm is not None
        ] if room.ceiling is not None else []
        low, high = opening_height_range_m(opening, max(host_tops, default=ceiling_height))
        offset = _opening_inset(a, b, centroid)
        corners = (
            _to_world(a, low, offset), _to_world(b, low, offset),
            _to_world(b, high, offset), _to_world(a, high, offset),
        )
        if opening.kind != "window":
            _raster_triangle(
                canvas, zbuffer, (corners[0], corners[1], corners[2]), _BLACK,
                camera, basis, width, height, bias=_OPENING_DEPTH_BIAS,
            )
            _raster_triangle(
                canvas, zbuffer, (corners[0], corners[2], corners[3]), _BLACK,
                camera, basis, width, height, bias=_OPENING_DEPTH_BIAS,
            )
            continue
        for i in range(4):
            _draw_zline(
                canvas, zbuffer, corners[i], corners[(i + 1) % 4],
                camera, basis, width, height, bias=_OPENING_DEPTH_BIAS,
            )

    _dilate_black(canvas, radius=1)
    return canvas


def _draw_zline(
    canvas: RasterCanvas, zbuffer: list, start: Vec3, end: Vec3,
    camera, basis, width: int, height: int, bias: float,
    color: tuple[int, int, int] = _BLACK,
    radius: int = 0,
) -> None:
    """z-test 画线(消隐):被更近面片遮挡的段不绘,bias 决定共面平局归属。"""
    clipped = _clip_near_segment(
        to_camera_space(start, camera, basis), to_camera_space(end, camera, basis), _NEAR
    )
    if clipped is None:
        return
    cam_s, cam_e = clipped
    sx, sy = project_camera_space(cam_s, camera)
    ex, ey = project_camera_space(cam_e, camera)
    ws, we = 1.0 / cam_s[2], 1.0 / cam_e[2]
    steps = max(abs(ex - sx), abs(ey - sy), 1)
    for step in range(steps + 1):
        t = step / steps
        px = round(sx + (ex - sx) * t)
        py = round(sy + (ey - sy) * t)
        if not (0 <= px < width and 0 <= py < height):
            continue
        w = ws + (we - ws) * t
        if w * (1.0 + bias) >= zbuffer[py * width + px]:
            for dy in range(-radius, radius + 1):
                for dx in range(-radius, radius + 1):
                    nx, ny = px + dx, py + dy
                    if 0 <= nx < width and 0 <= ny < height:
                        canvas.set_pixel(nx, ny, color)


# 无模型的厨房台面件与冰箱按长方体体量绘制（2026-10-12）。资产库里的「橱柜」是整套 L 形
# 橱柜（带灶具与摆件），借给每个水槽、灶台位后各复制一份台面与灶具，出图出现重复水槽和灶台；
# 平面轮廓又会被画成地面上的水池和炉架。长方体只表达体量，外观由类别与风格决定。
BOX_VOLUME_CATEGORIES = frozenset(
    {"kitchen_cabinet", "kitchen_sink", "cooktop", "refrigerator"}
)
_BOX_TRIANGLES = (
    (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
    (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
    (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7),
)


def _box_volume(item: FurnitureItem, origin_x: float, origin_y: float):
    """家具占地矩形拉伸到家具高度的长方体（世界米坐标顶点, 三角索引）。"""
    import numpy as np

    base = float(item.base_elevation_mm or 0.0) / 1000.0
    top = base + item.height_mm / 1000.0
    corners = _furniture_footprint(item, origin_x, origin_y)
    bottom = [_to_world(point, base) for point in corners]
    upper = [_to_world(point, top) for point in corners]
    vertices = np.array(bottom + upper, dtype=np.float64)
    return vertices, np.array(_BOX_TRIANGLES, dtype=np.int64)


def _furniture_footprint(
    item: FurnitureItem, origin_x: float, origin_y: float
) -> list[Point2D]:
    """家具旋转矩形的 4 底角(世界 mm)。orientation=正面法向、面宽沿切向,与 _item_aabb 同。"""
    theta = math.radians(item.orientation_deg)
    nx, ny = math.cos(theta), math.sin(theta)   # 法向(进深)
    tx, ty = -ny, nx                             # 切向(面宽)
    hw, hd = item.width_mm / 2, item.depth_mm / 2
    cx, cy = origin_x + item.x_mm, origin_y + item.y_mm
    return [
        Point2D(cx + tx * hw + nx * hd, cy + ty * hw + ny * hd),
        Point2D(cx - tx * hw + nx * hd, cy - ty * hw + ny * hd),
        Point2D(cx - tx * hw - nx * hd, cy - ty * hw - ny * hd),
        Point2D(cx + tx * hw - nx * hd, cy + ty * hw - ny * hd),
    ]


def _semantic_footprints(
    item: FurnitureItem,
    origin_x: float,
    origin_y: float,
) -> tuple[list[Point2D], ...]:
    """新餐组逐成员绘制；只有无组的历史餐桌仍拆成桌体和四椅。"""
    if item.name != "餐桌" or item.group_id:
        return (_furniture_footprint(item, origin_x, origin_y),)

    theta = math.radians(item.orientation_deg)
    nx, ny = math.cos(theta), math.sin(theta)
    tx, ty = -ny, nx

    def component(
        *,
        width_mm: int,
        depth_mm: int,
        front_offset_mm: float = 0.0,
        tangent_offset_mm: float = 0.0,
    ) -> list[Point2D]:
        proxy = FurnitureItem(
            slot_id=item.slot_id,
            name=item.name,
            role=item.role,
            x_mm=item.x_mm + nx * front_offset_mm + tx * tangent_offset_mm,
            y_mm=item.y_mm + ny * front_offset_mm + ty * tangent_offset_mm,
            width_mm=width_mm,
            depth_mm=depth_mm,
            height_mm=item.height_mm,
            orientation_deg=item.orientation_deg,
        )
        return _furniture_footprint(proxy, origin_x, origin_y)

    table_width = max(600, round(item.width_mm * 0.7))
    table_depth = max(280, round(item.depth_mm * 0.45))
    chair_width = max(180, round(item.width_mm * 0.18))
    chair_depth = max(160, round(item.depth_mm * 0.24))
    chair_front_offset = (table_depth + chair_depth) / 2 + 25
    chair_tangent_offset = table_width * 0.27
    return (
        component(width_mm=table_width, depth_mm=table_depth),
        component(
            width_mm=chair_width,
            depth_mm=chair_depth,
            front_offset_mm=chair_front_offset,
            tangent_offset_mm=-chair_tangent_offset,
        ),
        component(
            width_mm=chair_width,
            depth_mm=chair_depth,
            front_offset_mm=chair_front_offset,
            tangent_offset_mm=chair_tangent_offset,
        ),
        component(
            width_mm=chair_width,
            depth_mm=chair_depth,
            front_offset_mm=-chair_front_offset,
            tangent_offset_mm=-chair_tangent_offset,
        ),
        component(
            width_mm=chair_width,
            depth_mm=chair_depth,
            front_offset_mm=-chair_front_offset,
            tangent_offset_mm=chair_tangent_offset,
        ),
    )


def _draw_furniture(
    canvas: RasterCanvas | None,
    zbuffer: list,
    layout: FurnitureLayout,
    camera,
    basis,
    width: int,
    height: int,
    semantic_palette_version: str = SEMANTIC_PALETTE_VERSION,
    furniture_meshes: dict[str, object] | None = None,
    *,
    normals: list | None = None,
    furniture_mask: bytearray | None = None,
    write_furniture: bool = False,
    fill_footprint: bool = False,
) -> None:
    """家具层：有真几何网格的 slot 实体填充（M4-2/B1），无网格的厨房台面件与冰箱画长方体
    （BOX_VOLUME_CATEGORIES），其余回退 footprint。

    默认 footprint 为语义轮廓描边（D4 混绘）。几何控制图传入 fill_footprint=True
    时改为占地三角填充，并写入 normals / furniture_mask。
    """
    from app.domains.rendering.glb_rasterizer import (
        furniture_fit_scale,
        mesh_axis_extents_m,
        placement_matrix,
        rasterize_mesh_solid,
        transform_vertices,
    )

    origin_x, origin_y = layout.origin_world_x, layout.origin_world_y
    meshes = furniture_meshes or {}
    dummy_color = (0, 0, 0)
    for item in layout.items:
        color = (
            dummy_color
            if canvas is None
            else _semantic_furniture_color(item.name, semantic_palette_version)
        )
        mesh = meshes.get(item.slot_id)
        if mesh is not None:
            # 空网格：跳过真几何（与旧行为一致），不回退 footprint。
            if len(mesh.vertices) == 0 or len(mesh.triangles) == 0:
                continue
            # origin_world_x/y 与 item.x_mm/y_mm 同为毫米（furniture_layout
            # coordinate_system.unit=mm，footprint 路径亦按毫米相加）；先按毫米
            # 相加再统一换算米，避免把毫米原点直接加到米坐标上导致家具被平移数千米。
            world_x_m = (origin_x + item.x_mm) / 1000.0
            world_z_m = (origin_y + item.y_mm) / 1000.0
            # 先 R_default 再量包围盒分轴贴合，避免 90° 默认朝向把非方形 width/depth 互换。
            default_orientation_deg = float(
                getattr(item, "default_orientation_deg", 0.0) or 0.0
            )
            scale_xyz = furniture_fit_scale(
                mesh_axis_extents_m(mesh, yaw_deg=default_orientation_deg),
                width_mm=item.width_mm,
                depth_mm=item.depth_mm,
                height_mm=item.height_mm,
            )
            matrix = placement_matrix(
                orientation_deg=item.orientation_deg,
                world_x_m=world_x_m,
                world_z_m=world_z_m,
                world_y_m=float(item.base_elevation_mm or 0.0) / 1000.0,
                model_min_y_m=float(mesh.vertices[:, 1].min())
                if len(mesh.vertices)
                else 0.0,
                scale_xyz=scale_xyz,
                default_orientation_deg=default_orientation_deg,
            )
            world_vertices = transform_vertices(mesh, matrix)
            rasterize_mesh_solid(
                canvas,
                zbuffer,
                world_vertices,
                mesh.triangles,
                color,
                camera,
                basis,
                width,
                height,
                bias=_FURNITURE_DEPTH_BIAS,
                normals=normals,
                furniture_mask=furniture_mask,
                write_furniture=write_furniture,
            )
            continue
        if item.required_category in BOX_VOLUME_CATEGORIES and item.height_mm > 0:
            box_vertices, box_triangles = _box_volume(item, origin_x, origin_y)
            rasterize_mesh_solid(
                canvas,
                zbuffer,
                box_vertices,
                box_triangles,
                color,
                camera,
                basis,
                width,
                height,
                bias=_FURNITURE_DEPTH_BIAS,
                normals=normals,
                furniture_mask=furniture_mask,
                write_furniture=write_furniture,
            )
            continue
        for semantic_footprint in _semantic_footprints(
            item,
            origin_x,
            origin_y,
        ):
            corners = [_to_world(point, 0.0) for point in semantic_footprint]
            if fill_footprint:
                if len(corners) < 3:
                    continue
                for index in range(1, len(corners) - 1):
                    _raster_triangle(
                        canvas,
                        zbuffer,
                        (corners[0], corners[index], corners[index + 1]),
                        color,
                        camera,
                        basis,
                        width,
                        height,
                        bias=_FURNITURE_DEPTH_BIAS,
                        normals=normals,
                        furniture_mask=furniture_mask,
                        write_furniture=write_furniture,
                    )
                continue
            if canvas is None or len(corners) < 4:
                continue
            for i in range(4):
                _draw_zline(
                    canvas,
                    zbuffer,
                    corners[i],
                    corners[(i + 1) % 4],
                    camera,
                    basis,
                    width,
                    height,
                    bias=_FURNITURE_DEPTH_BIAS,
                    color=color,
                    radius=2,
                )


def _furniture_style_v2(name: str) -> tuple[str, str]:
    return _FURNITURE_STYLE_V2.get(name, ("furniture", "紫色"))


def _semantic_furniture_color(
    name: str,
    version: str = SEMANTIC_PALETTE_VERSION,
) -> tuple[int, int, int]:
    fixtures = {
        "马桶": PALETTE["furniture_toilet"],
        "洗手台": PALETTE["furniture_washbasin"],
        "淋浴": PALETTE["furniture_shower"],
    }
    if name in fixtures:
        return fixtures[name]
    if version == SEMANTIC_PALETTE_VERSION:
        return PALETTE[_furniture_style_v2(name)[0]]
    raise ValueError(f"unsupported semantic palette version: {version}")


def _dilate_black(canvas: RasterCanvas, radius: int = 1) -> None:
    """黑色描边加粗(1px z-test 线太细,线稿控制读不稳)。"""
    width, height, pixels = canvas.width, canvas.height, canvas.pixels
    black: list[tuple[int, int]] = []
    for y in range(height):
        row = y * width
        for x in range(width):
            index = (row + x) * 3
            if pixels[index] == 0 and pixels[index + 1] == 0 and pixels[index + 2] == 0:
                black.append((x, y))
    for x, y in black:
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                nx, ny = x + dx, y + dy
                if 0 <= nx < width and 0 <= ny < height:
                    canvas.set_pixel(nx, ny, _BLACK)


# ---------------------------------------------------------------------------
# 面片装配
# ---------------------------------------------------------------------------


def _to_world(point: Point2D, y: float, offset: tuple[float, float] = (0.0, 0.0)) -> Vec3:
    return (point.x / 1000 + offset[0], y, point.y / 1000 + offset[1])


def _assemble_faces(
    model: SpatialModel, room: RoomGeometry, ceiling_height: float
) -> list[tuple[_Tri, tuple[int, int, int], bool]]:
    """(三角, 颜色, 是否门窗)。门窗片内插至内壁面 + 深度偏置,稳赢自身墙面平局。"""
    from app.domains.floorplans.room_surfaces import boundary_wall_spans

    faces: list[tuple[_Tri, tuple[int, int, int], bool]] = []
    if room.ceiling is not None:
        ceiling_height = room.ceiling.height_mm / 1000
    polygon = room.polygon
    n = len(polygon)
    centroid = (
        sum(p.x for p in polygon) / n / 1000,
        sum(p.y for p in polygon) / n / 1000,
    )

    # 地面 / 天花:耳切三角化(凹多边形正确)
    for i0, i1, i2 in _triangulate(polygon):
        floor = (
            _to_world(polygon[i0], 0.0),
            _to_world(polygon[i1], 0.0),
            _to_world(polygon[i2], 0.0),
        )
        ceil = (
            _to_world(polygon[i0], ceiling_height),
            _to_world(polygon[i1], ceiling_height),
            _to_world(polygon[i2], ceiling_height),
        )
        faces.append((floor, PALETTE["floor"], False))
        if room.ceiling is None or room.ceiling.closed:
            faces.append((ceil, PALETTE["ceiling"], False))

    # 墙面按实际标高分段；与线框共用切分结果。
    for i in range(n):
        a, b = polygon[i], polygon[(i + 1) % n]
        for span in boundary_wall_spans(
            a, b, model.walls if room.ceiling is not None else [],
            default_top_mm=ceiling_height * 1000,
        ):
            start, end = Point2D(*span.start), Point2D(*span.end)
            low, top = span.bottom_mm / 1000, span.top_mm / 1000
            a0, b0 = _to_world(start, low), _to_world(end, low)
            b1, a1 = _to_world(end, top), _to_world(start, top)
            faces.append(((a0, b0, b1), PALETTE["wall"], False))
            faces.append(((a0, b1, a1), PALETTE["wall"], False))

    # 门窗:开口线段 × 高度带,内插至内壁面 + 深度偏置(z-buffer 置于墙前)
    for opening in openings_for_room(room, model.openings):
        a, b = opening.points[0], opening.points[-1]
        host_tops = [
            wall.top_mm / 1000 for wall in model.walls
            if wall.id in opening.host_ids and wall.top_mm is not None
        ] if room.ceiling is not None else []
        low, high = opening_height_range_m(opening, max(host_tops, default=ceiling_height))
        offset = _opening_inset(a, b, centroid)
        color = PALETTE["window"] if opening.kind == "window" else PALETTE["door"]
        a0, b0 = _to_world(a, low, offset), _to_world(b, low, offset)
        b1, a1 = _to_world(b, high, offset), _to_world(a, high, offset)
        faces.append(((a0, b0, b1), color, True))
        faces.append(((a0, b1, a1), color, True))

    return faces


def _opening_inset(a: Point2D, b: Point2D, centroid: tuple[float, float]) -> tuple[float, float]:
    """开口沿墙法向朝房间内侧(质心方向)内插,XZ 平面,单位 m。

    质心方向是"进入房间"的稳健代理(凸房间必对,凹房间实测极少偏差)。
    """
    dx, dz = (b.x - a.x) / 1000, (b.y - a.y) / 1000
    length = math.hypot(dx, dz)
    if length < 1e-9:
        return (0.0, 0.0)
    normal = (-dz / length, dx / length)
    mid = ((a.x + b.x) / 2000, (a.y + b.y) / 2000)
    to_centroid = (centroid[0] - mid[0], centroid[1] - mid[1])
    if normal[0] * to_centroid[0] + normal[1] * to_centroid[1] < 0:
        normal = (-normal[0], -normal[1])
    return (normal[0] * _OPENING_INSET_M, normal[1] * _OPENING_INSET_M)


# ---------------------------------------------------------------------------
# 耳切三角化(凹多边形)
# ---------------------------------------------------------------------------


def _signed_area(polygon: list[Point2D]) -> float:
    total = 0.0
    n = len(polygon)
    for i in range(n):
        a, b = polygon[i], polygon[(i + 1) % n]
        total += a.x * b.y - b.x * a.y
    return total / 2.0


def _cross(o: Point2D, a: Point2D, b: Point2D) -> float:
    return (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x)


def _point_in_triangle(p: Point2D, a: Point2D, b: Point2D, c: Point2D) -> bool:
    d1 = _cross(a, b, p)
    d2 = _cross(b, c, p)
    d3 = _cross(c, a, p)
    has_neg = d1 < 0 or d2 < 0 or d3 < 0
    has_pos = d1 > 0 or d2 > 0 or d3 > 0
    return not (has_neg and has_pos)


def _triangulate(polygon: list[Point2D]) -> list[tuple[int, int, int]]:
    """耳切三角化,返回顶点索引三元组。退化时回退扇形。"""
    n = len(polygon)
    if n < 3:
        return []
    indices = list(range(n))
    if _signed_area(polygon) < 0:
        indices.reverse()  # 统一 CCW

    triangles: list[tuple[int, int, int]] = []
    guard = 0
    while len(indices) > 3 and guard < n * n + 16:
        guard += 1
        ear_found = False
        m = len(indices)
        for i in range(m):
            i0, i1, i2 = indices[(i - 1) % m], indices[i], indices[(i + 1) % m]
            a, b, c = polygon[i0], polygon[i1], polygon[i2]
            if _cross(a, b, c) <= 0:  # 反角或共线(CCW 下凸角 cross>0)
                continue
            if any(
                _point_in_triangle(polygon[j], a, b, c)
                for j in indices
                if j not in (i0, i1, i2)
            ):
                continue
            triangles.append((i0, i1, i2))
            del indices[i]
            ear_found = True
            break
        if not ear_found:
            break
    if len(indices) == 3:
        triangles.append((indices[0], indices[1], indices[2]))

    if len(triangles) < n - 2:  # 耳切失败 → 扇形回退(凸多边形正确)
        return [(0, i, i + 1) for i in range(1, n - 1)]
    return triangles


# ---------------------------------------------------------------------------
# 光栅化(近裁剪 + z-buffer)
# ---------------------------------------------------------------------------


def _clip_near_polygon(camera_verts: list[Vec3], near: float) -> list[Vec3]:
    """Sutherland–Hodgman 对 zc >= near 半空间裁剪(相机空间)。"""
    out: list[Vec3] = []
    n = len(camera_verts)
    for i in range(n):
        cur, nxt = camera_verts[i], camera_verts[(i + 1) % n]
        cur_in, nxt_in = cur[2] >= near, nxt[2] >= near
        if cur_in:
            out.append(cur)
        if cur_in != nxt_in:
            t = (near - cur[2]) / (nxt[2] - cur[2])
            out.append(
                (cur[0] + t * (nxt[0] - cur[0]), cur[1] + t * (nxt[1] - cur[1]), near)
            )
    return out


def _triangle_camera_normal(tri, basis) -> tuple[float, float, float] | None:
    """世界空间三角几何法线 → 相机空间单位法线（统一朝向相机）。退化三角返回 None。

    资产网格与房间壳体的三角绕序不一致（酷家乐导出常见一半三角反绕），只按绕序取法线会在
    法线图上出现碎片状翻色；可见面一律按「z ≥ 0 为朝向相机」的既有编码约定翻正。
    """
    v0, v1, v2 = tri
    e1 = (v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2])
    e2 = (v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2])
    nx = e1[1] * e2[2] - e1[2] * e2[1]
    ny = e1[2] * e2[0] - e1[0] * e2[2]
    nz = e1[0] * e2[1] - e1[1] * e2[0]
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length < 1e-12:
        return None
    nx, ny, nz = nx / length, ny / length, nz / length
    forward, right, true_up = basis
    n_cam = (
        nx * right[0] + ny * right[1] + nz * right[2],
        nx * true_up[0] + ny * true_up[1] + nz * true_up[2],
        nx * forward[0] + ny * forward[1] + nz * forward[2],
    )
    nlen = math.sqrt(n_cam[0] * n_cam[0] + n_cam[1] * n_cam[1] + n_cam[2] * n_cam[2])
    if nlen < 1e-12:
        return None
    sign = -1.0 if n_cam[2] < 0 else 1.0
    return (sign * n_cam[0] / nlen, sign * n_cam[1] / nlen, sign * n_cam[2] / nlen)


def _raster_triangle(
    canvas,
    zbuffer,
    tri,
    color,
    camera,
    basis,
    width,
    height,
    *,
    bias: float = 0.0,
    normals: list | None = None,
    furniture_mask: bytearray | None = None,
    write_furniture: bool = False,
) -> None:
    aux_normal = None
    if normals is not None:
        aux_normal = _triangle_camera_normal(tri, basis)
        if aux_normal is None:
            return
    camera_verts = [to_camera_space(v, camera, basis) for v in tri]
    clipped = _clip_near_polygon(camera_verts, _NEAR)
    if len(clipped) < 3:
        return
    screen = [(*project_camera_space(cv, camera), 1.0 / cv[2]) for cv in clipped]
    for i in range(1, len(screen) - 1):
        _fill_triangle(
            canvas,
            zbuffer,
            screen[0],
            screen[i],
            screen[i + 1],
            color,
            width,
            height,
            bias=bias,
            aux_normal=aux_normal,
            normals=normals,
            furniture_mask=furniture_mask,
            write_furniture=write_furniture,
        )


def _fill_triangle(
    canvas,
    zbuffer,
    v0,
    v1,
    v2,
    color,
    width,
    height,
    *,
    bias: float = 0.0,
    aux_normal: tuple[float, float, float] | None = None,
    normals: list | None = None,
    furniture_mask: bytearray | None = None,
    write_furniture: bool = False,
) -> None:
    x0, y0, w0 = v0
    x1, y1, w1 = v1
    x2, y2, w2 = v2
    min_x = max(math.floor(min(x0, x1, x2)), 0)
    max_x = min(math.ceil(max(x0, x1, x2)), width - 1)
    min_y = max(math.floor(min(y0, y1, y2)), 0)
    max_y = min(math.ceil(max(y0, y1, y2)), height - 1)
    denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
    if abs(denom) < 1e-9:
        return
    furniture_bit = 1 if write_furniture else 0
    for y in range(min_y, max_y + 1):
        for x in range(min_x, max_x + 1):
            l0 = ((y1 - y2) * (x - x2) + (x2 - x1) * (y - y2)) / denom
            l1 = ((y2 - y0) * (x - x2) + (x0 - x2) * (y - y2)) / denom
            l2 = 1.0 - l0 - l1
            if l0 < -1e-6 or l1 < -1e-6 or l2 < -1e-6:
                continue
            w = l0 * w0 + l1 * w1 + l2 * w2  # 1/zc 屏幕空间线性 → 透视校正深度
            index = y * width + x
            # bias>0(门窗):共面平局也胜出;存真实 w 保持后续描边 z-test 正确
            if w * (1.0 + bias) > zbuffer[index]:
                zbuffer[index] = w
                if canvas is not None:
                    canvas.set_pixel(x, y, color)
                if normals is not None and aux_normal is not None:
                    normals[index] = aux_normal
                if furniture_mask is not None:
                    furniture_mask[index] = furniture_bit


def _draw_outline(
    canvas, zbuffer, model, room_type, room_id, ceiling_height, camera, basis, width, height
) -> None:
    """黑色描边,带 z-test:被更近面片遮挡的边不穿透。"""
    for start, end in build_room_edges(model, room_type, ceiling_height, room_id=room_id):
        clipped = _clip_near_segment(
            to_camera_space(start, camera, basis),
            to_camera_space(end, camera, basis),
            _NEAR,
        )
        if clipped is None:
            continue
        cam_s, cam_e = clipped
        sx, sy = project_camera_space(cam_s, camera)
        ex, ey = project_camera_space(cam_e, camera)
        ws, we = 1.0 / cam_s[2], 1.0 / cam_e[2]
        steps = max(abs(ex - sx), abs(ey - sy), 1)
        for step in range(steps + 1):
            t = step / steps
            px = round(sx + (ex - sx) * t)
            py = round(sy + (ey - sy) * t)
            if not (0 <= px < width and 0 <= py < height):
                continue
            w = ws + (we - ws) * t
            index = py * width + px
            if w * (1.0 + _OUTLINE_DEPTH_BIAS) >= zbuffer[index]:
                canvas.set_pixel(px, py, PALETTE["outline"])


def _clip_near_segment(cam_s: Vec3, cam_e: Vec3, near: float) -> tuple[Vec3, Vec3] | None:
    s_in, e_in = cam_s[2] >= near, cam_e[2] >= near
    if not s_in and not e_in:
        return None
    if s_in and e_in:
        return cam_s, cam_e
    t = (near - cam_s[2]) / (cam_e[2] - cam_s[2])
    crossing = (
        cam_s[0] + t * (cam_e[0] - cam_s[0]),
        cam_s[1] + t * (cam_e[1] - cam_s[1]),
        near,
    )
    return (cam_s, crossing) if s_in else (crossing, cam_e)
