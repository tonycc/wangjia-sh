from collections import Counter
from dataclasses import dataclass
from typing import Any

from app.domains.rendering.control_maps import Point2D, SpatialModel, select_target_room
from app.domains.rendering.perspective import FurnitureSpot, VisibleOpening
from app.domains.rendering.room_openings import openings_for_room
from app.domains.rendering.semantic_map import SEMANTIC_PALETTE_LEGEND

# 屏幕方位(相机 forward 相对,visible_openings.orientation)→ 中文方位词
_ORIENTATION_CN = {"left": "左侧", "front": "中部", "right": "右侧"}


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
    return (
        "各家具占位框的对应位置：" + "、".join(parts)
        + "。请严格按此对应关系生成家具，不得调换彼此的位置。"
    )


# 摆位关系语义(与布局求解器 RULESET 2 一致,文本与几何天然不矛盾):
# 家具身份锚定后再钉相对关系,防止实体化时组关系被"常见客厅模板"重排
_FURNITURE_RELATIONS: list[tuple[frozenset[str], str]] = [
    (frozenset({"沙发", "电视柜"}), "电视柜与沙发面对面摆放"),
    (frozenset({"沙发", "茶几"}), "茶几位于沙发正前方"),
    (frozenset({"餐桌", "餐椅"}), "餐椅紧贴餐桌摆放"),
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
    """家具清单(去重保序,重复计数):['餐椅','餐椅'] → '餐椅×2'。"""
    counts: Counter[str] = Counter()
    ordered: list[str] = []
    for name in furniture_names:
        if name not in counts:
            ordered.append(name)
        counts[name] += 1
    return "、".join(
        f"{name}×{counts[name]}" if counts[name] > 1 else name for name in ordered
    )


@dataclass(frozen=True)
class RenderPrompt:
    prompt: str
    negative_prompt: str


_BASE_NEGATIVES = ["文字", "水印", "人物", "变形", "低质量", "畸变透视"]
# 精修跳(OPT4-5 双模型 B 臂)负面词:不动门窗结构 + 强力压制线框泄漏
# (主卧真机:床/衣柜/衣架经 A 后常成黑线空框,B 若把框当「结构」会原样保留)
_REFINE_NEGATIVE = (
    "改变门窗位置、增减门窗、结构错乱、变形、低质量、文字、水印、人物、"
    "线框、黑色线框、灰色线框、浅色线框、细线立方体、金属框架、空心盒子、空心家具、"
    "线条轮廓家具、半透明家具、家具变成框架、铁丝家具、CAD线稿、草图描边、"
    "未上色线框、衣架线框、床架空框、衣柜空框"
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
        furniture_spots: list[FurnitureSpot] | None = None,
        furniture_names: list[str] | None = None,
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

        geometry = self._geometry_sentence(model, room_type, room_id, visible_opening_ids)
        if geometry:
            sentences.append(geometry)

        if has_control_image:
            # semantic 控制图:先告知色板语义,否则彩色分区图无从解读(OPT1-10 收尾)。
            # lineart 是自解释线框,不需图例。
            if control_map_style == "semantic":
                sentences.append(SEMANTIC_PALETTE_LEGEND)
            # edit:指令式重绘口吻(编辑模型);reference:参考图口吻(默认)。措辞随
            # 模型能力配置切换,参考图模式为配置回退(OPT1-11)。
            # 图文一致(蓝图 §5-⑥)+ 防增减:控制图已定门窗位置,prompt 再钳一道
            # "不得增减"——spike ②″ 实测对门形式与防幻觉有效
            if render_mode == "edit":
                lead = (
                    "这张图是房间的结构参考图。请将其重绘为写实的室内设计效果图，"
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
                if visible_openings is not None:
                    anchor = _door_anchor_sentence(visible_openings)
                    if anchor:
                        sentences.append(anchor)
                else:
                    sentences.append(
                        "参考图中的黑色实心矩形是门洞（不是窗户、画框或黑色家具），"
                        "请在对应位置绘制门，不得画成窗。"
                    )
            no_window = _no_window_sentence(visible_openings)
            if no_window:
                sentences.append(no_window)
            # LI-4 家具体块:线框语义必须在第一跳声明——只靠 controlnet 线吸附时,
            # 框会被画成金属架/货架且家具自行摆位(2026-07-13 真机失真案例),
            # 第二跳只能清理框残影、救不回位置
            if furniture_wireframe:
                sentences.append(
                    "参考图中的细线立方体框是家具摆放占位标记：请在每个框的位置生成"
                    "一件与其体量相符的实体家具（如沙发、茶几、餐桌、柜体、床、衣柜），"
                    "必须有实体材质与体积，不要把线框画成金属架、货架、衣架空框或线描轮廓，"
                    "成图中不得残留任何线框。"
                )
                anchor_furniture = _furniture_anchor_sentence(furniture_spots)
                if anchor_furniture:
                    sentences.append(anchor_furniture)
                relations = _furniture_relation_sentence(furniture_names)
                if relations:
                    sentences.append(relations)

        sentences.append(
            "要求：保留合理的房间比例与门窗位置，自然采光，材质统一，"
            "居住感真实，构图整洁，eye-level 透视视角。"
        )

        negatives = list(_BASE_NEGATIVES)
        if furniture_wireframe:
            negatives.extend(["金属框架", "空心盒子", "货架", "线框家具"])
        style_negative = config.get("negative_prompt")
        if isinstance(style_negative, str) and style_negative:
            negatives.append(style_negative)

        return RenderPrompt(prompt="".join(sentences), negative_prompt="、".join(negatives))

    def build_refine(
        self, style_name: str, style_prompt_config: dict[str, Any] | None,
        furniture_names: list[str] | None = None,
        visible_openings: list[VisibleOpening] | None = None,
        furniture_spots: list[FurnitureSpot] | None = None,
    ) -> RenderPrompt:
        """精修跳 prompt(OPT4-5 双模型 B 臂):把 A 的结构准底图润色成成品。

        wan2.7 edit 对*照片底图*做 img2img,不是从线稿脑补——保持墙体门窗位置即可钉住结构
        (OPT4-4 三场景实测零挪动),重心放在补家具/材质/光影。
        LI-4 的 wireframe 家具体块经 A(controlnet)后常残留成黑色空框,必须显式引导 B 把它渲成
        实体家具并去掉框架——否则笼统的"保持结构不变"会让 B 把黑框当结构保留(黑框泄漏伪影)。
        furniture_names(2026-07-13 真机:餐桌框被当残留线框擦掉):B 只知泛称家具时,
        矮小框走"删除"比"实体化"更省事——带上清单并要求逐框成家具。
        门方位/无窗声明与 A 跳同源:B 是终图,A 保住的门不能被 B 抹掉、A 没造的窗不能被 B 补上。
        """
        config = style_prompt_config or {}
        # 去线框必须放在最前:wan2.7 对「保持结构」极敏感,若先强调保结构再提去框,
        # 容易把黑线家具框当成墙体结构原样保留(主卧床/衣柜/衣架泄漏)。
        parts = [
            "这是一张室内效果图底稿。画面里的黑色/灰色/浅色细线立方体、金属空框、"
            "线描轮廓全部是家具摆放占位标记，不是墙、不是门窗、不属于必须保留的建筑结构——"
            "请把每一个线框/空框彻底替换成有体积、有材质的不透明实体家具，"
            "成图中不得残留任何黑线、灰线、描边或空心框架。",
            "在严格保持墙体、门、窗位置与形状不变的前提下，"
            f"将空间完善为符合{style_name}风格",
        ]
        style_keywords = "、".join(self._str_list(config.get("style_keywords")))
        if style_keywords:
            parts.append(f"（{style_keywords}）")
        parts.append("的真实居住空间，补充家具与软装（沙发、桌椅、灯具、地毯、绿植等），")
        materials = "、".join(self._str_list(config.get("material_keywords")))
        if materials:
            parts.append(f"材质以{materials}为主，")
        parts.append("丰富材质质感与光影层次，使画面更真实、精致、有居住感。")
        if furniture_names:
            parts.append(
                f"这个空间应包含以下家具：{_furniture_checklist(furniture_names)}。"
                "每个占位线框都必须变成清单中对应的实体件"
                "（床要有床垫与床品，衣柜要有柜门与材质，衣架要有实心立杆与横杆，"
                "沙发/桌椅要有软包或木材质感）——"
                "不得留空、不得当作杂物删除、不得只画轮廓。"
            )
        else:
            parts.append(
                "请将占位线框渲染成对应的实体家具（床、衣柜、沙发、茶几等），"
                "填充真实材质与软装，不要只保留轮廓。"
            )
        anchor_furniture = _furniture_anchor_sentence(furniture_spots)
        if anchor_furniture:
            parts.append(anchor_furniture)
        relations = _furniture_relation_sentence(furniture_names)
        if relations:
            parts.append(relations)
        if visible_openings is not None:
            doors = [vo for vo in visible_openings if vo.kind == "door"]
            if doors:
                spots = "、".join(
                    f"画面{_ORIENTATION_CN.get(vo.orientation, '中部')}" for vo in doors
                )
                parts.append(f"{spots}有门，请保留为门，不要移除或改画成窗。")
        no_window = _no_window_sentence(visible_openings)
        if no_window:
            parts.append(no_window)
        parts.append(
            "不要移动、增加或删减任何门窗。"
            "再次确认：删掉家具线框并换成实体家具，不等于改变建筑结构。"
        )
        return RenderPrompt(prompt="".join(parts), negative_prompt=_REFINE_NEGATIVE)

    def build_refine_wireframe_cleanup(
        self,
        style_name: str,
        furniture_names: list[str] | None = None,
    ) -> RenderPrompt:
        """线框泄漏二次精修:专清黑框/空心家具,结构只保墙门窗。

        在 B 出图仍检出线框残留时调用一次,输入仍是 A 底图(比喂带框的 B 更干净)。
        """
        checklist = (
            f"目标家具：{_furniture_checklist(furniture_names)}。"
            if furniture_names
            else ""
        )
        prompt = (
            "这张图里的家具还是黑色/灰色线框或空心金属框，必须全部改成真实实体家具。"
            f"{checklist}"
            "床要有床垫被褥，衣柜要有柜板柜门，衣架要有实心立杆，沙发桌椅要有材质体积。"
            f"保持{style_name}风格与墙体门窗位置不变，但线框不是建筑结构，"
            "请彻底去掉所有黑线、灰线、描边、空心盒子，输出可交付的室内效果图。"
        )
        return RenderPrompt(prompt=prompt, negative_prompt=_REFINE_NEGATIVE)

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
