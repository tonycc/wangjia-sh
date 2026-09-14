import hashlib
import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.domains.rendering.control_bundle import uses_geometry_control_maps
from app.domains.rendering.control_maps import Point2D, SpatialModel, select_target_room
from app.domains.rendering.furniture_layout import FurnitureItem
from app.domains.rendering.materialized_input import source_from_parameters
from app.domains.rendering.perspective import FurnitureSpot, VisibleOpening
from app.domains.rendering.room_openings import openings_for_room
from app.domains.rendering.semantic_map import (
    SEMANTIC_PALETTE_LEGEND,
    SEMANTIC_PALETTE_VERSION,
    semantic_palette_legend,
)
from app.domains.styles.style_kit import StyleKitConfigV1, parse_style_kit_config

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


def _no_window_sentence(
    openings: list[VisibleOpening] | None,
    *,
    room_has_window: bool | None = None,
) -> str | None:
    """当前机位可见范围内无窗时显式声明——"室内必有窗采光"先验会让模型凭空造窗
    (真机失真案例:南墙真窗在身后,远墙被编造出百叶窗)。有窗机位不注入,不误伤。"""
    if openings is None:
        return None
    if any(vo.kind == "window" for vo in openings):
        return None
    if room_has_window:
        return (
            "当前视角范围内没有可见窗户，但目标房间存在位于画外的真实窗户："
            "可以表现来自画外窗的间接自然采光，不得在画面内补画窗、窗框或百叶窗。"
        )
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
        "天蓝色只表示窗的位置，不是玻璃或窗外应保留的颜色；最终图不得保留"
        "青蓝色语义占位块。玻璃后方应使用与本场景灯光意图一致、曝光自然、"
        "低细节的环境，并表现适量透射和反射层次；没有真实外景资料时使用中性"
        "低细节背景，不编造可识别地标。允许按场景表现天然蓝天、夜景或磨砂玻璃，"
        "不得为了替换标注色改变窗的结构、分格或开合形式。"
    )


_MATERIAL_SURFACE_LABELS = {
    "floor": "地面",
    "wall": "墙面",
    "ceiling": "天花",
}
_LIGHTING_TYPE_LABELS = {
    "ambient": "环境光",
    "directional": "方向光",
    "point": "点光",
    "spot": "聚光",
}
_LIGHTING_PLACEMENT_LABELS = {
    "ceiling_center": "顶面中心",
    "wall_wash": "洗墙",
    "corner_fill": "角部补光",
}
STYLE_KIT_PROMPT_COMPILER_VERSION = "style-kit-prompt-v1"


def _compile_surface_material_sentence(style_kit: StyleKitConfigV1) -> str:
    clauses: list[str] = []
    for field_name, label in _MATERIAL_SURFACE_LABELS.items():
        selector = getattr(style_kit.material_slots, field_name)
        tags = "、".join(selector.tags)
        if tags:
            clauses.append(f"{label}偏好为{tags}")
    if not clauses:
        return ""
    return (
        "分表面材质意图（这是风格偏好，不表示已绑定具体商品或贴图）："
        + "；".join(clauses)
        + "。每组材质只应用于对应表面，不得把地面纹理扩散到墙面或天花；"
        "本分表面意图优先于未指定表面的全局材质关键词。"
    )


def _lighting_level(intensity: float) -> str:
    if intensity < 0.75:
        return "偏柔和"
    if intensity > 1.25:
        return "偏明亮"
    return "适中"


def _compile_lighting_sentence(
    style_kit: StyleKitConfigV1,
    *,
    room_has_window: bool | None,
    visible_openings: list[VisibleOpening] | None,
) -> str:
    rig = style_kit.lighting_rig
    primary = _LIGHTING_TYPE_LABELS[rig.primary_type]
    placement = _LIGHTING_PLACEMENT_LABELS[rig.placement]
    has_visible_window = bool(
        visible_openings
        and any(opening.kind == "window" for opening in visible_openings)
    )
    if has_visible_window:
        daylight = "画面内真实窗可提供自然采光"
    elif room_has_window:
        daylight = "仅允许目标房间画外真实窗提供间接自然采光"
    else:
        daylight = "没有真实窗证据时不新增窗或虚构窗光"
    return (
        f"结构化光照意图：以{primary}为主，色温约{rig.color_temperature_k:.0f}K，"
        f"整体明暗{_lighting_level(rig.intensity)}，{placement}布光；{daylight}。"
        "光源方向、窗区亮度和室内阴影应一致，家具与地面保留柔和接触阴影，"
        "深色材质保留细节、亮部保留层次；这些数值只表达视觉意图，不新增可见灯具。"
        "如与未结构化的灯光文字冲突，以本结构化意图为准。"
    )


def _parse_optional_style_kit(raw: dict[str, Any] | None) -> StyleKitConfigV1 | None:
    if raw is None:
        return None
    return parse_style_kit_config(raw)


def _room_has_window(
    model: SpatialModel | None,
    room_type: str,
    room_id: str | None,
) -> bool | None:
    if model is None:
        return None
    room = select_target_room(model.rooms, room_id, room_type)
    if room is None:
        return None
    return any(
        opening.kind == "window"
        for opening in openings_for_room(room, model.openings)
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


_CONTROL_INVENTORY_TEMPLATE = (
    "输入按顺序共{n}张图：{parts}。"
    "图1和图2表达同一房间、同一机位，必须同时遵守。"
)
_APPEARANCE_REF_LOCK = (
    "对应家具的颜色、材质和造型以其外观参考图为准，优先于风格文字和风格参考图；"
    "全局风格仅用于未被外观参考锁定的表面与环境光照。"
    "外观参考不得改变控制图中的家具位置、数量、朝向、体量及裁切关系。"
)


@dataclass(frozen=True)
class ControlFigure:
    """Prompt 图序清单中的一张 model_input 图。"""

    index: int
    role: str
    caption: str


_GEOMETRY_CONTROL_FIGURES = (
    ("depth", "深度控制图"),
    ("normal", "法线控制图"),
    ("silhouette", "轮廓控制图"),
)
_GEOMETRY_CONTROL_FIGURE_SIGNATURE = tuple(
    caption for _role, caption in _GEOMETRY_CONTROL_FIGURES
)


def planned_control_figures(
    *,
    has_style_reference: bool,
    appearance_primary_names: list[str] | None = None,
    appearance_sheet_count: int = 0,
    include_geometry_maps: bool = False,
) -> list[ControlFigure]:
    """按冻结计划生成与实发 model_input 一致的图序（不含 quality_only）。"""
    figures = [
        ControlFigure(1, "whitebox", "白模结构控制图"),
        ControlFigure(2, "semantic", "同机位语义分区图"),
    ]
    next_index = 3
    if has_style_reference:
        figures.append(ControlFigure(next_index, "style_ref", "风格参考图"))
        next_index += 1
    if include_geometry_maps:
        for offset, (role, caption) in enumerate(_GEOMETRY_CONTROL_FIGURES):
            figures.append(ControlFigure(next_index + offset, role, caption))
        next_index += len(_GEOMETRY_CONTROL_FIGURES)
    for name in appearance_primary_names or []:
        if not name:
            continue
        figures.append(
            ControlFigure(next_index, "appearance_ref", f"{name}的外观参考图")
        )
        next_index += 1
    if appearance_sheet_count > 0:
        figures.append(
            ControlFigure(
                next_index,
                "appearance_ref",
                f"其余{appearance_sheet_count}件家具的外观拼图",
            )
        )
    return figures


def planned_control_figures_from_spec(spec) -> list[ControlFigure]:
    """从冻结 SceneSpec 的 style_ref / appearance_delivery_plan 重建图序。"""
    design = getattr(spec, "design", spec)
    plan = list(getattr(design, "appearance_delivery_plan", None) or [])
    primary = [
        name
        for item in plan
        if getattr(item, "delivery_kind", None) == "primary"
        for name in (getattr(item, "furniture_names", None) or [])
        if name
    ]
    sheet_count = sum(
        len(getattr(item, "slot_ids", None) or [])
        for item in plan
        if getattr(item, "delivery_kind", None) == "contact_sheet"
    )
    return planned_control_figures(
        has_style_reference=getattr(design, "style_reference", None) is not None,
        appearance_primary_names=primary,
        appearance_sheet_count=sheet_count,
        include_geometry_maps=_spec_uses_geometry_control_maps(spec),
    )


def planned_model_input_map_ids_from_spec(spec) -> list[str]:
    """冻结 Prompt 对应的 model_input map_id 有序列表（含同 role 的 appearance_ref）。"""
    design = getattr(spec, "design", spec)
    map_ids = ["whitebox", "semantic"]
    if getattr(design, "style_reference", None) is not None:
        map_ids.append("style_ref")
    if _spec_uses_geometry_control_maps(spec):
        map_ids.extend(["depth", "normal", "silhouette"])
    for item in getattr(design, "appearance_delivery_plan", None) or []:
        map_id = getattr(item, "map_id", None)
        if isinstance(map_id, str) and map_id:
            map_ids.append(map_id)
    return map_ids


def control_figures_from_maps(maps: Sequence) -> list[ControlFigure]:
    """从实发 MaterializedControlMap 生成图序（只含 model_input）。"""
    figures: list[ControlFigure] = []
    index = 0
    for item in maps:
        delivery = getattr(item, "delivery", "model_input")
        if delivery != "model_input":
            continue
        index += 1
        figures.append(
            ControlFigure(index, item.role, _caption_for_sent_map(item, index))
        )
    return figures


def _caption_for_sent_map(item, index: int) -> str:
    role = item.role
    source = getattr(item, "source", None) or {}
    if role == "whitebox":
        return "白模结构控制图"
    if role == "semantic":
        return "同机位语义分区图"
    if role == "style_ref":
        return "风格参考图"
    if role == "depth":
        return "深度控制图"
    if role == "normal":
        return "法线控制图"
    if role == "silhouette":
        return "轮廓控制图"
    if role == "appearance_ref":
        kind = source.get("delivery_kind")
        name = source.get("furniture_name")
        if kind == "contact_sheet":
            slot_ids = source.get("slot_ids") or []
            count = len(slot_ids) if isinstance(slot_ids, list) else 0
            return f"其余{count}件家具的外观拼图"
        caption = f"{name}的外观参考图" if name else "家具外观参考图"
        region = _appearance_region_caption(source)
        if region:
            caption += region
        return caption
    return f"第{index}张控制图"


def _appearance_region_caption(source: dict) -> str:
    """主推 appearance_ref 的屏幕区域句；缺键或无法解析为整数则不加。"""
    raw = [
        source.get("bbox_x1"),
        source.get("bbox_y1"),
        source.get("bbox_x2"),
        source.get("bbox_y2"),
    ]
    if any(value is None or value == "" for value in raw):
        return ""
    try:
        x1, y1, x2, y2 = (int(value) for value in raw)
    except (TypeError, ValueError):
        return ""
    return f"，该家具约在画面区域 ({x1},{y1})-({x2},{y2})"


_REGION_SENTENCE_MARKER = "，该家具约在画面区域"


def _source_from_sent_map(item) -> dict[str, Any]:
    source = getattr(item, "source", None)
    if isinstance(source, dict) and source:
        return source
    parameters = getattr(item, "parameters", None)
    if parameters:
        return source_from_parameters(parameters)
    return {}


def apply_appearance_region_sentences(prompt: str, maps: Sequence) -> str:
    """按实发 model_input 图号，把主推 appearance 的区域句叠到冻结 prompt。

    只替换 ``图N是{name}的外观参考图``（inventory 与外观说明各一处可一起命中）。
    跳过 quality_only；缺 bbox / 缺家具名 / contact_sheet 不加句。
    已含区域句则不再追加。
    """
    updated = prompt
    figure_index = 0
    for item in maps:
        delivery = getattr(item, "delivery", "model_input") or "model_input"
        if delivery != "model_input":
            continue
        figure_index += 1
        role = getattr(item, "role", "") or ""
        if role != "appearance_ref":
            continue
        source = _source_from_sent_map(item)
        if source.get("delivery_kind") == "contact_sheet":
            continue
        name = source.get("furniture_name")
        if not isinstance(name, str) or not name:
            continue
        region = _appearance_region_caption(source)
        if not region:
            continue
        needle = f"图{figure_index}是{name}的外观参考图"
        replacement = needle + region
        pieces: list[str] = []
        cursor = 0
        while True:
            index = updated.find(needle, cursor)
            if index < 0:
                pieces.append(updated[cursor:])
                break
            pieces.append(updated[cursor:index])
            after = index + len(needle)
            if updated.startswith(_REGION_SENTENCE_MARKER, after):
                pieces.append(needle)
                cursor = after
            else:
                pieces.append(replacement)
                cursor = after
        updated = "".join(pieces)
    return updated


def sent_prompt_with_appearance_regions(
    frozen_prompt: str,
    maps: Sequence,
    control_renderer_version: str,
) -> str:
    """v7 才叠加区域句；v5/v6 原样返回冻结 prompt。"""
    if not uses_geometry_control_maps(control_renderer_version):
        return frozen_prompt
    return apply_appearance_region_sentences(frozen_prompt, maps)


def _inventory_sentence(figures: list[ControlFigure]) -> str:
    parts = "；".join(f"图{item.index}是{item.caption}" for item in figures)
    return _CONTROL_INVENTORY_TEMPLATE.format(n=len(figures), parts=parts)


def _spec_uses_geometry_control_maps(spec) -> bool:
    """冻结 SceneSpec 是否按 v7 插入 depth/normal/silhouette。"""
    version = getattr(
        getattr(getattr(spec, "metadata", None), "input_contract", None),
        "control_renderer_version",
        "",
    )
    return uses_geometry_control_maps(str(version or ""))


def _appearance_ref_sentence(
    has_style_reference: bool,
    primary_names: list[str] | None,
    sheet_count: int,
    include_geometry_maps: bool = False,
) -> str | None:
    """appearance_ref 图序显式点名（M4-4/D3 A1）：声明图序与家具对应。

    图序固定：whitebox=1、semantic=2、style_ref(若有)、几何三图(v7)、主推、contact sheet。
    """
    primary = [n for n in (primary_names or []) if n]
    if not primary and sheet_count <= 0:
        return None
    base = 3 if has_style_reference else 2  # 已占用图数
    if include_geometry_maps:
        base += 3
    clauses: list[str] = []
    for index, name in enumerate(primary):
        clauses.append(f"图{base + 1 + index}是{name}的外观参考图")
    if sheet_count > 0:
        sheet_no = base + 1 + len(primary)
        clauses.append(f"图{sheet_no}是其余{sheet_count}件家具的外观拼图")
    refs = "；".join(clauses)
    return f"本场景附带家具外观参考：{refs}。" + _APPEARANCE_REF_LOCK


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


def _grouped_dining_sentence(furniture_items: list[FurnitureItem] | None) -> str:
    """仅描述调用方提供的实际展示成员；完整模型不推断内部椅数。"""
    counts = Counter(
        item.required_category for item in furniture_items or [] if item.group_id
    )
    labels = (("dining_table", "张独立餐桌"), ("dining_chair", "把独立餐椅"),
              ("dining_set", "套完整桌椅模型"))
    members = [f"{counts[code]}{label}" for code, label in labels if counts[code]]
    if not members:
        return ""
    return (
        "新餐区组的实际展示成员：" + "、".join(members) + "。"
        "严格保持这些成员的数量、位置与朝向，不得额外补画餐桌或餐椅；"
        "完整桌椅模型保持其已有内部几何，不拆分、不推断内部椅数，"
        "也不在模型周围另加独立餐椅。"
    )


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
]

_INPUT_PRIORITY = (
    "约束优先级：控制图中的房间结构、门窗、家具数量与布局、机位及裁切关系"
    "优先级最高，风格文字、风格图和家具外观图均不得改变这些内容。"
    "只渲染当前布局已有的家具及软装，不得为营造风格额外添加、删除或替换物件。"
)

_RENDER_QUALITY_REQUIREMENTS = (
    "渲染质量：保持所选风格与已有家具的材质特征，准确表现材质纹理、光照、阴影"
    "和物体接触关系，形成写实、清晰的室内效果图。"
)

_CAMERA_LOCK = (
    "机位与构图硬约束：图1和图2使用同一最终出图机位，其像素坐标就是最终画面的"
    "取景基准；必须保持相机位置、朝向、水平线、透视消失点、可见墙面及画面裁切关系"
    "与控制图一致。不得旋转、镜像、反向取景、切换到房间另一侧或重新选择主墙；"
    "门、窗、墙角和家具占位必须留在控制图对应的画面位置与相对大小。"
    "控制图中已有的近景、俯仰角、遮挡与边缘裁切关系必须保留，不得拉远镜头、"
    "扩展取景范围、缩小家具或补全画外部分。"
)

_STYLE_REFERENCE_LOCK = (
    "图3仅用于未被家具外观参考锁定的表面材质、颜色及环境光照，不承载结构或布局事实；"
    "不得照搬图3中的家具、软装、摆位或机位。"
)

_FURNITURE_FOOTPRINT_CONSTRAINT = (
    "图2中的彩色粗线矩形仅是家具平面落位标记，不是家具外观、材质或"
    "实体几何：颜色按图例标识家具类别，轮廓表示占地位置、尺寸和旋转"
    "方向。请在每个轮廓位置生成对应类别的真实家具，保留其占地与画面可见范围；"
    "最终效果图中不得保留彩色线、纯色方块、占位盒"
    "或其他代理几何。图1只约束墙地顶和门窗结构。"
)
_FURNITURE_SOLID_CONSTRAINT = (
    "图2中的彩色实体色块是家具真几何投影：屏幕位置、朝向和体量就是对应"
    "家具的硬约束，不是占位盒或线框。请按每个色块的轮廓与体量生成对应"
    "类别的真实家具，保留其画面可见范围；最终效果图中不得保留彩色色块、占位盒或其他代理"
    "几何。图1只约束墙地顶和门窗结构。"
)
_FURNITURE_MIXED_CONSTRAINT = (
    "图2同时包含两类家具标记：彩色实体色块是已接入真几何的家具投影"
    "（体量与轮廓是硬约束）；彩色粗线矩形是尚未接入真几何的平面落位标记"
    "（位置、尺寸和旋转方向是硬约束，不是外观）。请在每类标记位置生成"
    "对应类别的真实家具，保留其画面可见范围；最终效果图中不得保留彩色线、纯色方块、占位盒"
    "或其他代理几何。图1只约束墙地顶和门窗结构。"
)

RENDER_PROMPT_TEMPLATE_VERSION = "render-prompt-v14"
RENDER_PROMPT_TEMPLATE_HASH = hashlib.sha256(
    json.dumps(
        {
            "version": RENDER_PROMPT_TEMPLATE_VERSION,
            "base_negatives": _BASE_NEGATIVES,
            "input_priority": _INPUT_PRIORITY,
            "render_quality_requirements": _RENDER_QUALITY_REQUIREMENTS,
            "camera_lock": _CAMERA_LOCK,
            "style_reference_lock": _STYLE_REFERENCE_LOCK,
            "control_inventory_template": _CONTROL_INVENTORY_TEMPLATE,
            "appearance_ref_lock": _APPEARANCE_REF_LOCK,
            "furniture_footprint_constraint": _FURNITURE_FOOTPRINT_CONSTRAINT,
            "furniture_solid_constraint": _FURNITURE_SOLID_CONSTRAINT,
            "furniture_mixed_constraint": _FURNITURE_MIXED_CONSTRAINT,
            "geometry_control_figures": list(_GEOMETRY_CONTROL_FIGURE_SIGNATURE),
            "semantic_palette_version": SEMANTIC_PALETTE_VERSION,
            "semantic_palette_legend": SEMANTIC_PALETTE_LEGEND,
            "style_kit_prompt_compiler_version": STYLE_KIT_PROMPT_COMPILER_VERSION,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
).hexdigest()


def _furniture_constraint_sentence(
    *,
    real_geometry_names: list[str] | None,
    footprint_names: list[str] | None,
) -> str:
    """按真几何/footprint 集合选择图2家具标记约束句。未传入集合时默认全 footprint。"""
    if real_geometry_names is None and footprint_names is None:
        return _FURNITURE_FOOTPRINT_CONSTRAINT
    real = list(dict.fromkeys(real_geometry_names or []))
    footprint = list(dict.fromkeys(footprint_names or []))
    if real and footprint:
        return _FURNITURE_MIXED_CONSTRAINT
    if real:
        return _FURNITURE_SOLID_CONSTRAINT
    return _FURNITURE_FOOTPRINT_CONSTRAINT


class RenderPromptBuilder:
    def build(
        self,
        model: SpatialModel | None,
        room_type: str,
        style_name: str,
        style_prompt_config: dict[str, Any] | None,
        style_kit_config: dict[str, Any] | None = None,
        has_control_image: bool = False,
        room_id: str | None = None,
        furniture_plan_text: str = "",
        visible_openings: list[VisibleOpening] | None = None,
        control_map_style: str = "solid",
        furniture_spots: list[FurnitureSpot] | None = None,
        furniture_names: list[str] | None = None,
        has_style_reference: bool = False,
        semantic_palette_version: str = SEMANTIC_PALETTE_VERSION,
        appearance_primary_names: list[str] | None = None,
        appearance_sheet_count: int = 0,
        include_geometry_maps: bool = False,
        real_geometry_names: list[str] | None = None,
        footprint_names: list[str] | None = None,
        furniture_items: list[FurnitureItem] | None = None,
    ) -> RenderPrompt:
        # None 是旧名称输入；显式列表为实际展示成员，不能从名称反推组合。
        legacy_furniture_names = (
            furniture_names if furniture_items is None
            else [item.name for item in furniture_items if not item.group_id]
        )
        if control_map_style != "solid":
            raise ValueError("当前渲染链仅支持 control_map_style=solid")
        config = style_prompt_config or {}
        style_kit = _parse_optional_style_kit(style_kit_config)
        room_has_window = _room_has_window(model, room_type, room_id)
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
        if style_kit is not None:
            material_sentence = _compile_surface_material_sentence(style_kit)
            if material_sentence:
                sentences.append(material_sentence)
            sentences.append(
                _compile_lighting_sentence(
                    style_kit,
                    room_has_window=room_has_window,
                    visible_openings=visible_openings,
                )
            )
        geometry = self._geometry_sentence(model, room_type, room_id, visible_opening_ids)
        if geometry:
            sentences.append(geometry)

        grouped_dining = _grouped_dining_sentence(furniture_items)
        if grouped_dining:
            sentences.append(grouped_dining)

        if has_control_image:
            figures = planned_control_figures(
                has_style_reference=has_style_reference,
                appearance_primary_names=appearance_primary_names,
                appearance_sheet_count=appearance_sheet_count,
                include_geometry_maps=include_geometry_maps,
            )
            sentences.append(_inventory_sentence(figures))
            sentences.append(_INPUT_PRIORITY)
            if has_style_reference:
                sentences.append(_STYLE_REFERENCE_LOCK)
            appearance_sentence = _appearance_ref_sentence(
                has_style_reference,
                appearance_primary_names,
                appearance_sheet_count,
                include_geometry_maps=include_geometry_maps,
            )
            if appearance_sentence:
                sentences.append(appearance_sentence)
            if real_geometry_names is not None or footprint_names is not None:
                sentences.append(
                    semantic_palette_legend(
                        furniture_names,
                        version=semantic_palette_version,
                        real_geometry_names=list(real_geometry_names or []),
                        footprint_names=list(footprint_names or []),
                        furniture_items=furniture_items,
                    )
                )
            else:
                sentences.append(
                    semantic_palette_legend(
                        furniture_names,
                        version=semantic_palette_version,
                        furniture_marker_style="footprint",
                        furniture_items=furniture_items,
                    )
                )
            sentences.append(_CAMERA_LOCK)
            # 当前渲染链只支持 edit 协议，提示词固定使用指令式重绘口吻。
            # 图文一致(蓝图 §5-⑥)+ 防增减:控制图已定门窗位置,prompt 再钳一道
            # "不得增减"——spike ②″ 实测对门形式与防幻觉有效
            lead = (
                "图1白模和图2语义图是房间的结构参考图。请将其重绘为写实的室内设计效果图，"
                "严格保持墙体、门、窗的位置与房间结构不变，不要增加或删减任何门窗；"
            )
            tail = furniture_plan_text or "按控制图中的已有家具与软装生成效果，不额外补画物件。"
            sentences.append(lead + tail)
            # solid 配方:门=实心黑矩形。窗光先验强,机位正对门时门常被画成大窗
            # (2026-07-13 真机失真案例)——有可见开口信息时按方位锚定(视角内无门则
            # 不提门,避免诱导);无开口信息时保底通用句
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
            no_window = _no_window_sentence(
                visible_openings,
                room_has_window=room_has_window,
            )
            if no_window:
                sentences.append(no_window)
            elif visible_openings is not None:
                window_anchor = _window_anchor_sentence(visible_openings)
                if window_anchor:
                    sentences.append(window_anchor)
            sentences.append(
                _furniture_constraint_sentence(
                    real_geometry_names=real_geometry_names,
                    footprint_names=footprint_names,
                )
            )
            bathroom_fixtures = _bathroom_fixture_sentence(furniture_names)
            if bathroom_fixtures:
                sentences.append(bathroom_fixtures)
            shower_installation = _shower_installation_sentence(furniture_names)
            if shower_installation:
                sentences.append(shower_installation)
            living_dining_furniture = _living_dining_furniture_sentence(
                room_type,
                legacy_furniture_names,
            )
            if living_dining_furniture:
                sentences.append(
                    ("以下仅适用于无组合信息的历史餐桌：" if grouped_dining else "")
                    + living_dining_furniture
                )
            anchor_furniture = _furniture_anchor_sentence(furniture_spots)
            if anchor_furniture:
                sentences.append(anchor_furniture)
            relations = _furniture_relation_sentence(furniture_names)
            if relations:
                sentences.append(relations)

        sentences.append(_RENDER_QUALITY_REQUIREMENTS)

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
        if has_control_image:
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
        if _living_dining_furniture_sentence(room_type, legacy_furniture_names):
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
