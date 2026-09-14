import pytest

from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RoomGeometry,
    SpatialModel,
)
from app.domains.rendering.furniture_layout import FurnitureItem
from app.domains.rendering.perspective import FurnitureSpot, VisibleOpening
from app.domains.rendering.prompt import (
    _GEOMETRY_CONTROL_FIGURE_SIGNATURE,
    RENDER_PROMPT_TEMPLATE_HASH,
    RENDER_PROMPT_TEMPLATE_VERSION,
    RenderPromptBuilder,
    _caption_for_sent_map,
    apply_appearance_region_sentences,
    planned_control_figures,
    planned_control_figures_from_spec,
    planned_model_input_map_ids_from_spec,
    sent_prompt_with_appearance_regions,
)
from app.domains.styles.style_kit import default_style_kit_for_code


def _vo(
    opening_id: str,
    kind: str,
    orientation: str = "front",
    wall_plane: str | None = None,
) -> VisibleOpening:
    return VisibleOpening(
        id=opening_id,
        kind=kind,
        norm_x=0.5,
        norm_y=0.5,
        orientation=orientation,
        wall_plane=wall_plane,
    )


def _spot(
    name: str,
    norm_x: float,
    depth_m: float,
    norm_y: float = 0.5,
) -> FurnitureSpot:
    return FurnitureSpot(
        name=name,
        norm_x=norm_x,
        norm_y=norm_y,
        depth_m=depth_m,
    )

STYLE_CONFIG = {
    "style_keywords": ["现代", "简约", "通透"],
    "material_keywords": ["微水泥", "浅色木饰面"],
    "lighting": "明亮自然光",
    "negative_prompt": "杂乱陈设",
}


def _model() -> SpatialModel:
    return SpatialModel(
        rooms=[
            RoomGeometry(
                id="r1",
                name="主卧",
                room_type="master_bedroom",
                area=13.0,
                polygon=[
                    Point2D(0, 0),
                    Point2D(4200, 0),
                    Point2D(4200, 3100),
                    Point2D(0, 3100),
                ],
            )
        ],
        walls=[],
        openings=[
            OpeningGeometry(
                id="d1", kind="door", points=[Point2D(0, 0), Point2D(900, 0)], host_ids=[]
            ),
            OpeningGeometry(
                id="w1", kind="window", points=[Point2D(0, 0), Point2D(1500, 0)], host_ids=[]
            ),
        ],
        structural_elements=[],
    )


def test_prompt_includes_geometry_style_and_negative() -> None:
    result = RenderPromptBuilder().build(
        model=_model(),
        room_type="master_bedroom",
        style_name="现代简约",
        style_prompt_config=STYLE_CONFIG,
    )
    assert "效果图" in result.prompt
    assert "现代简约" in result.prompt
    assert "现代" in result.prompt and "简约" in result.prompt
    assert "微水泥" in result.prompt
    assert "明亮自然光" in result.prompt
    assert "4.2" in result.prompt and "3.1" in result.prompt
    assert "13" in result.prompt
    assert "门" in result.prompt and "窗" in result.prompt
    assert "杂乱陈设" in result.negative_prompt
    assert "水印" in result.negative_prompt


def test_prompt_compiles_style_kit_into_surface_specific_materials_and_lighting() -> None:
    style_kit = default_style_kit_for_code("modern_minimal")
    result = RenderPromptBuilder().build(
        model=_model(),
        room_type="master_bedroom",
        style_name="现代简约",
        style_prompt_config=STYLE_CONFIG,
        style_kit_config=style_kit.model_dump(mode="python"),
        has_control_image=True,
        visible_openings=[_vo("w1", "window", "front", "front")],
    )

    assert "分表面材质意图" in result.prompt
    assert "地面偏好为微水泥、浅色" in result.prompt
    assert "墙面偏好为中性色、哑光" in result.prompt
    assert "天花偏好为白色、简洁" in result.prompt
    assert "不得把地面纹理扩散到墙面或天花" in result.prompt
    assert "结构化光照意图" in result.prompt
    assert "色温约5000K" in result.prompt
    assert "画面内真实窗可提供自然采光" in result.prompt
    assert "这些数值只表达视觉意图，不新增可见灯具" in result.prompt
    assert "以本结构化意图为准" in result.prompt


def test_prompt_without_style_kit_keeps_legacy_style_text_only() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="客厅",
        style_name="现代简约",
        style_prompt_config=STYLE_CONFIG,
        style_kit_config=None,
    )

    assert "主要材质：微水泥、浅色木饰面" in result.prompt
    assert "灯光：明亮自然光" in result.prompt
    assert "分表面材质意图" not in result.prompt
    assert "结构化光照意图" not in result.prompt


def test_prompt_degrades_gracefully_without_geometry_or_style() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="空间 1",
        style_name="温暖原木",
        style_prompt_config=None,
    )
    assert "效果图" in result.prompt
    assert "空间 1" in result.prompt
    assert "温暖原木" in result.prompt
    assert result.negative_prompt  # 仍有通用负向词


@pytest.mark.parametrize("room_type", ["客厅", "主卧", "master_bedroom"])
@pytest.mark.parametrize("geometry_names", [([], ["床"]), (["床"], []), (["床"], ["衣柜"])])
def test_control_prompt_preserves_selected_camera_closeups_and_crops(
    room_type: str, geometry_names: tuple[list[str], list[str]],
) -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type=room_type,
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        furniture_names=["床", "衣柜"],
        real_geometry_names=geometry_names[0],
        footprint_names=geometry_names[1],
    )

    assert "保持相机位置、朝向、水平线、透视消失点" in result.prompt
    assert "近景、俯仰角、遮挡与边缘裁切关系必须保留" in result.prompt
    assert "不得拉远镜头、扩展取景范围、缩小家具或补全画外部分" in result.prompt
    assert "真实家具，保留其" in result.prompt
    for conflicting_instruction in (
        "以展示空间整体为主", "全景视角", "eye-level", "完整入镜", "45%至55%",
        "三分之一画面", "家具不得被放大", "不得占据画面主体", "衣柜退居",
    ):
        assert conflicting_instruction not in result.prompt
    for conflicting_negative in (
        "家具比例过大", "家具近景特写", "家具占满画面", "前景家具遮挡空间",
        "主要家具被裁切", "床垫近景", "柜体贴近镜头", "家具封满画面",
    ):
        assert conflicting_negative not in result.negative_prompt


def test_semantic_footprint_prompt_requires_real_furniture_and_rejects_proxy_boxes() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="客餐厅",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        furniture_names=["沙发", "茶几", "餐桌"],
    )

    assert "彩色粗线矩形仅是家具平面落位标记" in result.prompt
    assert "生成对应类别的真实家具，保留其占地与画面可见范围" in result.prompt
    assert "不得保留彩色线、纯色方块、占位盒" in result.prompt
    assert "彩色平面落位轮廓" in result.prompt
    assert "轮廓不是家具外观" in result.prompt
    assert "彩色方块" in result.negative_prompt
    assert "家具占位盒" in result.negative_prompt
    assert "未实体化家具" in result.negative_prompt


def test_semantic_real_geometry_prompt_does_not_call_markers_footprint() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="客餐厅",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        furniture_names=["沙发", "茶几"],
        real_geometry_names=["沙发", "茶几"],
        footprint_names=[],
    )

    assert "真几何实体投影" in result.prompt or "真几何投影" in result.prompt
    assert "彩色粗线矩形仅是家具平面落位标记" not in result.prompt
    assert "彩色实体色块是家具真几何投影" in result.prompt


def test_semantic_mixed_geometry_prompt_describes_both_marker_kinds() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="客餐厅",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        furniture_names=["沙发", "茶几"],
        real_geometry_names=["沙发"],
        footprint_names=["茶几"],
    )

    assert "同时包含两类家具标记" in result.prompt
    assert "真几何实体投影" in result.prompt
    assert "彩色平面落位轮廓" in result.prompt
    assert "彩色粗线矩形仅是家具平面落位标记" not in result.prompt


def test_semantic_footprint_prompt_keeps_complete_living_and_dining_zones() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="客餐厅",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        furniture_names=["沙发", "茶几", "餐桌"],
    )

    assert "完整餐桌椅组合" in result.prompt
    assert "每把餐椅必须拥有独立占地" in result.prompt
    assert "椅座中心位于桌面外缘之外" in result.prompt
    assert "不得遗漏餐桌或餐椅" in result.prompt
    assert "不得把餐桌落位替换成木板、地台" in result.prompt
    assert "两个功能区都必须完整保留" in result.prompt
    assert "餐桌缺失" in result.negative_prompt
    assert "餐椅缺失" in result.negative_prompt
    assert "餐桌变木板" in result.negative_prompt
    assert "桌椅重叠" in result.negative_prompt
    assert "餐椅穿过桌面" in result.negative_prompt
    assert "家具变矮台" in result.negative_prompt


def _dining_member(category: str, index: int = 0) -> FurnitureItem:
    return FurnitureItem(
        slot_id=f"{category}:{index}", name="餐椅" if category == "dining_chair" else "餐桌",
        role="central", x_mm=0, y_mm=0, width_mm=800, depth_mm=600,
        height_mm=750, orientation_deg=0, required_category=category,
        group_id="group-1", parent_slot_id="dining_table:0" if category == "dining_chair" else None,
        seat_index=index if category == "dining_chair" else None,
        dining_rule_version="dining-group-v1",
    )


@pytest.mark.parametrize("chair_count", [0, 2, 4, 6])
@pytest.mark.parametrize("mixed_geometry", [False, True])
def test_grouped_prompt_counts_only_displayed_members(
    chair_count: int, mixed_geometry: bool,
) -> None:
    items = [_dining_member("dining_table")] + [
        _dining_member("dining_chair", i) for i in range(chair_count)
    ]
    result = RenderPromptBuilder().build(
        model=None, room_type="客餐厅", style_name="现代", style_prompt_config=None,
        has_control_image=True, furniture_names=list({item.name for item in items}),
        furniture_items=items,
        real_geometry_names=["沙发"] if mixed_geometry else None,
        footprint_names=[item.name for item in items] if mixed_geometry else None,
    )
    assert "1张独立餐桌" in result.prompt
    if chair_count:
        assert f"{chair_count}把独立餐椅" in result.prompt
    else:
        assert "把独立餐椅" not in result.prompt
    assert "不得额外补画餐桌或餐椅" in result.prompt
    assert "完整餐桌椅组合" not in result.prompt
    assert "配套餐椅" not in result.prompt
    assert "餐椅缺失" not in result.negative_prompt


@pytest.mark.parametrize("has_control", [False, True])
def test_grouped_set_prompt_does_not_invent_internal_seats(has_control: bool) -> None:
    result = RenderPromptBuilder().build(
        model=None, room_type="餐厅", style_name="现代", style_prompt_config=None,
        has_control_image=has_control, furniture_names=["餐桌"],
        furniture_items=[_dining_member("dining_set")],
    )
    assert "1套完整桌椅模型" in result.prompt
    assert "不推断内部椅数" in result.prompt
    assert "把独立餐椅" not in result.prompt
    assert "配套餐椅" not in result.prompt
    assert "餐椅缺失" not in result.negative_prompt


def test_explicit_empty_display_list_does_not_restore_legacy_dining() -> None:
    result = RenderPromptBuilder().build(
        model=None, room_type="餐厅", style_name="现代", style_prompt_config=None,
        has_control_image=True, furniture_names=["餐桌"], furniture_items=[],
    )
    assert "完整餐桌椅组合" not in result.prompt
    assert "配套餐椅" not in result.prompt
    assert "餐椅缺失" not in result.negative_prompt


def test_prompt_anchors_furniture_with_exact_screen_centers_and_spacing() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="客餐厅",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        furniture_names=["沙发", "茶几"],
        furniture_spots=[
            _spot("沙发", 0.22, 3.0, 0.61),
            _spot("茶几", 0.38, 2.0, 0.73),
        ],
    )

    assert "沙发=(22%,61%)" in result.prompt
    assert "茶几=(38%,73%)" in result.prompt
    assert "不得调换彼此的位置" in result.prompt
    assert "不得平移、合并" in result.prompt
    assert "茶几中心与沙发中心线对齐" in result.prompt
    assert "两者不得左右错位、贴合、穿插或占地重叠" in result.prompt


def test_prompt_hard_locks_control_map_camera_and_screen_positions() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="客餐厅",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        visible_openings=[_vo("w1", "window", "front", "front")],
    )

    assert "其像素坐标就是最终画面的取景基准" in result.prompt
    assert "保持相机位置、朝向、水平线、透视消失点" in result.prompt
    assert "不得旋转、镜像、反向取景" in result.prompt
    assert "门、窗、墙角和家具占位必须留在控制图对应的画面位置" in result.prompt
    assert "不是门、门洞或木门" in result.prompt
    assert "不得改成任何门扇或门框" in result.prompt
    assert "反向视角" in result.negative_prompt
    assert "机位漂移" in result.negative_prompt
    assert "门窗屏幕位置漂移" in result.negative_prompt
    assert "落地窗变成木门" in result.negative_prompt


@pytest.mark.parametrize("room_type", ["主卧", "次卧", "卧室", "master_bedroom"])
def test_bedroom_prompt_keeps_selected_style_without_inventing_furniture(
    room_type: str,
) -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type=room_type,
        style_name="自然藤编",
        style_prompt_config={
            "style_keywords": ["自然", "低饱和绿"],
            "material_keywords": ["原色藤编", "深色木饰面"],
            "lighting": "暖色间接照明",
        },
        has_control_image=True,
        control_map_style="solid",
        furniture_names=["床"],
        appearance_primary_names=["床"],
        visible_openings=[_vo("w1", "window", "left", "left")],
    )

    assert "风格：自然藤编，关键词：自然、低饱和绿" in result.prompt
    assert "主要材质：原色藤编、深色木饰面" in result.prompt
    assert "灯光：暖色间接照明" in result.prompt
    assert "图3是床的外观参考图" in result.prompt
    assert "准确表现材质纹理、光照、阴影和物体接触关系" in result.prompt
    assert "不得为营造风格额外添加、删除或替换物件" in result.prompt
    assert "不额外补画物件" in result.prompt
    for unrequested_design in (
        "高品质现代样板间", "暖灰", "浅米色", "低饱和木色", "软包床", "分层床品",
        "床边地毯", "床头灯", "通高纱帘", "护墙板", "克制的护墙板或木饰面",
    ):
        assert unrequested_design not in result.prompt
    assert "整屋单一灰白材质" not in result.negative_prompt


@pytest.mark.parametrize("has_style_reference", [False, True])
@pytest.mark.parametrize("reference_kind", ["primary", "contact_sheet"])
def test_furniture_appearance_overrides_global_style_but_keeps_geometry(
    has_style_reference: bool, reference_kind: str,
) -> None:
    result = RenderPromptBuilder().build(
        model=None, room_type="主卧", style_name="现代简约",
        style_prompt_config=STYLE_CONFIG, has_control_image=True,
        has_style_reference=has_style_reference,
        appearance_primary_names=["床"] if reference_kind == "primary" else [],
        appearance_sheet_count=1 if reference_kind == "contact_sheet" else 0,
    )

    assert "房间结构、门窗、家具数量与布局、机位及裁切关系优先级最高" in result.prompt
    assert "对应家具的颜色、材质和造型以其外观参考图为准" in result.prompt
    assert "优先于风格文字和风格参考图" in result.prompt
    assert "全局风格仅用于未被外观参考锁定的表面与环境光照" in result.prompt
    assert "外观参考不得改变控制图中的家具位置、数量、朝向、体量及裁切关系" in result.prompt
    if has_style_reference:
        assert "图3是风格参考图" in result.prompt
        assert "不得照搬图3中的家具、软装、摆位或机位" in result.prompt
    else:
        assert "图3是风格参考图" not in result.prompt
        assert "不得照搬图3" not in result.prompt


def test_prompt_without_furniture_references_does_not_claim_appearance_images() -> None:
    result = RenderPromptBuilder().build(
        model=None, room_type="主卧", style_name="现代简约",
        style_prompt_config=STYLE_CONFIG, has_control_image=True,
        has_style_reference=True,
    )

    assert "本场景附带家具外观参考" not in result.prompt
    assert "对应家具的颜色、材质和造型以其外观参考图为准" not in result.prompt
    assert "只渲染当前布局已有的家具及软装" in result.prompt


def test_bedroom_prompt_does_not_invent_curtains_without_visible_window() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="主卧",
        style_name="现代简约",
        style_prompt_config=STYLE_CONFIG,
        has_control_image=True,
        control_map_style="solid",
        visible_openings=[],
    )

    assert "准确表现材质纹理、光照、阴影和物体接触关系" in result.prompt
    assert "通高纱帘" not in result.prompt
    assert "没有窗户" in result.prompt


def test_prompt_selects_matching_room_by_name_not_first() -> None:
    model = SpatialModel(
        rooms=[
            RoomGeometry(
                id="r1",
                name="客厅",
                room_type="living_room",
                area=20.0,
                polygon=[Point2D(0, 0), Point2D(5000, 0), Point2D(5000, 4000), Point2D(0, 4000)],
            ),
            RoomGeometry(
                id="r2",
                name="主卧",
                room_type="",
                area=12.0,
                polygon=[Point2D(0, 0), Point2D(3000, 0), Point2D(3000, 2800), Point2D(0, 2800)],
            ),
        ],
        walls=[],
        openings=[],
        structural_elements=[],
    )
    result = RenderPromptBuilder().build(
        model=model,
        room_type="主卧",
        style_name="现代简约",
        style_prompt_config=None,
    )
    # 应选中名称匹配的「主卧」(第二个房间), 而非默认回退到第一个房间「客厅」
    assert "3.0m×2.8m" in result.prompt
    assert "面积约12㎡" in result.prompt
    assert "5.0m" not in result.prompt


def test_prompt_adds_structure_and_furnish_clause_when_control_image() -> None:
    result = RenderPromptBuilder().build(
        model=None, room_type="客厅", style_name="现代简约",
        style_prompt_config=None, has_control_image=True,
    )
    assert "参考图" in result.prompt          # 保结构指令
    assert "家具" in result.prompt            # 布置家具


def test_prompt_uses_edit_repaint_wording() -> None:
    result = RenderPromptBuilder().build(
        model=None, room_type="客厅", style_name="现代简约",
        style_prompt_config=None, has_control_image=True,
    )
    assert "重绘" in result.prompt              # 指令式口吻(编辑模型)
    assert "保持墙体、门、窗的位置" in result.prompt


def test_prompt_current_style_injects_palette_legend() -> None:
    result = RenderPromptBuilder().build(
        model=None, room_type="客厅", style_name="现代简约",
        style_prompt_config=None, has_control_image=True, control_map_style="solid",
    )
    assert "语义分区图" in result.prompt        # 告知色板语义
    assert "蓝色=门" in result.prompt
    assert "天蓝色=窗" in result.prompt
    assert "玻璃" in result.prompt


def test_prompt_rejects_retired_control_map_style() -> None:
    with pytest.raises(ValueError, match="control_map_style=solid"):
        RenderPromptBuilder().build(
            model=None, room_type="客厅", style_name="现代简约",
            style_prompt_config=None, has_control_image=True,
            control_map_style="lineart",
        )


def test_prompt_no_legend_without_control_image() -> None:
    result = RenderPromptBuilder().build(
        model=None, room_type="客厅", style_name="现代简约",
        style_prompt_config=None, has_control_image=False, control_map_style="solid",
    )
    assert "语义分区图" not in result.prompt     # 无控制图则不注入图例


def test_prompt_geometry_selects_room_by_id() -> None:
    a = RoomGeometry(
        id="A", name="x", room_type="x", area=10.0,
        polygon=[Point2D(0, 0), Point2D(2000, 0), Point2D(2000, 2000), Point2D(0, 2000)],
    )
    b = RoomGeometry(
        id="B", name="y", room_type="y", area=24.0,
        polygon=[Point2D(0, 0), Point2D(6000, 0), Point2D(6000, 4000), Point2D(0, 4000)],
    )
    model = SpatialModel(rooms=[a, b], walls=[], openings=[], structural_elements=[])
    result = RenderPromptBuilder().build(
        model=model, room_type="irrelevant", style_name="现代简约",
        style_prompt_config=None, room_id="B",
    )
    assert "6.0m×4.0m" in result.prompt   # room B footprint
    assert "面积约24㎡" in result.prompt


def test_build_injects_furniture_plan_text() -> None:
    model = SpatialModel(rooms=[], walls=[], openings=[], structural_elements=[])
    result = RenderPromptBuilder().build(
        model=model, room_type="儿童房", style_name="现代简约",
        style_prompt_config={}, has_control_image=True,
        furniture_plan_text="儿童房家具布置：儿童床放在远离窗户的一侧。",
    )
    assert "儿童床放在远离窗户的一侧" in result.prompt


def _bedroom_with_neighbor_openings() -> SpatialModel:
    room = RoomGeometry(
        id="r1", name="主卧", room_type="bedroom", area=12.0,
        polygon=[Point2D(0, 0), Point2D(4000, 0), Point2D(4000, 3000), Point2D(0, 3000)],
    )
    openings = [
        # 贴合本房间边界:1 门 2 窗
        OpeningGeometry(
            id="d1", kind="door", points=[Point2D(1000, 0), Point2D(1900, 0)], host_ids=[]
        ),
        OpeningGeometry(
            id="w1", kind="window", points=[Point2D(0, 1000), Point2D(0, 2000)], host_ids=[]
        ),
        OpeningGeometry(
            id="w2", kind="window", points=[Point2D(1000, 3000), Point2D(2500, 3000)],
            host_ids=[],
        ),
        # 远处邻室的门窗:不得计入(问题 #3 的全户型计数)
        OpeningGeometry(
            id="d9", kind="door", points=[Point2D(9000, 9000), Point2D(9900, 9000)], host_ids=[]
        ),
        OpeningGeometry(
            id="w9", kind="window", points=[Point2D(9000, 8000), Point2D(9000, 8800)],
            host_ids=[],
        ),
    ]
    return SpatialModel(rooms=[room], walls=[], openings=openings, structural_elements=[])


def test_prompt_counts_only_target_room_openings() -> None:
    result = RenderPromptBuilder().build(
        model=_bedroom_with_neighbor_openings(),
        room_type="bedroom",
        style_name="现代简约",
        style_prompt_config=None,
    )
    # 全户型 2 门 3 窗,目标房间只贴边 1 门 2 窗
    assert "含1处门、2处窗" in result.prompt


def test_prompt_visible_openings_filter_narrows_counts() -> None:
    result = RenderPromptBuilder().build(
        model=_bedroom_with_neighbor_openings(),
        room_type="bedroom",
        style_name="现代简约",
        style_prompt_config=None,
        visible_openings=[_vo("w1", "window")],
    )
    # 只数可见集内的开口;计 0 的种类不写(不出现"0处")
    assert "含1处窗" in result.prompt
    assert "处门" not in result.prompt


def test_prompt_door_anchor_names_screen_positions() -> None:
    # 方位锚定:可见门按 left/front/right 点名(真机失真:门被画成格栅装饰/窗)
    result = RenderPromptBuilder().build(
        model=None, room_type="客厅", style_name="奶油风",
        style_prompt_config=None, has_control_image=True, control_map_style="solid",
        visible_openings=[_vo("d1", "door", "left"), _vo("d2", "door", "right")],
    )
    assert "画面左侧、画面右侧的黑色实心矩形是门洞" in result.prompt
    assert "不得画成窗或装饰线条" in result.prompt
    assert "额外门" in result.negative_prompt
    assert "新增门洞" in result.negative_prompt


def test_prompt_no_visible_door_forbids_hallucinated_door() -> None:
    # 有开口信息但视角内无门：不诱导绘门，并钉死连续墙面。
    result = RenderPromptBuilder().build(
        model=None, room_type="客厅", style_name="奶油风",
        style_prompt_config=None, has_control_image=True, control_map_style="solid",
        visible_openings=[],
    )
    assert "黑色实心矩形是门洞" not in result.prompt
    assert "没有可见门、门框或门洞" in result.prompt
    assert "墙面必须保持连续完整" in result.prompt
    assert "凭空出现的门" in result.negative_prompt
    assert "墙面开口" in result.negative_prompt


def test_prompt_without_opening_info_keeps_generic_door_sentence() -> None:
    # 无开口信息(如结构闸前):保底通用句
    result = RenderPromptBuilder().build(
        model=None, room_type="客厅", style_name="奶油风",
        style_prompt_config=None, has_control_image=True, control_map_style="solid",
    )
    assert "黑色实心矩形是门洞" in result.prompt


def test_prompt_no_window_declaration_when_no_visible_window() -> None:
    # 视角内无窗 → 声明不要造窗(真机失真:远墙被编造百叶窗);有窗 → 不注入
    builder = RenderPromptBuilder()
    without_window = builder.build(
        model=None, room_type="客厅", style_name="奶油风",
        style_prompt_config=None, has_control_image=True, control_map_style="solid",
        visible_openings=[_vo("d1", "door", "left")],
    )
    assert "没有窗户" in without_window.prompt
    with_window = builder.build(
        model=None, room_type="客厅", style_name="奶油风",
        style_prompt_config=None, has_control_image=True, control_map_style="solid",
        visible_openings=[_vo("w1", "window")],
    )
    assert "没有窗户" not in with_window.prompt


def test_prompt_window_anchor_preserves_side_wall_plane() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="卫生间",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        visible_openings=[_vo("w1", "window", "right", "right")],
    )
    assert "画面右侧、位于右侧纵深墙面的天蓝色区域是窗户" in result.prompt
    assert "不得跨过墙角移动到相邻墙面" in result.prompt
    assert "侧墙窗不得改到正面墙或家具后方" in result.prompt
    assert "天蓝色只表示窗的位置" in result.prompt
    assert "不得保留青蓝色语义占位块" in result.prompt
    assert "适量透射和反射层次" in result.prompt
    assert "不编造可识别地标" in result.prompt
    assert "天然蓝天、夜景或磨砂玻璃" in result.prompt
    assert "窗户跨墙移位" in result.negative_prompt


def test_prompt_allows_only_indirect_light_from_room_window_outside_view() -> None:
    result = RenderPromptBuilder().build(
        model=_model(),
        room_type="master_bedroom",
        room_id="r1",
        style_name="现代简约",
        style_prompt_config=STYLE_CONFIG,
        style_kit_config=default_style_kit_for_code("modern_minimal").model_dump(
            mode="python"
        ),
        has_control_image=True,
        visible_openings=[],
    )

    assert "没有可见窗户" in result.prompt
    assert "存在位于画外的真实窗户" in result.prompt
    assert "可以表现来自画外窗的间接自然采光" in result.prompt
    assert "不得在画面内补画窗" in result.prompt
    assert "仅允许目标房间画外真实窗提供间接自然采光" in result.prompt
    assert "采光以室内灯光为主" not in result.prompt


def test_prompt_furniture_anchor_orders_left_to_right_with_depth() -> None:
    # 第三轮方位锚定:逐框点名画面位置(左中右×近远),防两跳重排家具身份
    spots = [
        _spot("沙发", 0.55, 2.0),
        _spot("电视柜", 0.1, 5.0),
        _spot("餐桌", 0.8, 3.0),
    ]
    result = RenderPromptBuilder().build(
        model=None, room_type="起居室", style_name="奶油风",
        style_prompt_config=None, has_control_image=True,
        control_map_style="solid",
        furniture_spots=spots,
        furniture_names=["沙发", "电视柜", "餐桌"],
    )
    assert (
        "电视柜在画面左侧远处、沙发在画面中部近处、餐桌在画面右侧近处" in result.prompt
    )
    assert "不得调换彼此的位置" in result.prompt


def test_prompt_furniture_relations_follow_ruleset_semantics() -> None:
    result = RenderPromptBuilder().build(
        model=None, room_type="起居室", style_name="奶油风",
        style_prompt_config=None, has_control_image=True,
        control_map_style="solid",
        furniture_names=["沙发", "电视柜", "茶几", "餐桌"],
    )
    assert "电视柜与沙发面对面摆放" in result.prompt
    assert "茶几位于沙发正前方" in result.prompt


def test_prompt_current_control_declares_dual_image_roles_and_door_protection() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="步入式衣柜",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
    )
    assert "图1是白模结构控制图" in result.prompt
    assert "图2是同机位语义分区图" in result.prompt
    assert "共2张图" in result.prompt
    assert "彩色平面落位轮廓" in result.prompt
    assert "门区必须保持为门" in result.prompt
    assert "图1只约束墙地顶和门窗结构" in result.prompt
    assert "门洞变成柜体" in result.negative_prompt


def test_prompt_declares_current_furniture_category_colors() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="主卧",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        furniture_names=["床", "床头柜", "衣柜"],
    )

    assert "紫色=床" in result.prompt
    assert "黄色=床头柜" in result.prompt
    assert "橙红色=衣柜" in result.prompt
    assert "每个轮廓的位置、占地尺寸和旋转方向就是对应家具的落位约束" in result.prompt


def test_prompt_bathroom_control_requires_identifiable_fixtures() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="卫生间",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        furniture_names=["马桶", "洗手台", "淋浴"],
    )
    assert "马桶应呈现可辨认的坐便器与水箱" in result.prompt
    assert "洗手台应呈现台盆与水龙头" in result.prompt
    assert "淋浴区应呈现花洒" in result.prompt
    assert "保持各自中心、前后顺序和相互间距" in result.prompt
    assert "不得按常见卫生间模板重新排列" in result.prompt
    assert "不得把洗手台画成厨房水槽" in result.prompt
    assert "透明玻璃围挡、玻璃门及其边框必须竖直" in result.prompt
    assert "不得让玻璃板、玻璃门、金属框或淋浴隔断倒伏" in result.prompt
    assert "厨房水槽" in result.negative_prompt
    assert "倒地玻璃板" in result.negative_prompt
    assert "平铺玻璃门" in result.negative_prompt
    assert "地面玻璃框" in result.negative_prompt


def test_prompt_solid_style_declares_black_door_semantics() -> None:
    # solid 配方:门=实心黑,机位正对门时易被画成窗——显式声明黑色矩形语义
    result = RenderPromptBuilder().build(
        model=None, room_type="客厅", style_name="奶油风",
        style_prompt_config=None, has_control_image=True,
        control_map_style="solid",
    )
    assert "黑色实心矩形是门洞" in result.prompt
    assert "不得画成窗" in result.prompt


def test_prompt_inserts_geometry_maps_after_style_ref() -> None:
    figures = planned_control_figures(
        has_style_reference=True,
        appearance_primary_names=["沙发"],
        include_geometry_maps=True,
    )
    assert [item.role for item in figures] == [
        "whitebox",
        "semantic",
        "style_ref",
        "depth",
        "normal",
        "silhouette",
        "appearance_ref",
    ]
    by_role = {item.role: item for item in figures}
    assert by_role["depth"].caption == "深度控制图"
    assert by_role["normal"].caption == "法线控制图"
    assert by_role["silhouette"].caption == "轮廓控制图"
    result = RenderPromptBuilder().build(
        model=None,
        room_type="客厅",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        has_style_reference=True,
        appearance_primary_names=["沙发"],
        include_geometry_maps=True,
    )
    assert "图4是深度控制图" in result.prompt
    assert "图5是法线控制图" in result.prompt
    assert "图6是轮廓控制图" in result.prompt
    assert "图7是沙发的外观参考图" in result.prompt


def test_prompt_inserts_geometry_maps_after_semantic_without_style_ref() -> None:
    figures = planned_control_figures(
        has_style_reference=False,
        include_geometry_maps=True,
    )
    assert [item.role for item in figures] == [
        "whitebox",
        "semantic",
        "depth",
        "normal",
        "silhouette",
    ]


def test_planned_figures_from_v6_spec_omit_geometry_maps() -> None:
    spec = type(
        "Spec",
        (),
        {
            "design": type(
                "Design",
                (),
                {
                    "style_reference": object(),
                    "appearance_delivery_plan": [
                        type(
                            "Item",
                            (),
                            {
                                "delivery_kind": "primary",
                                "furniture_names": ["沙发"],
                                "map_id": "appearance_ref:primary:s1",
                                "slot_ids": ["s1"],
                            },
                        )(),
                    ],
                },
            )(),
            "metadata": type(
                "Meta",
                (),
                {
                    "input_contract": type(
                        "Contract",
                        (),
                        {"control_renderer_version": "control-renderer-v6"},
                    )(),
                },
            )(),
        },
    )()
    figures = planned_control_figures_from_spec(spec)
    assert [item.role for item in figures] == [
        "whitebox",
        "semantic",
        "style_ref",
        "appearance_ref",
    ]
    map_ids = planned_model_input_map_ids_from_spec(spec)
    assert "depth" not in map_ids
    assert "normal" not in map_ids
    assert "silhouette" not in map_ids


def test_planned_figures_from_v7_spec_agree_on_map_ids() -> None:
    spec = type(
        "Spec",
        (),
        {
            "design": type(
                "Design",
                (),
                {
                    "style_reference": object(),
                    "appearance_delivery_plan": [
                        type(
                            "Item",
                            (),
                            {
                                "delivery_kind": "primary",
                                "furniture_names": ["沙发"],
                                "map_id": "appearance_ref:primary:s1",
                                "slot_ids": ["s1"],
                            },
                        )(),
                    ],
                },
            )(),
            "metadata": type(
                "Meta",
                (),
                {
                    "input_contract": type(
                        "Contract",
                        (),
                        {"control_renderer_version": "control-renderer-v7"},
                    )(),
                },
            )(),
        },
    )()
    figures = planned_control_figures_from_spec(spec)
    assert [item.role for item in figures] == [
        "whitebox",
        "semantic",
        "style_ref",
        "depth",
        "normal",
        "silhouette",
        "appearance_ref",
    ]
    assert planned_model_input_map_ids_from_spec(spec) == [
        "whitebox",
        "semantic",
        "style_ref",
        "depth",
        "normal",
        "silhouette",
        "appearance_ref:primary:s1",
    ]


def test_primary_appearance_caption_includes_screen_region() -> None:
    item = type(
        "Map",
        (),
        {
            "role": "appearance_ref",
            "source": {
                "delivery_kind": "primary",
                "furniture_name": "沙发",
                "bbox_x1": "12",
                "bbox_y1": "34",
                "bbox_x2": "210",
                "bbox_y2": "400",
            },
        },
    )()
    caption = _caption_for_sent_map(item, 4)
    assert "该家具约在画面区域 (" in caption
    assert "(12,34)-(210,400)" in caption
    assert caption.startswith("沙发的外观参考图")


def test_primary_appearance_caption_omits_region_without_bbox() -> None:
    item = type(
        "Map",
        (),
        {
            "role": "appearance_ref",
            "source": {"delivery_kind": "primary", "furniture_name": "沙发"},
        },
    )()
    caption = _caption_for_sent_map(item, 4)
    assert caption == "沙发的外观参考图"
    assert "该家具约在画面区域" not in caption
    assert "0,0" not in caption


def test_contact_sheet_caption_omits_region_sentence() -> None:
    item = type(
        "Map",
        (),
        {
            "role": "appearance_ref",
            "source": {
                "delivery_kind": "contact_sheet",
                "slot_ids": ["x1", "x2"],
                "bbox_x1": "0",
                "bbox_y1": "0",
                "bbox_x2": "10",
                "bbox_y2": "10",
            },
        },
    )()
    caption = _caption_for_sent_map(item, 6)
    assert caption == "其余2件家具的外观拼图"
    assert "该家具约在画面区域" not in caption
    assert "0,0" not in caption


def _model_input(role: str, **source):
    return type("Map", (), {"role": role, "delivery": "model_input", "source": source})()


def test_apply_appearance_region_sentences_overlays_both_occurrences() -> None:
    frozen = (
        "输入按顺序共4张图：图1是白模结构控制图；图2是同机位语义分区图；"
        "图3是沙发的外观参考图；图4是其余2件家具的外观拼图。"
        "本场景附带家具外观参考：图3是沙发的外观参考图；图4是其余2件家具的外观拼图。"
        "请按对应外观参考图渲染这些家具的颜色、材质和造型，保持与参考图一致。"
    )
    region = "，该家具约在画面区域 (12,34)-(210,400)"
    whitebox = _model_input("whitebox")
    semantic = _model_input("semantic")
    primary = _model_input(
        "appearance_ref",
        delivery_kind="primary",
        furniture_name="沙发",
        bbox_x1="12",
        bbox_y1="34",
        bbox_x2="210",
        bbox_y2="400",
    )
    sheet = _model_input(
        "appearance_ref",
        delivery_kind="contact_sheet",
        slot_ids=["x1", "x2"],
        bbox_x1="0",
        bbox_y1="0",
        bbox_x2="10",
        bbox_y2="10",
    )
    overlaid = apply_appearance_region_sentences(
        frozen, [whitebox, semantic, primary, sheet]
    )
    assert overlaid.count("图3是沙发的外观参考图") == 2
    assert overlaid.count(f"图3是沙发的外观参考图{region}") == 2
    assert overlaid.count("该家具约在画面区域") == 2
    assert overlaid.count("其余2件家具的外观拼图") == frozen.count(
        "其余2件家具的外观拼图"
    )
    assert "0,0" not in overlaid

    again = apply_appearance_region_sentences(
        overlaid, [whitebox, semantic, primary, sheet]
    )
    assert again == overlaid

    param_map = type(
        "Asset",
        (),
        {
            "role": "appearance_ref",
            "delivery": "model_input",
            "parameters": (
                ("delivery_kind", "primary"),
                ("furniture_name", "沙发"),
                ("bbox_x1", "12"),
                ("bbox_y1", "34"),
                ("bbox_x2", "210"),
                ("bbox_y2", "400"),
            ),
        },
    )()
    assert (
        apply_appearance_region_sentences(
            frozen, [whitebox, semantic, param_map, sheet]
        )
        == overlaid
    )

    no_bbox = _model_input(
        "appearance_ref", delivery_kind="primary", furniture_name="沙发"
    )
    unchanged = apply_appearance_region_sentences(
        frozen, [whitebox, semantic, no_bbox, sheet]
    )
    assert unchanged == frozen
    assert "该家具约在画面区域" not in unchanged
    assert "0,0" not in unchanged


def test_apply_appearance_region_sentences_keeps_duplicate_names_on_own_figure() -> None:
    frozen = (
        "图1是白模结构控制图；图2是同机位语义分区图；"
        "图3是床头柜的外观参考图；图4是床头柜的外观参考图。"
        "本场景附带家具外观参考：图3是床头柜的外观参考图；图4是床头柜的外观参考图。"
    )
    left = _model_input(
        "appearance_ref",
        delivery_kind="primary",
        furniture_name="床头柜",
        bbox_x1="10",
        bbox_y1="20",
        bbox_x2="30",
        bbox_y2="40",
    )
    right = _model_input(
        "appearance_ref",
        delivery_kind="primary",
        furniture_name="床头柜",
        bbox_x1="50",
        bbox_y1="60",
        bbox_x2="70",
        bbox_y2="80",
    )
    overlaid = apply_appearance_region_sentences(
        frozen,
        [_model_input("whitebox"), _model_input("semantic"), left, right],
    )
    assert overlaid.count("图3是床头柜的外观参考图，该家具约在画面区域 (10,20)-(30,40)") == 2
    assert overlaid.count("图4是床头柜的外观参考图，该家具约在画面区域 (50,60)-(70,80)") == 2
    assert "(10,20)-(30,40)" in overlaid
    assert "(50,60)-(70,80)" in overlaid


def test_apply_appearance_region_sentences_does_not_steal_suffix_names() -> None:
    frozen = (
        "图1是白模结构控制图；图2是同机位语义分区图；"
        "图3是床的外观参考图；图4是儿童床的外观参考图。"
    )
    bed = _model_input(
        "appearance_ref",
        delivery_kind="primary",
        furniture_name="床",
        bbox_x1="1",
        bbox_y1="2",
        bbox_x2="3",
        bbox_y2="4",
    )
    child = _model_input(
        "appearance_ref",
        delivery_kind="primary",
        furniture_name="儿童床",
        bbox_x1="5",
        bbox_y1="6",
        bbox_x2="7",
        bbox_y2="8",
    )
    instance = type(
        "Map",
        (),
        {"role": "instance", "delivery": "quality_only", "source": {}},
    )()
    overlaid = apply_appearance_region_sentences(
        frozen,
        [_model_input("whitebox"), _model_input("semantic"), instance, bed, child],
    )
    assert "图3是床的外观参考图，该家具约在画面区域 (1,2)-(3,4)" in overlaid
    assert "图4是儿童床的外观参考图，该家具约在画面区域 (5,6)-(7,8)" in overlaid
    assert "图3是儿童床" not in overlaid
    assert "图4是床的外观参考图，该家具约在画面区域 (1,2)-(3,4)" not in overlaid


def test_v6_sent_prompt_does_not_overlay_appearance_regions() -> None:
    frozen = "图1是白模结构控制图；图3是沙发的外观参考图。"
    primary = _model_input(
        "appearance_ref",
        delivery_kind="primary",
        furniture_name="沙发",
        bbox_x1="12",
        bbox_y1="34",
        bbox_x2="210",
        bbox_y2="400",
    )
    assert (
        sent_prompt_with_appearance_regions(
            frozen,
            [_model_input("whitebox"), _model_input("semantic"), primary],
            "control-renderer-v6",
        )
        == frozen
    )
    assert "该家具约在画面区域" not in frozen
    overlaid = sent_prompt_with_appearance_regions(
        frozen,
        [_model_input("whitebox"), _model_input("semantic"), primary],
        "control-renderer-v7",
    )
    assert overlaid != frozen
    assert "图3是沙发的外观参考图，该家具约在画面区域 (12,34)-(210,400)" in overlaid


def test_prompt_template_v13_keeps_geometry_figure_signature() -> None:
    assert RENDER_PROMPT_TEMPLATE_VERSION == "render-prompt-v14"
    assert len(RENDER_PROMPT_TEMPLATE_HASH) == 64
    assert _GEOMETRY_CONTROL_FIGURE_SIGNATURE == (
        "深度控制图",
        "法线控制图",
        "轮廓控制图",
    )
    figures = planned_control_figures(
        has_style_reference=True,
        appearance_primary_names=["沙发"],
        include_geometry_maps=True,
    )
    captions = [item.caption for item in figures]
    assert captions[2] == "风格参考图"
    assert captions[3:6] == list(_GEOMETRY_CONTROL_FIGURE_SIGNATURE)
    assert captions[6] == "沙发的外观参考图"
