import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from typing import Any

from app.domains.rendering.control_maps import Point2D, SpatialModel, select_target_room
from app.domains.rendering.perspective import FurnitureSpot, VisibleOpening
from app.domains.rendering.room_openings import openings_for_room
from app.domains.rendering.semantic_map import (
    SEMANTIC_PALETTE_LEGEND,
    SEMANTIC_PALETTE_VERSION,
    semantic_palette_legend,
)

# 屏幕方位(相机 forward 相对,visible_openings.orientation)→ 中文方位词
_ORIENTATION_CN = {"left": "左侧", "front": "中部", "right": "右侧"}
_WALL_PLANE_CN = {
    "left": "左侧纵深墙面",
    "front": "正面墙",
    "right": "右侧纵深墙面",
}


def _door_anchor_sentence(openings: list[VisibleOpening]) -> str | None:
    """可见门洞的方位锚定句:把每处门钉在画面位置上。

    真机失真案例(2026-07-13 两起):门面积小/透视斜/与家具框线相邻时,
    笼统的"黑色矩形是门"会被无视——门被画成窗或格栅装饰。按 left/front/right
    点名后模型对"哪里必须是门"有明确锚点。
    """
    doors = [vo for vo in openings if vo.kind == "door"]
    if not doors:
        return None
    spots = "、".join(
        f"画面{_ORIENTATION_CN.get(vo.orientation, '中部')}" for vo in doors
    )
    return (
        f"{spots}的黑色实心矩形是门洞（不是窗户、画框、格栅或黑色家具），"
        "请在这些位置绘制门，不得画成窗或装饰线条。"
    )


def _no_window_sentence(openings: list[VisibleOpening] | None) -> str | None:
    """当前机位可见范围内无窗时显式声明——"室内必有窗采光"先验会让模型凭空造窗
    (真机失真案例:南墙真窗在身后,远墙被编造出百叶窗)。有窗机位不注入,不误伤。"""
    if openings is None:
        return None
    if any(vo.kind == "window" for vo in openings):
        return None
    return (
        "当前视角范围内没有窗户：不要在画面中添加任何窗户或百叶窗，"
        "采光以室内灯光为主。"
    )


def _no_door_sentence(openings: list[VisibleOpening] | None) -> str | None:
    """当前机位没有可见门时钉死连续墙面，抑制卧室模板凭空补门。

    与 ``_no_window_sentence`` 同样只在可见开口集合已计算时启用；未知开口信息
    不做否定，避免误删真实门洞。
    """
    if openings is None:
        return None
    if any(vo.kind == "door" for vo in openings):
        return None
    return (
        "当前视角范围内没有可见门、门框或门洞：画面中的墙面必须保持连续完整，"
        "不得凭空增加通往其他空间的门或墙面开口。"
    )


def _window_anchor_sentence(openings: list[VisibleOpening]) -> str | None:
    """同时锚定窗的画面位置和实际墙面，防止侧墙窗被模型摊平到正面墙。"""
    windows = [opening for opening in openings if opening.kind == "window"]
    if not windows:
        return None
    anchors: list[str] = []
    for window in windows:
        screen_position = _ORIENTATION_CN.get(window.orientation, "中部")
        wall_plane = _WALL_PLANE_CN.get(window.wall_plane or "")
        if wall_plane is None:
            anchors.append(f"画面{screen_position}的天蓝色区域")
        else:
            anchors.append(
                f"画面{screen_position}、位于{wall_plane}的天蓝色区域"
            )
    return (
        "、".join(anchors)
        + "是窗户（包括落地窗、飘窗或玻璃窗），不是门、门洞或木门。"
        "每扇窗必须保留玻璃、窗框和原有分格，并留在对应墙面和平面内，"
        "不得改成任何门扇或门框，不得跨过墙角移动到相邻墙面；"
        "侧墙窗不得改到正面墙或家具后方。"
    )


def _furniture_anchor_sentence(spots: list[FurnitureSpot] | None) -> str | None:
    """家具占位框的身份对应表(第三轮,2026-07-13):框位置对但身份丢失时,
    B 跳按客厅模板重排(沙发挪去贴墙、电视柜换墙,轴线关系尽失)。
    按画面从左到右点名每件家具的位置(左/中/右 × 近/远),身份即被锚定。
    """
    if not spots:
        return None
    ordered = sorted(spots, key=lambda spot: spot.norm_x)
    depths = sorted(spot.depth_m for spot in ordered)
    median_depth = depths[len(depths) // 2]
    parts: list[str] = []
    for spot in ordered:
        zone = "左侧" if spot.norm_x < 1 / 3 else ("右侧" if spot.norm_x > 2 / 3 else "中部")
        distance = "近处" if spot.depth_m <= median_depth else "远处"
        parts.append(f"{spot.name}在画面{zone}{distance}")
    exact_centers = "、".join(
        f"{spot.name}=({spot.norm_x * 100:.0f}%,{spot.norm_y * 100:.0f}%)"
        for spot in ordered
    )
    return (
        "各家具占位框的对应位置：" + "、".join(parts)
        + "。以画面左上角为(0%,0%)，各家具地面落位中心约为："
        + exact_centers
        + "。请严格按图2轮廓及上述中心坐标生成家具，不得调换彼此的位置，也不得"
        "平移、合并或让彼此占地范围发生重叠。"
    )


# 摆位关系语义(与布局求解器 RULESET 2 一致,文本与几何天然不矛盾):
# 家具身份锚定后再钉相对关系,防止实体化时组关系被"常见客厅模板"重排
_FURNITURE_RELATIONS: list[tuple[frozenset[str], str]] = [
    (frozenset({"沙发", "电视柜"}), "电视柜与沙发面对面摆放"),
    (
        frozenset({"沙发", "茶几"}),
        "茶几位于沙发正前方，茶几中心与沙发中心线对齐，茶几和沙发前沿之间保留"
        "正常通行间距；两者不得左右错位、贴合、穿插或占地重叠",
    ),
]


def _furniture_relation_sentence(furniture_names: list[str] | None) -> str | None:
    if not furniture_names:
        return None
    names = set(furniture_names)
    clauses = [text for required, text in _FURNITURE_RELATIONS if required <= names]
    if not clauses:
        return None
    return "；".join(clauses) + "。"


def _furniture_checklist(furniture_names: list[str]) -> str:
    """家具清单(去重保序,重复计数):['床头柜','床头柜'] → '床头柜×2'。"""
    counts: Counter[str] = Counter()
    ordered: list[str] = []
    for name in furniture_names:
        if name not in counts:
            ordered.append(name)
        counts[name] += 1
    return "、".join(
        f"{name}×{counts[name]}" if counts[name] > 1 else name for name in ordered
    )


def _bathroom_fixture_sentence(furniture_names: list[str] | None) -> str | None:
    names = set(furniture_names or [])
    required = {"马桶", "洗手台", "淋浴"}
    if not required <= names:
        return None
    return (
        "必须完整且清晰地生成三类卫生间洁具：马桶应呈现可辨认的坐便器与水箱，"
        "洗手台应呈现台盆与水龙头，淋浴区应呈现花洒和可通行的淋浴空间；"
        "三者必须分别位于图2各自颜色轮廓的独立占地范围内，保持各自中心、前后"
        "顺序和相互间距，不得按常见卫生间模板重新排列；三者不得缺失、互相替代、"
        "合并、穿插或重叠，也不得把洗手台画成厨房水槽、橱柜或岛台。"
    )


def _shower_installation_sentence(furniture_names: list[str] | None) -> str | None:
    if "淋浴" not in set(furniture_names or []):
        return None
    return (
        "淋浴区必须按真实施工方式生成：薄底盘或挡水条水平贴地，透明玻璃围挡、"
        "玻璃门及其边框必须竖直并固定在墙面或地面上，花洒安装在墙面；"
        "不得让玻璃板、玻璃门、金属框或淋浴隔断倒伏、倾斜、脱落或平铺在地面。"
    )


def _living_dining_furniture_sentence(
    room_type: str,
    furniture_names: list[str] | None,
) -> str | None:
    names = set(furniture_names or [])
    if "餐桌" not in names or not any(
        keyword in room_type for keyword in ("客餐厅", "客厅", "餐厅")
    ):
        return None
    clauses = [
        "餐桌落位必须生成一套可辨认、可正常使用的完整餐桌椅组合：一张有桌面和桌腿的"
        "餐桌，以及围绕餐桌合理摆放的配套餐椅；每把餐椅必须拥有独立占地，椅座中心"
        "位于桌面外缘之外并朝向餐桌，桌椅之间保留清晰缝隙，不得穿模或堆叠",
        "不得遗漏餐桌或餐椅，不得把餐桌落位替换成木板、地台、长凳、矮柜、电视柜、"
        "第二张茶几或其他低矮平台",
    ]
    if {"沙发", "茶几"} <= names:
        clauses.append(
            "沙发与茶几组成客厅区，餐桌椅组成独立餐厅区；两个功能区都必须完整保留，"
            "不得合并、互换或用一组家具代替另一组"
        )
    return "；".join(clauses) + "。"


@dataclass(frozen=True)
class RenderPrompt:
    prompt: str
    negative_prompt: str


_BASE_NEGATIVES = [
    "文字",
    "水印",
    "人物",
    "变形",
    "低质量",
    "畸变透视",
    "家具比例过大",
    "家具近景特写",
    "家具占满画面",
    "前景家具遮挡空间",
    "主要家具被裁切",
]

_OVERVIEW_COMPOSITION = (
    "构图：以展示空间整体为主，采用自然广角的全景视角，"
    "清楚呈现主要墙面、地面和天花边界，保留空间纵深与通行动线；"
    "家具不得被放大，应保持控制图中的真实尺度，不得占据画面主体或形成近景遮挡，"
    "主要家具应完整入镜。"
)

_CAMERA_LOCK = (
    "机位与构图硬约束：图1和图2使用同一最终出图机位，其像素坐标就是最终画面的"
    "取景基准；必须保持相机位置、朝向、水平线、透视消失点、可见墙面及画面裁切关系"
    "与控制图一致。不得旋转、镜像、反向取景、切换到房间另一侧或重新选择主墙；"
    "门、窗、墙角和家具占位必须留在控制图对应的画面位置与相对大小。"
)

_STYLE_REFERENCE_LOCK = (
    "图3仅用于材质、颜色、灯光、软装和家具审美参考，不承载任何结构事实；"
    "图1白模和图2语义图的墙体、门窗、房间形状、家具数量与位置、相机和裁切关系"
    "优先级最高，图3不得覆盖、移动、增删或重新解释这些内容。"
)

RENDER_PROMPT_TEMPLATE_VERSION = "render-prompt-v7"
RENDER_PROMPT_TEMPLATE_HASH = hashlib.sha256(
    json.dumps(
        {
            "version": RENDER_PROMPT_TEMPLATE_VERSION,
            "base_negatives": _BASE_NEGATIVES,
            "overview_composition": _OVERVIEW_COMPOSITION,
            "camera_lock": _CAMERA_LOCK,
            "style_reference_lock": _STYLE_REFERENCE_LOCK,
            "semantic_palette_version": SEMANTIC_PALETTE_VERSION,
            "semantic_palette_legend": SEMANTIC_PALETTE_LEGEND,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
).hexdigest()


def _bedroom_atmosphere_sentence(
    room_type: str,
    visible_openings: list[VisibleOpening] | None,
) -> str | None:
    if not any(keyword in room_type for keyword in ("卧室", "主卧", "次卧")):
        return None
    window_treatment = ""
    if visible_openings and any(item.kind == "window" for item in visible_openings):
        window_treatment = (
            "真实窗采用通高纱帘与简洁侧帘，引入柔和自然光，但不得改变窗的位置和尺寸。"
        )
    return (
        "卧室整体气质参考高品质现代样板间：以暖灰、浅米色和低饱和木色为主，"
        "使用有质感的软包床、分层床品、床边地毯、简洁床头柜和暖光床头灯，"
        "墙面采用克制的护墙板或木饰面层次，避免毛坯感和整屋单一灰白材质。"
        + window_treatment
        + "构图上床是主体之一而不是画面全部：床应完整入镜，约占画面宽度45%至55%，"
        "衣柜退居侧面或背景，不得贴近镜头形成高大屏障；"
        "家具合计不得封满画面，至少保留约三分之一画面展示连续墙面、地面、顶面和空间纵深。"
    )


class RenderPromptBuilder:
    def build(
        self,
        model: SpatialModel | None,
        room_type: str,
        style_name: str,
        style_prompt_config: dict[str, Any] | None,
        has_control_image: bool = False,
        room_id: str | None = None,
        furniture_plan_text: str = "",
        visible_openings: list[VisibleOpening] | None = None,
        render_mode: str = "reference",
        control_map_style: str = "lineart",
        furniture_wireframe: bool = False,
        furniture_filled: bool = False,
        furniture_footprint: bool = False,
        furniture_directional: bool = False,
        furniture_spots: list[FurnitureSpot] | None = None,
        furniture_names: list[str] | None = None,
        has_style_reference: bool = False,
        semantic_palette_version: str = SEMANTIC_PALETTE_VERSION,
    ) -> RenderPrompt:
        config = style_prompt_config or {}
        visible_opening_ids = (
            {vo.id for vo in visible_openings} if visible_openings is not None else None
        )
        sentences = [f"为{room_type}生成一张写实室内设计效果图。"]

        style_keywords = "、".join(self._str_list(config.get("style_keywords")))
        style_line = f"风格：{style_name}"
        if style_keywords:
            style_line += f"，关键词：{style_keywords}"
        sentences.append(style_line + "。")

        materials = "、".join(self._str_list(config.get("material_keywords")))
        if materials:
            sentences.append(f"主要材质：{materials}。")
        lighting = config.get("lighting")
        if isinstance(lighting, str) and lighting:
            sentences.append(f"灯光：{lighting}。")
        bedroom_atmosphere = _bedroom_atmosphere_sentence(
            room_type,
            visible_openings,
        )
        if bedroom_atmosphere:
            sentences.append(bedroom_atmosphere)

        geometry = self._geometry_sentence(model, room_type, room_id, visible_opening_ids)
        if geometry:
            sentences.append(geometry)

        if has_control_image:
            if control_map_style in {"solid", "semantic"}:
                if has_style_reference:
                    sentences.append(
                        "输入包含三张图：图1是白模结构控制图，图2是同机位语义分区图，"
                        "图3是风格参考图；图1和图2表达同一房间、同一机位，必须同时遵守。"
                    )
                    sentences.append(_STYLE_REFERENCE_LOCK)
                else:
                    sentences.append(
                        "输入包含两张同机位控制图：图1是白模结构控制图，图2是语义分区图；"
                        "两图表达同一房间、同一机位，必须同时遵守。"
                    )
                sentences.append(
                    semantic_palette_legend(
                        furniture_names,
                        version=semantic_palette_version,
                        furniture_marker_style=(
                            "footprint" if furniture_footprint else "filled"
                        ),
                    )
                )
            sentences.append(_CAMERA_LOCK)
            # edit:指令式重绘口吻(编辑模型);reference:参考图口吻(默认)。措辞随
            # 模型能力配置切换,参考图模式为配置回退(OPT1-11)。
            # 图文一致(蓝图 §5-⑥)+ 防增减:控制图已定门窗位置,prompt 再钳一道
            # "不得增减"——spike ②″ 实测对门形式与防幻觉有效
            if render_mode == "edit":
                lead = (
                    "图1白模和图2语义图是房间的结构参考图。请将其重绘为写实的室内设计效果图，"
                    "严格保持墙体、门、窗的位置与房间结构不变，不要增加或删减任何门窗；"
                )
            else:
                lead = (
                    "严格保持参考图中的墙体、门、窗位置与房间结构，"
                    "不要增加或删减任何门窗；"
                )
            tail = furniture_plan_text or "在此空间内布置合适的家具与软装。"
            sentences.append(lead + tail)
            # solid 配方:门=实心黑矩形。窗光先验强,机位正对门时门常被画成大窗
            # (2026-07-13 真机失真案例)——有可见开口信息时按方位锚定(视角内无门则
            # 不提门,避免诱导);无开口信息时保底通用句
            if control_map_style == "solid":
                has_visible_door = (
                    visible_openings is None
                    or any(item.kind == "door" for item in visible_openings)
                )
                if has_visible_door:
                    sentences.append(
                        "图1中的黑色门洞与图2中的蓝色门区是同一个门，"
                        "门区必须保持为门，不得改成衣柜、橱柜、储物柜或其他家具。"
                    )
                if visible_openings is not None:
                    anchor = _door_anchor_sentence(visible_openings)
                    if anchor:
                        sentences.append(anchor)
                else:
                    sentences.append(
                        "参考图中的黑色实心矩形是门洞（不是窗户、画框或黑色家具），"
                        "请在对应位置绘制门，不得画成窗。"
                    )
            no_door = _no_door_sentence(visible_openings)
            if no_door:
                sentences.append(no_door)
            no_window = _no_window_sentence(visible_openings)
            if no_window:
                sentences.append(no_window)
            elif visible_openings is not None:
                window_anchor = _window_anchor_sentence(visible_openings)
                if window_anchor:
                    sentences.append(window_anchor)
            # LI-4 家具体块:线框语义必须在第一跳声明——只靠 controlnet 线吸附时,
            # 框会被画成金属架/货架且家具自行摆位(2026-07-13 真机失真案例),
            # 第二跳只能清理框残影、救不回位置
            if furniture_footprint:
                sentences.append(
                    "图2中的彩色粗线矩形仅是家具平面落位标记，不是家具外观、材质或"
                    "实体几何：颜色按图例标识家具类别，轮廓表示占地位置、尺寸和旋转"
                    "方向。请在每个轮廓位置生成对应类别的真实完整家具，并让成品家具"
                    "自然覆盖该落位范围；最终效果图中不得保留彩色线、纯色方块、占位盒"
                    "或其他代理几何。图1只约束墙地顶和门窗结构。"
                )
            elif furniture_wireframe:
                sentences.append(
                    "参考图中的细线立方体框是家具摆放占位标记：请在每个框的位置生成"
                    "一件与其体量相符的实体家具（如沙发、茶几、餐桌、柜体、床、衣柜），"
                    "必须有实体材质与体积，不要把线框画成金属架、货架、衣架空框或线描轮廓，"
                    "成图中不得残留任何线框。"
                )
            elif furniture_filled:
                sentences.append(
                    "图1中的灰色实体几何块与图2中的家具语义色块是同一家具占位："
                    "请在对应位置生成与其体量相符的实体家具，保持位置、朝向和大致尺寸，"
                    "不得把家具移到门洞处，也不得用家具遮挡门窗。"
                )
                if furniture_directional:
                    sentences.append(
                        "方向性几何必须严格遵守：床体一端的高薄板是床头板，"
                        "沙发一侧的高背板是靠背；床头板和沙发靠背所在方向及其贴靠墙面"
                        "不得翻转、旋转或移动到其他墙面。"
                    )
            if furniture_footprint or furniture_wireframe or furniture_filled:
                bathroom_fixtures = _bathroom_fixture_sentence(furniture_names)
                if bathroom_fixtures:
                    sentences.append(bathroom_fixtures)
                shower_installation = _shower_installation_sentence(furniture_names)
                if shower_installation:
                    sentences.append(shower_installation)
                living_dining_furniture = _living_dining_furniture_sentence(
                    room_type,
                    furniture_names,
                )
                if living_dining_furniture:
                    sentences.append(living_dining_furniture)
                anchor_furniture = _furniture_anchor_sentence(furniture_spots)
                if anchor_furniture:
                    sentences.append(anchor_furniture)
                relations = _furniture_relation_sentence(furniture_names)
                if relations:
                    sentences.append(relations)

        sentences.append(_OVERVIEW_COMPOSITION)
        sentences.append(
            "要求：保留合理的房间比例与门窗位置，自然采光，材质统一，"
            "居住感真实，构图整洁，eye-level 透视视角。"
        )

        negatives = list(_BASE_NEGATIVES)
        if has_control_image:
            negatives.extend(
                [
                    "切换视角",
                    "反向视角",
                    "镜像构图",
                    "相机旋转",
                    "机位漂移",
                    "重新选择主墙",
                    "门窗屏幕位置漂移",
                ]
            )
        if furniture_wireframe:
            negatives.extend(["金属框架", "空心盒子", "货架", "线框家具"])
        if furniture_footprint:
            negatives.extend(
                [
                    "彩色方块",
                    "纯色方块家具",
                    "家具占位盒",
                    "几何代理块",
                    "彩色地面标记",
                    "未实体化家具",
                ]
            )
        if furniture_footprint or furniture_wireframe or furniture_filled:
            negatives.extend(["家具移位", "家具遮挡门窗", "门洞变成柜体"])
        if visible_openings and any(item.kind == "window" for item in visible_openings):
            negatives.extend(
                [
                    "窗户跨墙移位",
                    "窗户变成门",
                    "落地窗变成木门",
                    "玻璃窗变成门扇",
                ]
            )
        if visible_openings is not None:
            if any(item.kind == "door" for item in visible_openings):
                negatives.extend(["额外门", "新增门洞", "门数量错误"])
            else:
                negatives.extend(["凭空出现的门", "门框", "门洞", "墙面开口"])
        if _bathroom_fixture_sentence(furniture_names):
            negatives.extend(["厨房水槽", "厨房岛台", "洁具缺失"])
        if _shower_installation_sentence(furniture_names):
            negatives.extend(
                [
                    "倒地玻璃板",
                    "平铺玻璃门",
                    "脱落淋浴隔断",
                    "倾倒淋浴房",
                    "地面玻璃框",
                ]
            )
        if _living_dining_furniture_sentence(room_type, furniture_names):
            negatives.extend(
                [
                    "餐桌缺失",
                    "餐椅缺失",
                    "餐桌变木板",
                    "餐桌变地台",
                    "桌椅重叠",
                    "餐椅穿过桌面",
                    "餐椅堆叠",
                    "家具变矮台",
                    "客餐厅功能区混淆",
                ]
            )
        if bedroom_atmosphere:
            negatives.extend(
                [
                    "毛坯房",
                    "白模质感",
                    "整屋单一灰白材质",
                    "床垫近景",
                    "柜体贴近镜头",
                    "家具封满画面",
                ]
            )
        style_negative = config.get("negative_prompt")
        if isinstance(style_negative, str) and style_negative:
            negatives.append(style_negative)

        return RenderPrompt(prompt="".join(sentences), negative_prompt="、".join(negatives))

    def _geometry_sentence(
        self,
        model: SpatialModel | None,
        room_type: str,
        room_id: str | None,
        visible_opening_ids: set[str] | None = None,
    ) -> str:
        if model is None:
            return ""
        room = select_target_room(model.rooms, room_id, room_type)
        if room is None:
            # 宁缺毋滥:定位不到目标房间时不写空间信息,避免拿全户型数据误导模型
            return ""
        parts: list[str] = []
        footprint = self._footprint(room.polygon)
        if footprint is not None:
            parts.append(f"约{footprint[0]:.1f}m×{footprint[1]:.1f}m")
        if room.area is not None:
            parts.append(f"面积约{room.area:.0f}㎡")
        # 只数归属目标房间(贴边判定)的门窗;OPT1-10 落地后传入可见开口集进一步过滤,
        # 保持与控制图内容图文一致
        room_openings = openings_for_room(room, model.openings)
        if visible_opening_ids is not None:
            room_openings = [
                opening for opening in room_openings if opening.id in visible_opening_ids
            ]
        counts = Counter(opening.kind for opening in room_openings)
        opening_parts: list[str] = []
        if counts.get("door", 0):
            opening_parts.append(f"{counts['door']}处门")
        if counts.get("window", 0):
            opening_parts.append(f"{counts['window']}处窗")
        if opening_parts:
            parts.append("含" + "、".join(opening_parts))
        if not parts:
            return ""
        return "空间信息：" + "，".join(parts) + "。"

    def _footprint(self, polygon: list[Point2D]) -> tuple[float, float] | None:
        if not polygon:
            return None
        width = max(point.x for point in polygon) - min(point.x for point in polygon)
        depth = max(point.y for point in polygon) - min(point.y for point in polygon)
        if width <= 0 or depth <= 0:
            return None
        return width / 1000, depth / 1000

    def _str_list(self, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [item for item in value if isinstance(item, str) and item]
