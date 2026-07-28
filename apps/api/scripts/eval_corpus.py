"""固定评测集语料生成核心库(阶段 B1 / Task B1.7,设计 §6.4/§11)。

纯函数集中于此(分层词表、确定性户型几何生成、split 分配、manifest/负样本
清单装配),CLI 壳(scripts/build_eval_corpus.py / build_annotation_sheet.py)
只做 I/O。与 eval_lib.py 同方向:import domain 公开函数,domain 不 import 本库。

冻结纪律:
- 确定性:全部参数来自显式 seed 派生的 random.Random;无墙钟/环境随机。
- 脱敏(§11):生成的夹具是纯合成几何(alias 形如 `gen-fam01-living-corner-l`,
  无真实小区/地址/手机号/openid/DB id);采集期即过 assert_fixture_desensitized。
- 户型隔离:case_id 命名 `gen-<family>-<space>-<camera>-<aspect>`(aspect 取
  landscape/portrait/square 首字母),同一 family 的全部变体共享 `gen-<famNN>-`
  前缀;split 由 family 序号的 SHA-256 高位决定(带 split_salt 的版本化域分离),
  永不把同一 family 拆到两侧。
- scene_spec_hash = canonical_json_sha256(fixture dict)(quality_report 全链
  唯一 helper 的 canonical JSON SHA-256 口径)。
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import random
import re
from dataclasses import dataclass
from typing import Any

from app.domains.rendering import error_codes
from app.domains.rendering.control_maps import Point2D
from app.domains.rendering.perspective import validate_user_camera_xy
from app.domains.rendering.quality_report import canonical_json_sha256
from app.domains.rendering.room_openings import distance_to_boundary, point_in_polygon

# ---------------------------------------------------------------------------
# 分层词表(§6.4 六维;与家具目录/风格模板的既有词表对齐,详见
# eval/manifests/README.md「分层矩阵」)
# ---------------------------------------------------------------------------

SPACE_TYPES: tuple[str, ...] = (
    "living_room",  # 客厅(FURNITURE_CATALOG「客厅」,客餐一体)
    "bedroom",  # 卧室(「卧室」)
    "second_bedroom",  # 次卧(「卧室」几何同族,小面宽)
    "kids_room",  # 儿童房(「儿童房」)
    "study",  # 书房(「书房」)
    "kitchen",  # 厨房(「厨房」)
    "bathroom",  # 卫生间(「卫生间」)
    "walk_in_closet",  # 衣帽间(「衣帽间」)
)

LAYOUT_SHAPES: tuple[str, ...] = (
    "rectangle",  # 常规矩形
    "narrow",  # 长条形(宽深比 ≥ 2.2,走道式)
    "l_shape",  # L 形(凹缺口)
    "small",  # 小面积极限矩形(≤ 6 m²)
)

CAMERA_POSITIONS: tuple[str, ...] = (
    "heuristic",  # 默认启发式(最深内点法)
    "corner",  # 用户机位:近墙角看向对角
    "mid_wall",  # 用户机位:墙中点看向对墙
    "door_side",  # 用户机位:门边看向房内
)

OCCLUSION_LEVELS: tuple[str, ...] = (
    "none",  # 无建筑构件
    "partial",  # 1 根柱
    "heavy",  # 2 根柱
)

STYLES: tuple[str, ...] = (
    "modern_minimal",  # 现代简约(生产 seed 风格模板 code)
    "cream",  # 奶油风
    "log_wood",  # 原木风
    "new_chinese",  # 新中式
)

ASPECTS: tuple[str, ...] = ("landscape", "portrait", "square")
ASPECT_CANVAS: dict[str, tuple[int, int]] = {
    "landscape": (1280, 960),
    "portrait": (960, 1280),
    "square": (1280, 1280),
}
_ASPECT_SUFFIX = {"landscape": "l", "portrait": "p", "square": "s"}

CAMERA_SUFFIX = {
    "heuristic": "heur",
    "corner": "corner",
    "mid_wall": "midwall",
    "door_side": "door",
}
CAMERA_FROM_SUFFIX = {value: key for key, value in CAMERA_SUFFIX.items()}
SPACE_SUFFIX = {
    "living_room": "living",
    "bedroom": "bedroom",
    "second_bedroom": "secbed",
    "kids_room": "kids",
    "study": "study",
    "kitchen": "kitchen",
    "bathroom": "bath",
    "walk_in_closet": "closet",
}
SPACE_FROM_SUFFIX = {value: key for key, value in SPACE_SUFFIX.items()}

#: 风格空间名(seed StyleTemplate 键空间,见 eval/manifests/README.md;manifest
#: 记录的是键,展示名归运营侧)。
# TODO(B1.8): 风格键 → 生产 DB 风格模板的映射在 B1.8 跑批装配时落——生产 seed
#: 当前只有 modern_minimal/warm_wood/light_luxury,cream/log_wood/new_chinese
#: 尚无生产模板,B1.8 需先补模板或显式降级映射(禁止静默换成默认风格)。
STYLE_NAMES: dict[str, str] = {
    "modern_minimal": "现代简约",
    "cream": "奶油风",
    "log_wood": "原木风",
    "new_chinese": "新中式",
}

#: 房间中文名(展示用 alias 可中文,schema 允许;不含真实小区/地址)。
SPACE_DISPLAY_NAMES: dict[str, str] = {
    "living_room": "客厅",
    "bedroom": "主卧",
    "second_bedroom": "次卧",
    "kids_room": "儿童房",
    "study": "书房",
    "kitchen": "厨房",
    "bathroom": "卫生间",
    "walk_in_closet": "衣帽间",
}

#: 生成默认参数(显式常量,非 CLI 随机源;回归由 generator determinism 测试钉住)
DEFAULT_SEED = 20260726
DEFAULT_FAMILY_COUNT = 18
DEFAULT_VARIANTS_PER_FAMILY = 6  # 18 × 6 = 108 ≥ 100(§6.4)
CALIBRATION_TARGET = 0.7  # 建议 70/30(§6.4)
OUTPUTS_PER_CASE = 3  # 每模型配置每 case ≥ 3 次独立 generation(wan2.7 无 seed,§6.5)

#: split 分配带版本化 salt:重排语料时 bump,不与既有 split 混用(防止静默漂移)。
#: quality-v1-035 使 18 family 恰好 13 calibration / 5 holdout(72.2%,≈70/30),
#: 且 holdout 覆盖 5 空间 × 4 layout、calibration 覆盖全部 8 空间 × 4 layout。
SPLIT_SALT = "quality-v1-035"

EVAL_SET = "q0-q2-baseline-v2"

CASE_ID_RE = re.compile(
    r"^(?P<family>gen-fam\d{2})-(?P<space>[a-z]+)-(?P<camera>[a-z]+)"
    r"-(?P<aspect>[lps])(?:-v\d+)?$"
)


@dataclass(frozen=True)
class CorpusCase:
    """一次生成调用产出的完整 case:夹具 + manifest 条目所需元数据。"""

    case_id: str
    family: str
    strata: dict[str, str]
    split: str
    fixture: dict[str, Any]

    @property
    def scene_spec_hash(self) -> str:
        return canonical_json_sha256(self.fixture)


def family_of_case(case_id: str) -> str:
    """case_id 命名纪律的 family 前缀提取(split 隔离审计的唯一口径)。"""
    match = CASE_ID_RE.match(case_id)
    if not match:
        raise ValueError(f"case_id 不符合命名纪律 gen-famNN-<space>-<camera>-<a>: {case_id!r}")
    return match.group("family")


def family_split(family_index: int, *, salt: str = SPLIT_SALT) -> str:
    """确定性 split 分配:SHA-256(salt|family) 高位 < 70% → calibration。

    纯 family 序号函数,与变体数无关——后续新增变体不改变既有 family 的归属。
    """
    digest = hashlib.sha256(f"{salt}|fam{family_index:02d}".encode()).digest()
    fraction = int.from_bytes(digest[:8], "big") / 2**64
    return "calibration" if fraction < CALIBRATION_TARGET else "holdout"


# ---------------------------------------------------------------------------
# 户型生成(确定性;mm 制 LS2 折线,与 eval/fixtures/*.json 同形状)
# ---------------------------------------------------------------------------

#: 户内衍生房间的空间序列(多房间户型:首间为主空间,后随家庭房);
#: 面积/尺寸按空间档取(小空间只有单间户型)。
_ROOM_SEQUENCE: dict[str, tuple[str, ...]] = {
    "living_room": ("living_room", "bedroom", "kitchen"),
    "bedroom": ("bedroom", "living_room"),
    "second_bedroom": ("second_bedroom", "living_room"),
    "kids_room": ("kids_room", "living_room"),
    "study": ("study", "living_room"),
    "kitchen": ("kitchen",),
    "bathroom": ("bathroom",),
    "walk_in_closet": ("walk_in_closet",),
}

#: 各空间主房间的可用 footprint(mm,宽 × 深);narrow 指主房间自身成长条,
#: 否则取常规档。w > d(宽沿 x 轴)。
_FOOTPRINTS: dict[str, tuple[tuple[int, int], ...]] = {
    "living_room": ((5200, 3800), (6000, 4200), (4600, 3600)),
    "bedroom": ((4200, 3600), (3800, 3400)),
    "second_bedroom": ((3200, 3000), (3600, 3000)),
    "kids_room": ((3400, 3000), (3000, 3000)),
    "study": ((3200, 2800), (3600, 3000)),
    "kitchen": ((3000, 2400), (2800, 2200)),
    "bathroom": ((2200, 2000), (2400, 1800)),
    "walk_in_closet": ((2200, 2000), (2600, 1800)),
}
_NARROW_FOOTPRINTS: dict[str, tuple[int, int]] = {
    "living_room": (7000, 2600),
    "bedroom": (5600, 2400),
    "second_bedroom": (4800, 2200),
    "kids_room": (4400, 2200),
    "study": (4600, 2000),
    "kitchen": (4800, 1800),
    "bathroom": (3600, 1500),
    "walk_in_closet": (3800, 1600),
}
_SMALL_FOOTPRINTS: dict[str, tuple[int, int]] = {
    # small 档 ≤ 6 m²;无意义空间不回退 regular——组合不存在即不生成。
    "second_bedroom": (2600, 2200),
    "kids_room": (2600, 2200),
    "study": (2400, 2000),
    "kitchen": (2400, 1800),
    "bathroom": (2000, 1600),
    "walk_in_closet": (2200, 1800),
}

_WINDOW_WALL_FRACTION: dict[str, float] = {
    "living_room": 0.44,
    "bedroom": 0.40,
    "second_bedroom": 0.40,
    "kids_room": 0.40,
    "study": 0.40,
    "kitchen": 0.32,
    "bathroom": 0.24,
    "walk_in_closet": 0.0,  # 暗间衣帽间不设窗(真实产品形态)
}
_DOOR_WIDTH_MM = 900.0


def _shoelace_area(points: list[tuple[float, float]]) -> float:
    total = 0.0
    for index, (x0, y0) in enumerate(points):
        x1, y1 = points[(index + 1) % len(points)]
        total += x0 * y1 - x1 * y0
    return abs(total) / 2.0


def _room_footprint(
    space: str, layout: str, rng: random.Random
) -> tuple[float, float, list[tuple[float, float]]]:
    """主房间 footprint:返回 (w, d, 多边形顶点(mm, 相对房间原点))。

    rectangle/narrow/small 为矩形;l_shape 在矩形上切一个角部凹缺口。
    """
    if layout == "narrow":
        width, depth = _NARROW_FOOTPRINTS[space]
        # 尺寸档内 ±4% 抖动,避免同空间同 layout 的夹具几何全同
        width = round(width * rng.uniform(0.96, 1.04))
        depth = round(depth * rng.uniform(0.96, 1.04))
    elif layout == "small":
        width, depth = _SMALL_FOOTPRINTS[space]
    else:
        width, depth = rng.choice(_FOOTPRINTS[space])

    polygon = [(0.0, 0.0), (float(width), 0.0), (float(width), float(depth)), (0.0, float(depth))]
    if layout == "l_shape":
        # 角部缺口 35%~45% 边长(保持缺口两边都 ≥ 800mm,几何合法)
        cut_w = round(width * rng.uniform(0.35, 0.45))
        cut_d = round(depth * rng.uniform(0.35, 0.45))
        polygon = [
            (0.0, 0.0),
            (float(width), 0.0),
            (float(width), float(depth - cut_d)),
            (float(width - cut_w), float(depth - cut_d)),
            (float(width - cut_w), float(depth)),
            (0.0, float(depth)),
        ]
    return float(width), float(depth), polygon


_Segment = tuple[tuple[float, float], tuple[float, float]]


def _wall_segments(polygon: list[tuple[float, float]]) -> list[_Segment]:
    return [
        (polygon[index], polygon[(index + 1) % len(polygon)])
        for index in range(len(polygon))
    ]


def _place_opening_on_segment(
    start: tuple[float, float], end: tuple[float, float], width_mm: float
) -> tuple[tuple[float, float], tuple[float, float]]:
    """在墙段上居中放一段开口,返回开口两端坐标(开口墙段随之拆分)。"""
    length = math.dist(start, end)
    if width_mm >= length - 200:  # 两端各留 ≥100mm 墙垛
        raise ValueError(f"开口宽 {width_mm} 超出墙段 {length}")
    ux, uy = (end[0] - start[0]) / length, (end[1] - start[1]) / length
    mid = (length - width_mm) / 2.0
    p0 = (start[0] + ux * mid, start[1] + uy * mid)
    p1 = (p0[0] + ux * width_mm, p0[1] + uy * width_mm)
    return p0, p1


def _fit_camera(
    polygon: list[tuple[float, float]],
    kind: str,
    *,
    door_point: tuple[float, float] | None,
) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """按机位类型在房间内构造 (eye, target);不合法(validate_user_camera_xy)返回 None。

    唯一合法性口径是生产的 validate_user_camera_xy——生成的机位若过不了建单闸,
    就不进语料(评测集不该含线上根本不可能出现的机位)。
    """
    if kind == "heuristic":
        return None
    poly = [Point2D(x, y) for x, y in polygon]
    min_x = min(p.x for p in poly)
    max_x = max(p.x for p in poly)
    min_y = min(p.y for p in poly)
    max_y = max(p.y for p in poly)
    cx, cy = (min_x + max_x) / 2.0, (min_y + max_y) / 2.0

    def inside_with_clearance(point: tuple[float, float], clearance: float = 260.0) -> bool:
        pt = Point2D(*point)
        return point_in_polygon(pt, poly) and distance_to_boundary(pt, poly) >= clearance

    if kind == "corner":
        candidates = [
            ((min_x + 350, min_y + 350), (cx, cy)),
            ((min_x + 350, max_y - 350), (cx, cy)),
            ((max_x - 350, min_y + 350), (cx, cy)),
            ((max_x - 350, max_y - 350), (cx, cy)),
        ]
    elif kind == "mid_wall":
        candidates = [
            ((cx, min_y + 350), (cx, cy)),
            ((cx, max_y - 350), (cx, cy)),
            ((min_x + 350, cy), (cx, cy)),
            ((max_x - 350, cy), (cx, cy)),
        ]
    else:  # door_side:门洞内缘向房心看
        if door_point is None:
            return None
        dx, dy = cx - door_point[0], cy - door_point[1]
        length = math.hypot(dx, dy)
        if length < 1.0:
            return None
        eye = (door_point[0] + dx / length * 300.0, door_point[1] + dy / length * 300.0)
        candidates = [(eye, (cx, cy))]

    for eye, target in candidates:
        if not inside_with_clearance(eye) or not point_in_polygon(Point2D(*target), poly):
            continue
        if validate_user_camera_xy((eye, target), poly) is None:
            return (eye, target)
    return None


def _build_room(
    space: str,
    layout: str,
    origin: tuple[float, float],
    rng: random.Random,
    *,
    room_id: str,
) -> dict[str, Any]:
    """单房间几何:多边形 + 墙 + 门窗 + 柱(occlusion)。返回构造块供户型装配。"""
    width, depth, polygon = _room_footprint(space, layout, rng)
    ox, oy = origin
    polygon = [(x + ox, y + oy) for x, y in polygon]

    segments = _wall_segments(polygon)
    # 最长墙放窗(主采光面),次长墙放门——真实户型的常见格局
    by_length = sorted(segments, key=lambda seg: math.dist(*seg), reverse=True)
    window_segment = by_length[0]
    door_segment = by_length[1] if len(by_length) > 1 else by_length[0]

    walls: list[dict[str, Any]] = []
    openings: list[dict[str, Any]] = []
    door_point: tuple[float, float] | None = None

    window_fraction = _WINDOW_WALL_FRACTION[space]
    for index, (start, end) in enumerate(segments):
        wall_id = f"{room_id}-w{index}"
        segment_length = math.dist(start, end)
        span: list[tuple[tuple[float, float], tuple[float, float]]] = [(start, end)]
        if window_fraction > 0 and (start, end) == window_segment:
            window_width = min(segment_length * window_fraction, segment_length - 300)
            p0, p1 = _place_opening_on_segment(start, end, window_width)
            openings.append({"holeId": f"{room_id}-win", "type": "window", "wallId": wall_id})
            span = [(start, p0), (p1, end)]
            walls.append({"wallId": f"{wall_id}-winspan", "start": list(p0), "end": list(p1)})
        elif (start, end) == door_segment and room_id == "r0":
            p0, p1 = _place_opening_on_segment(start, end, _DOOR_WIDTH_MM)
            openings.append({"holeId": f"{room_id}-door", "type": "door", "wallId": wall_id})
            span = [(start, p0), (p1, end)]
            door_point = ((p0[0] + p1[0]) / 2.0, (p0[1] + p1[1]) / 2.0)
            walls.append({"wallId": f"{wall_id}-doorspan", "start": list(p0), "end": list(p1)})
        for sub_index, (s0, s1) in enumerate(span):
            walls.append(
                {
                    "wallId": f"{wall_id}-{sub_index}",
                    "start": [s0[0], s0[1]],
                    "end": [s1[0], s1[1]],
                }
            )

    return {
        "room_id": room_id,
        "space": space,
        "polygon": polygon,
        "area_m2": _shoelace_area(polygon) / 1.0e6,
        "walls": walls,
        "openings": openings,
        "door_point": door_point,
        "bounds": (width, depth),
    }


#: 柱与视线/柱与柱的最小净距(mm):柱角不得包住机位眼点/目标点,柱不得
#: 横穿 eye→target 主视线(允许 ≤1mm 的擦边——浮点抖动不按相交论)。
_PILLAR_SIGHTLINE_CLEARANCE_MM = 1.0
_PILLAR_PAIR_GAP_MM = 60.0


def _rect_bboxes_overlap(
    a: list[tuple[float, float]], b: list[tuple[float, float]], *, gap: float
) -> bool:
    """轴对齐矩形 bbox 间距 < gap 即视为重叠(柱-柱保持视觉可分)。"""
    a_min_x = min(p[0] for p in a)
    a_max_x = max(p[0] for p in a)
    a_min_y = min(p[1] for p in a)
    a_max_y = max(p[1] for p in a)
    b_min_x = min(p[0] for p in b)
    b_max_x = max(p[0] for p in b)
    b_min_y = min(p[1] for p in b)
    b_max_y = max(p[1] for p in b)
    return not (
        a_max_x + gap <= b_min_x
        or b_max_x + gap <= a_min_x
        or a_max_y + gap <= b_min_y
        or b_max_y + gap <= a_min_y
    )


def _segments_intersect(
    p0: tuple[float, float],
    p1: tuple[float, float],
    q0: tuple[float, float],
    q1: tuple[float, float],
    *,
    tolerance: float = 0.0,
) -> bool:
    """两线段是否相交;最长跨距 ≤ tolerance 视为擦边(浮点抖动不按相交论)。"""

    def _cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    d1 = _cross(q0, q1, p0)
    d2 = _cross(q0, q1, p1)
    d3 = _cross(p0, p1, q0)
    d4 = _cross(p0, p1, q1)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)):
        # 真相交:量一下交点相对两端的深度,擦边(tolerance 内)放行
        if tolerance > 0:
            depth = min(abs(d1), abs(d2)) / max(math.dist(q0, q1), 1e-9)
            if depth <= tolerance:
                return False
        return True
    return False


def _pillar_blocks_sightline(
    corners: list[tuple[float, float]],
    camera_xy: tuple[tuple[float, float], tuple[float, float]] | None,
) -> bool:
    """柱是否包住机位点或横穿 eye→target 主视线(用户机位 case 才判)。"""
    if camera_xy is None:
        return False
    eye, target = camera_xy
    for point in (eye, target):
        if (
            min(p[0] for p in corners) <= point[0] <= max(p[0] for p in corners)
            and min(p[1] for p in corners) <= point[1] <= max(p[1] for p in corners)
        ):
            return True
    edges = [
        (corners[index], corners[(index + 1) % len(corners)])
        for index in range(len(corners))
    ]
    return any(
        _segments_intersect(
            eye, target, start, end, tolerance=_PILLAR_SIGHTLINE_CLEARANCE_MM
        )
        for start, end in edges
    )


def _pillar_polygon(
    room_polygon: list[tuple[float, float]],
    rng: random.Random,
    *,
    size_mm: float = 450.0,
    camera_xy: tuple[tuple[float, float], tuple[float, float]] | None = None,
    placed: list[list[tuple[float, float]]] | None = None,
) -> list[tuple[float, float]] | None:
    """房间内一根结构柱(正方形断面):位置由 rng 在房内确定性抽取。

    拒绝条件(评审 I1):包住相机 eye/target、横穿 eye→target 主视线
    (≤1mm 擦边放行)、与已放置柱 bbox 净距 < 60mm。拒绝后从同一 rng
    继续抽,确定性不受影响。
    """
    poly = [Point2D(x, y) for x, y in room_polygon]
    min_x = min(p.x for p in poly)
    max_x = max(p.x for p in poly)
    min_y = min(p.y for p in poly)
    max_y = max(p.y for p in poly)
    for _ in range(24):
        cx = rng.uniform(min_x + 700, max_x - 700)
        cy = rng.uniform(min_y + 700, max_y - 700)
        half = size_mm / 2.0
        corners = [
            (cx - half, cy - half), (cx + half, cy - half),
            (cx + half, cy + half), (cx - half, cy + half),
        ]
        if not all(
            point_in_polygon(Point2D(x, y), poly)
            and distance_to_boundary(Point2D(x, y), poly) >= 120.0
            for x, y in corners
        ):
            continue
        if _pillar_blocks_sightline(corners, camera_xy):
            continue
        if placed and any(
            _rect_bboxes_overlap(corners, other, gap=_PILLAR_PAIR_GAP_MM)
            for other in placed
        ):
            continue
        return corners
    return None


def build_family_geometry(
    space: str,
    layout: str,
    rng: random.Random,
) -> dict[str, Any] | None:
    """一个户型(family)的完整几何:主房间 + 衍生房间 + 墙/开口/柱。

    family 内全部变体共享本几何(同户型不同机位/画幅/风格变体),这是
    「同一户型的变体不得跨 split」的物理载体。几何非法(小空间塞 L 缺口
    等)返回 None,由组合层跳过。
    """
    sequence = _ROOM_SEQUENCE[space]
    blocks: list[dict[str, Any]] = []
    cursor_x = 0.0
    for room_index, room_space in enumerate(sequence):
        # 衍生房间用 rectangle 常规档(主房间之外的房间不承载 layout 分层,
        # 只为控制图提供真实的多房间上下文);主房间用组合指定的 layout
        room_layout = layout if room_index == 0 else "rectangle"
        block = _build_room(
            room_space,
            room_layout,
            (cursor_x, 0.0),
            rng,
            room_id=f"r{room_index}",
        )
        blocks.append(block)
        cursor_x += block["bounds"][0] + 240.0  # 240mm 墙厚间隔

    # 主房间门开在次长墙上(见 _build_room);衍生房间不开口到室外,
    # 只在主房间与相邻房间之间开门——简化:衍生房间不设门(几何只服务
    # 控制图/评测,不建模连通性)。
    elements: list[dict[str, Any]] = []
    return {"blocks": blocks, "elements": elements}


def _family_geometry_dict(
    space: str, layout: str, rng: random.Random
) -> dict[str, Any] | None:
    """build_family_geometry 的户型装配版:blocks → fixture 几何四字段 + 主房间块。"""
    built = build_family_geometry(space, layout, rng)
    if built is None:
        return None
    rooms: list[dict[str, Any]] = []
    walls: list[dict[str, Any]] = []
    openings: list[dict[str, Any]] = []
    for block in built["blocks"]:
        rooms.append(
            {
                "roomId": block["room_id"],
                "name": SPACE_DISPLAY_NAMES[block["space"]],
                "roomType": block["space"],
                "area": round(block["area_m2"], 2),
                "roomContour": {
                    "curves": [
                        {
                            "tp": "LS2",
                            "p0": {"x": start[0], "y": start[1]},
                            "p1": {"x": end[0], "y": end[1]},
                        }
                        for start, end in _wall_segments(block["polygon"])
                    ]
                },
            }
        )
        walls.extend(block["walls"])
        openings.extend(block["openings"])
    return {
        "rooms": rooms,
        "walls": walls,
        "openings": openings,
        "elements": built["elements"],
        "main_block": built["blocks"][0],
    }


# ---------------------------------------------------------------------------
# 组合矩阵(近正交:family 分派 (space, layout) 对,变体轮转剩余维度)
# ---------------------------------------------------------------------------

#: family 级 (space, layout) 对——18 family 的全集,顺序即 family 序号。
#: 覆盖口径(README「分层矩阵」钉死,测试断言):每个 space ≥1、每个 layout
#: ≥2、每个 narrow 空间档(kitchen/study/living_room)、small 档五个小空间、
#: l_shape 横跨 living/bedroom/kitchen。
FAMILY_MATRIX: tuple[tuple[str, str], ...] = (
    ("living_room", "rectangle"),
    ("living_room", "l_shape"),
    ("living_room", "narrow"),
    ("bedroom", "rectangle"),
    ("bedroom", "l_shape"),
    ("bedroom", "narrow"),
    ("second_bedroom", "rectangle"),
    ("second_bedroom", "small"),
    ("kids_room", "rectangle"),
    ("kids_room", "small"),
    ("study", "rectangle"),
    ("study", "small"),
    ("study", "narrow"),
    ("kitchen", "rectangle"),
    ("kitchen", "l_shape"),
    ("kitchen", "narrow"),
    ("bathroom", "small"),
    ("walk_in_closet", "small"),
)

#: 变体轮转:6 变体 × 4 机位步长互质 → 每 family 至少覆盖 3 种机位;
#: (occlusion, style, aspect) 各自错相位轮转,组合近正交铺开。
#: 同 (family, camera, aspect) 可能重复 → case_id 去重时加 -vN 尾牌。
_VARIANT_CAMERAS: tuple[str, ...] = ("heuristic", "corner", "mid_wall", "door_side")
_VARIANT_OCCLUSIONS: tuple[str, ...] = ("none", "partial", "heavy")
_VARIANT_STYLES = STYLES
_VARIANT_ASPECTS: tuple[str, ...] = ("landscape", "portrait", "square")


def _variant_strata(
    family_index: int, variant_index: int
) -> tuple[str, str, str, str]:
    """(camera, occlusion, style, aspect) 轮转:步长互质,组合近正交铺开。"""
    camera = _VARIANT_CAMERAS[(variant_index + family_index) % len(_VARIANT_CAMERAS)]
    occlusion = _VARIANT_OCCLUSIONS[(variant_index + 2 * family_index) % len(_VARIANT_OCCLUSIONS)]
    style = _VARIANT_STYLES[(variant_index + 3 * family_index) % len(_VARIANT_STYLES)]
    aspect = _VARIANT_ASPECTS[(variant_index + family_index) % len(_VARIANT_ASPECTS)]
    return camera, occlusion, style, aspect


def build_case(
    family_index: int,
    variant_index: int,
    *,
    seed: int = DEFAULT_SEED,
    split_salt: str = SPLIT_SALT,
) -> CorpusCase | None:
    """生成单个 case(确定性纯函数);几何/机位组合非法时返回 None。"""
    space, layout = FAMILY_MATRIX[family_index % len(FAMILY_MATRIX)]
    camera_kind, occlusion, style, aspect = _variant_strata(family_index, variant_index)
    if layout == "small" and space not in _SMALL_FOOTPRINTS:
        return None
    if layout == "narrow" and space not in _NARROW_FOOTPRINTS:
        return None

    family = f"gen-fam{family_index:02d}"
    rng = random.Random(f"{seed}|{family}|{space}|{layout}")

    built = _family_geometry_dict(space, layout, rng)
    if built is None:
        return None
    main = built["main_block"]

    camera_xy = _fit_camera(
        main["polygon"], camera_kind, door_point=main["door_point"]
    )
    camera_actual = camera_kind
    if camera_kind != "heuristic" and camera_xy is None:
        # 小面宽户型装不下离墙 350mm 的用户机位:降级 heuristic 并如实记录
        # strata(strata 必须反映实跑口径——记录 corner 却跑 heuristic 是口径欺骗)
        camera_actual = "heuristic"
        camera_xy = None

    # occlusion:主房间内放柱(partial 1 根 / heavy 2 根)。机位先行(评审 I1):
    # 柱候选若包住 eye/target 或横穿 eye→target 主视线则重抽,同 rng 继续
    # 消费,确定性不受影响;柱-柱保持 ≥60mm bbox 净距。放不下则降级并如实
    # 记录 strata(降级只发生在 24 次重抽全被拒的极端情形)。
    elements: list[dict[str, Any]] = []
    occlusion_actual = occlusion
    pillar_count = {"none": 0, "partial": 1, "heavy": 2}[occlusion]
    placed_pillars: list[list[tuple[float, float]]] = []
    for pillar_index in range(pillar_count):
        polygon = _pillar_polygon(
            main["polygon"], rng, camera_xy=camera_xy, placed=placed_pillars
        )
        if polygon is None:
            occlusion_actual = "partial" if pillar_index == 1 else "none"
            break
        placed_pillars.append(polygon)
        elements.append(
            {
                "elementId": f"r0-pillar-{pillar_index}",
                "type": "pillar",
                "roomId": "r0",
                "polygon": [[x, y] for x, y in polygon],
            }
        )

    base_case_id = (
        f"{family}-{SPACE_SUFFIX[space]}-{CAMERA_SUFFIX[camera_actual]}"
        f"-{_ASPECT_SUFFIX[aspect]}"
    )

    strata = {
        "space_type": space,
        "layout_shape": layout,
        "camera": camera_actual,
        "occlusion": occlusion_actual,
        "style": style,
        "aspect": aspect,
    }

    fixture: dict[str, Any] = {
        "alias": "",  # 去重后回填(= case_id)
        "strata": strata,
        "meta": {
            "source": "procedural_generator",
            "generator": "scripts/build_eval_corpus.py",
            "generator_seed": seed,
            "family": family,
            "variant_index": variant_index,
        },
        "rooms": built["rooms"],
        "walls": built["walls"],
        "openings": built["openings"],
        "elements": elements,
    }
    if camera_xy is not None:
        (eye, target) = camera_xy
        fixture["camera"] = {
            "eye": {"x": eye[0], "y": eye[1]},
            "target": {"x": target[0], "y": target[1]},
        }

    return CorpusCase(
        case_id=base_case_id,
        family=family,
        strata=strata,
        split=family_split(family_index, salt=split_salt),
        fixture=fixture,
    )


def build_corpus(
    *,
    seed: int = DEFAULT_SEED,
    family_count: int = DEFAULT_FAMILY_COUNT,
    variants_per_family: int = DEFAULT_VARIANTS_PER_FAMILY,
    split_salt: str = SPLIT_SALT,
) -> list[CorpusCase]:
    """全量语料:FAMILY_MATRIX × 变体轮转,非法组合剔除,按 case_id 排序。

    case_id 唯一性:同 family 变体轮转后 (camera, aspect) 可能撞车——按
    variant_index 顺序加 ``-vN`` 尾牌(N 从 2 起,见名知重复)并同步 alias;
    alias 即最终 case_id,保证 hash/manifest/落盘文件名三者同口径。
    """
    cases: list[CorpusCase] = []
    seen: dict[str, int] = {}
    for family_index in range(family_count):
        for variant_index in range(variants_per_family):
            case = build_case(
                family_index, variant_index, seed=seed, split_salt=split_salt
            )
            if case is None:
                continue
            occurrence = seen.get(case.case_id, 0) + 1
            seen[case.case_id] = occurrence
            if occurrence > 1:
                case = CorpusCase(
                    case_id=f"{case.case_id}-v{occurrence}",
                    family=case.family,
                    strata=case.strata,
                    split=case.split,
                    fixture=case.fixture,
                )
            case.fixture["alias"] = case.case_id
            cases.append(case)
    return sorted(cases, key=lambda case: case.case_id)


def manifest_document(
    cases: list[CorpusCase], *, eval_set: str = EVAL_SET
) -> dict[str, Any]:
    """CorpusCase 列表 → eval-manifest-v1 文档(只含脱敏字段 + hash)。"""
    return {
        "schema_version": "eval-manifest-v1",
        "eval_set": eval_set,
        "cases": [
            {
                "case_id": case.case_id,
                "alias": case.case_id,
                "scene_spec_hash": case.scene_spec_hash,
                "strata": case.strata,
                "split": case.split,
                "outputs_per_case": OUTPUTS_PER_CASE,
            }
            for case in cases
        ],
    }


def fixture_json_text(fixture: dict[str, Any]) -> str:
    return json.dumps(fixture, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


# ---------------------------------------------------------------------------
# Q1/Q2 程序化负样本(确定性 PIL 生成;PNG 字节 git-ignore,仓库只存清单 + hash)
# ---------------------------------------------------------------------------


def _png_bytes(image: Any) -> bytes:
    buffer = io.BytesIO()
    # Pillow 默认 PNG 压缩会受宿主 zlib 实现影响。无压缩输出在受支持平台上
    # 字节稳定，使负样本清单的 content_sha256 可在 macOS/Linux 复算。
    image.save(buffer, format="PNG", compress_level=0, optimize=False)
    return buffer.getvalue()


def _noise_image(size: tuple[int, int], *, seed: int) -> Any:
    """确定性满幅噪声图(photo-like 基底)——与 test_quality_q2.py 语料同构造。"""
    from PIL import Image

    rng = random.Random(seed)
    image = Image.new("RGB", size)
    image.putdata([(rng.randrange(256),) * 3 for _ in range(size[0] * size[1])])
    return image


#: 公开别名(B1.8 评审):score_quality_rules 的干净正样本与负样本共享同一
#: 噪声基底构造——「检出 vs 误杀」对比的是同分布基底上有无伪影,这要求
#: 构造器是跨模块的正式口径而非私有借用;私有名保留供模块内既有调用。
noise_image = _noise_image
png_bytes = _png_bytes


def _wireframe_global() -> bytes:
    from PIL import ImageDraw

    image = _noise_image((384, 384), seed=1)
    draw = ImageDraw.Draw(image)
    for k in range(4, 380, 16):
        draw.line([(k, 0), (k, 383)], fill=(30, 30, 30), width=1)
        draw.line([(0, k), (383, k)], fill=(30, 30, 30), width=1)
    return _png_bytes(image)


def _wireframe_local() -> bytes:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (384, 384), (226, 220, 210))
    draw = ImageDraw.Draw(image)
    colors = [
        (226, 220, 210), (214, 205, 190), (200, 190, 175), (232, 228, 220),
        (210, 200, 185), (190, 180, 168), (224, 214, 198), (206, 196, 182),
        (218, 208, 192),
    ]
    for row in range(4):
        for col in range(4):
            draw.rectangle(
                (col * 96, row * 96, col * 96 + 95, row * 96 + 95),
                fill=colors[(row * 4 + col) % len(colors)],
            )
    for index in range(9):
        k = 130 + index * 16
        draw.line([(k, 130), (k, 258)], fill=(30, 30, 30), width=1)
        draw.line([(130, k), (258, k)], fill=(30, 30, 30), width=1)
    return _png_bytes(image)


def _overexposed() -> bytes:
    from PIL import ImageDraw

    image = _noise_image((384, 384), seed=10)
    ImageDraw.Draw(image).rectangle((0, 0, 383, 240), fill=(255, 255, 255))
    return _png_bytes(image)


def _underexposed() -> bytes:
    from PIL import ImageDraw

    image = _noise_image((384, 384), seed=11)
    ImageDraw.Draw(image).rectangle((48, 48, 335, 335), fill=(0, 0, 0))
    return _png_bytes(image)


def _letterbox() -> bytes:
    from PIL import ImageDraw

    image = _noise_image((384, 384), seed=13)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 383, 39), fill=(0, 0, 0))
    draw.rectangle((0, 344, 383, 383), fill=(0, 0, 0))
    return _png_bytes(image)


def _corruption_block() -> bytes:
    from PIL import ImageDraw

    image = _noise_image((384, 384), seed=16)
    ImageDraw.Draw(image).rectangle((96, 96, 223, 223), fill=(200, 40, 40))
    return _png_bytes(image)


def _blank_solid() -> bytes:
    from PIL import Image

    return _png_bytes(Image.new("RGB", (384, 384), (200, 200, 200)))


def _truncated_png() -> bytes:
    """截断 PNG(前 40% 字节):PIL 严格解码失败 → Q1 decode_failed 口径。"""
    full = _noise_image((384, 384), seed=21)
    data = _png_bytes(full)
    return data[: int(len(data) * 0.4)]


#: 负样本注册表:name → (类别, 期望 issue code, 构造器)。
#: expected_issue_code 与 error_codes 的稳定码对齐(B1.8 统计规则命中率的
#: ground truth);构造器全部确定性(种子内嵌),重跑字节恒同。
NEGATIVE_BUILDERS: dict[str, tuple[str, str, Any]] = {
    "wireframe-global": (
        "q2_wireframe",
        error_codes.QUALITY_WIREFRAME_LEAK_GLOBAL,
        _wireframe_global,
    ),
    "wireframe-local": (
        "q2_wireframe",
        error_codes.QUALITY_WIREFRAME_LEAK_LOCAL,
        _wireframe_local,
    ),
    "overexposed": (
        "q2_exposure",
        error_codes.QUALITY_TECHNICAL_OVEREXPOSED,
        _overexposed,
    ),
    "underexposed": (
        "q2_exposure",
        error_codes.QUALITY_TECHNICAL_UNDEREXPOSED,
        _underexposed,
    ),
    "letterbox-border": (
        "q2_border",
        error_codes.QUALITY_TECHNICAL_ABNORMAL_BORDER,
        _letterbox,
    ),
    "corruption-block": (
        "q2_corruption",
        error_codes.QUALITY_TECHNICAL_CORRUPTION,
        _corruption_block,
    ),
    "blank-solid": (
        "q1_blank",
        error_codes.QUALITY_TECHNICAL_BLANK,
        _blank_solid,
    ),
    "truncated-file": (
        "q1_decode",
        error_codes.QUALITY_TECHNICAL_DECODE_FAILED,
        _truncated_png,
    ),
}


def negatives_manifest_entries() -> list[dict[str, Any]]:
    """负样本清单条目(name/category/期望码/内容 hash);字节由 CLI 落盘。"""
    entries = []
    for name in sorted(NEGATIVE_BUILDERS):
        category, expected_code, builder = NEGATIVE_BUILDERS[name]
        payload = builder()
        entries.append(
            {
                "name": name,
                "category": category,
                "expected_issue_code": expected_code,
                "file": f"runs/{name}.png",
                "content_sha256": hashlib.sha256(payload).hexdigest(),
            }
        )
    return entries


# ---------------------------------------------------------------------------
# 双评分员标注表(B1:技术质量 + Q2 伪影;_a/_b/_final 约定同 OPENING_SCORE_COLUMNS)
# ---------------------------------------------------------------------------

TECHNICAL_SCORE_COLUMNS = [
    "eval_set", "case_id", "attempt_alias", "output_index",
    "decode_ok_a", "format_ok_a", "blank_or_solid_a", "overexposed_a",
    "underexposed_a", "abnormal_border_a", "wireframe_a", "corruption_a",
    "decode_ok_b", "format_ok_b", "blank_or_solid_b", "overexposed_b",
    "underexposed_b", "abnormal_border_b", "wireframe_b", "corruption_b",
    "decode_ok_final", "format_ok_final", "blank_or_solid_final",
    "overexposed_final", "underexposed_final", "abnormal_border_final",
    "wireframe_final", "corruption_final",
    "note",
]

#: 三态布尔列(1/0 留白=未评)与枚举列(wireframe: none|local|global)
TECHNICAL_FLAG_PAIRS: list[tuple[str, str]] = [
    (f"{flag}_a", f"{flag}_b")
    for flag in (
        "decode_ok", "format_ok", "blank_or_solid", "overexposed",
        "underexposed", "abnormal_border", "wireframe", "corruption",
    )
]


def annotation_sheet_rows(
    manifest: dict[str, Any],
    *,
    attempt_alias: str,
    outputs_per_case: int | None = None,
) -> list[dict[str, Any]]:
    """标注表行:每 (case, output_index) 一行,评分列留白。

    attempt_alias 是评测 run 的别名(非 DB attempt id,§11);output_index
    从 0 起,对应 manifest 的 outputs_per_case 次独立 generation。
    """
    rows: list[dict[str, Any]] = []
    for case in manifest["cases"]:
        count = outputs_per_case or case["outputs_per_case"]
        for output_index in range(count):
            rows.append(
                {
                    "eval_set": manifest["eval_set"],
                    "case_id": case["case_id"],
                    "attempt_alias": attempt_alias,
                    "output_index": output_index,
                    "note": "",
                }
            )
    return rows


def _tri(value: Any) -> str:
    """三态布尔格归一:'1/true/yes' → '1','0/false/no' → '0',其余(留白)→ ''。"""
    text = str(value or "").strip().lower()
    if text in {"1", "true", "yes", "y"}:
        return "1"
    if text in {"0", "false", "no", "n"}:
        return "0"
    return ""


def _enum_cell(value: Any, allowed: set[str]) -> str:
    text = str(value or "").strip()
    return text if text in allowed else ""


def _agree(a: str, b: str) -> bool:
    """双评分员一致口径:双方都留白视为未评(不一致——需补评,不是共识)。"""
    return a != "" and a == b


def adjudicate_annotation_rows(
    rows: list[dict[str, Any]],
    *,
    rater_alias_a: str,
    rater_alias_b: str,
    adjudicator_alias: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """填好的标注表行 → (human-annotation-v1 records, 分歧表行)。

    规则(冻结):
    - 八格全部一致 → status=agree,final 取共识值;否则 status=adjudicated,
      final 取该行 *_final 列(**整行**由仲裁员重填定稿,不做逐格回落——
      部分填写的 final 行按缺失论),并记 adjudicator_alias;
    - wireframe local/global → q2_artifacts wireframe_leak(scope);
      overexposed/underexposed/abnormal_border/corruption=1 → 对应 artifact,
      scope=global;blank_or_solid=1 → technical code quality_technical_blank;
    - 全部通过 → label=pass;任何一格缺失(留白)→ label=unknown。
    """
    records: list[dict[str, Any]] = []
    disagreements: list[dict[str, Any]] = []
    for row in rows:
        cells: dict[str, tuple[str, str, str]] = {}
        missing = False
        for flag_a, flag_b in TECHNICAL_FLAG_PAIRS:
            flag = flag_a[:-2]
            va = str(row.get(flag_a, "")).strip()
            vb = str(row.get(flag_b, "")).strip()
            vf = str(row.get(f"{flag}_final", "")).strip()
            if flag == "wireframe":
                na = _enum_cell(va, {"none", "local", "global"})
                nb = _enum_cell(vb, {"none", "local", "global"})
                nf = _enum_cell(vf, {"none", "local", "global"})
            else:
                na, nb, nf = _tri(va), _tri(vb), _tri(vf)
            if na == "" or nb == "":
                missing = True
            cells[flag] = (na, nb, nf)

        agree = all(_agree(va, vb) for va, vb, _ in cells.values()) and not missing
        final_cells = (
            {flag: va for flag, (va, _, _) in cells.items()}
            if agree
            else {flag: vf for flag, (_, _, vf) in cells.items()}
        )
        if not agree:
            disagreements.append(row)
            if any(value == "" for value in final_cells.values()):
                missing = True

        technical, artifacts = _labels_from_cells(final_cells, missing=missing)
        technical_a, artifacts_a = _labels_from_cells(
            {flag: va for flag, (va, _, _) in cells.items()},
            missing=any(va == "" for va, _, _ in cells.values()),
        )
        technical_b, artifacts_b = _labels_from_cells(
            {flag: vb for flag, (_, vb, _) in cells.items()},
            missing=any(vb == "" for _, vb, _ in cells.values()),
        )

        record: dict[str, Any] = {
            "case_id": row["case_id"],
            "output_ref": {
                "attempt_alias": row["attempt_alias"],
                "output_index": int(row["output_index"]),
            },
            "raters": [
                {
                    "rater_alias": rater_alias_a,
                    "technical": technical_a,
                    "q2_artifacts": artifacts_a,
                },
                {
                    "rater_alias": rater_alias_b,
                    "technical": technical_b,
                    "q2_artifacts": artifacts_b,
                },
            ],
            "adjudication": {
                "status": "agree" if agree else "adjudicated",
                "final": {"technical": technical, "q2_artifacts": artifacts},
            },
        }
        if not agree:
            record["adjudication"]["adjudicator_alias"] = adjudicator_alias or "unknown"
        note = str(row.get("note") or "").strip()
        if note:
            record["adjudication"]["note"] = note
        records.append(record)
    return records, disagreements


def _labels_from_cells(
    cells: dict[str, str], *, missing: bool
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """八格终值 → (technical_label, q2_artifacts)(schema $defs 口径)。"""
    if missing:
        return {"label": "unknown", "codes": []}, []
    codes: list[str] = []
    artifacts: list[dict[str, Any]] = []
    if cells["decode_ok"] == "0":
        codes.append(error_codes.QUALITY_TECHNICAL_DECODE_FAILED)
    if cells["format_ok"] == "0":
        codes.append(error_codes.QUALITY_TECHNICAL_FORMAT_MISMATCH)
    if cells["blank_or_solid"] == "1":
        codes.append(error_codes.QUALITY_TECHNICAL_BLANK)
    if cells["overexposed"] == "1":
        codes.append(error_codes.QUALITY_TECHNICAL_OVEREXPOSED)
        artifacts.append({"artifact": "overexposed", "scope": "global", "bbox": None})
    if cells["underexposed"] == "1":
        codes.append(error_codes.QUALITY_TECHNICAL_UNDEREXPOSED)
        artifacts.append({"artifact": "underexposed", "scope": "global", "bbox": None})
    if cells["abnormal_border"] == "1":
        codes.append(error_codes.QUALITY_TECHNICAL_ABNORMAL_BORDER)
        artifacts.append({"artifact": "abnormal_border", "scope": "global", "bbox": None})
    if cells["wireframe"] in {"local", "global"}:
        codes.append(
            error_codes.QUALITY_WIREFRAME_LEAK_LOCAL
            if cells["wireframe"] == "local"
            else error_codes.QUALITY_WIREFRAME_LEAK_GLOBAL
        )
        artifacts.append(
            {"artifact": "wireframe_leak", "scope": cells["wireframe"], "bbox": None}
        )
    if cells["corruption"] == "1":
        codes.append(error_codes.QUALITY_TECHNICAL_CORRUPTION)
        artifacts.append({"artifact": "corruption", "scope": "global", "bbox": None})

    label = "pass" if not codes and not artifacts else "fail"
    return {"label": label, "codes": codes}, artifacts


def annotation_document(
    records: list[dict[str, Any]], *, eval_set: str
) -> dict[str, Any]:
    return {
        "schema_version": "human-annotation-v1",
        "eval_set": eval_set,
        "records": records,
    }
