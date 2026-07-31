from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RoomGeometry,
    SpatialModel,
)
from app.domains.rendering.perspective import FurnitureSpot, VisibleOpening
from app.domains.rendering.prompt import RenderPromptBuilder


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


def test_prompt_prioritizes_full_room_over_oversized_furniture() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="客厅",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        furniture_filled=True,
    )

    assert "以展示空间整体为主" in result.prompt
    assert "自然广角的全景视角" in result.prompt
    assert "家具不得被放大" in result.prompt
    assert "不得占据画面主体" in result.prompt
    assert "家具比例过大" in result.negative_prompt
    assert "家具近景特写" in result.negative_prompt
    assert "家具占满画面" in result.negative_prompt


def test_semantic_footprint_prompt_requires_real_furniture_and_rejects_proxy_boxes() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="客餐厅",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        furniture_footprint=True,
        furniture_names=["沙发", "茶几", "餐桌"],
    )

    assert "彩色粗线矩形仅是家具平面落位标记" in result.prompt
    assert "生成对应类别的真实完整家具" in result.prompt
    assert "不得保留彩色线、纯色方块、占位盒" in result.prompt
    assert "彩色平面落位轮廓" in result.prompt
    assert "轮廓不是家具外观" in result.prompt
    assert "彩色方块" in result.negative_prompt
    assert "家具占位盒" in result.negative_prompt
    assert "未实体化家具" in result.negative_prompt


def test_semantic_footprint_prompt_keeps_complete_living_and_dining_zones() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="客餐厅",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        furniture_footprint=True,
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


def test_prompt_anchors_furniture_with_exact_screen_centers_and_spacing() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="客餐厅",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        furniture_footprint=True,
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


def test_bedroom_prompt_uses_warm_layered_showroom_composition() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="主卧",
        style_name="现代简约",
        style_prompt_config=STYLE_CONFIG,
        has_control_image=True,
        control_map_style="solid",
        furniture_filled=True,
        visible_openings=[_vo("w1", "window", "left", "left")],
    )

    assert "高品质现代样板间" in result.prompt
    assert "暖灰、浅米色和低饱和木色" in result.prompt
    assert "软包床" in result.prompt
    assert "通高纱帘" in result.prompt
    assert "约占画面宽度45%至55%" in result.prompt
    assert "至少保留约三分之一画面" in result.prompt
    assert "柜体贴近镜头" in result.negative_prompt
    assert "家具封满画面" in result.negative_prompt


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

    assert "高品质现代样板间" in result.prompt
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


def test_prompt_edit_mode_uses_repaint_wording() -> None:
    result = RenderPromptBuilder().build(
        model=None, room_type="客厅", style_name="现代简约",
        style_prompt_config=None, has_control_image=True, render_mode="edit",
    )
    assert "重绘" in result.prompt              # 指令式口吻(编辑模型)
    assert "保持墙体、门、窗的位置" in result.prompt


def test_prompt_reference_mode_unchanged() -> None:
    result = RenderPromptBuilder().build(
        model=None, room_type="客厅", style_name="现代简约",
        style_prompt_config=None, has_control_image=True, render_mode="reference",
    )
    assert result.prompt.count("重绘") == 0     # 参考图口吻,无"重绘"指令
    assert "严格保持参考图中的墙体、门、窗位置与房间结构" in result.prompt
    assert "不要增加或删减任何门窗" in result.prompt  # OPT4-3 T4 防增减(图文一致)


def test_prompt_semantic_style_injects_palette_legend() -> None:
    result = RenderPromptBuilder().build(
        model=None, room_type="客厅", style_name="现代简约",
        style_prompt_config=None, has_control_image=True, control_map_style="semantic",
    )
    assert "语义分区图" in result.prompt        # 告知色板语义
    assert "蓝色=门" in result.prompt
    assert "天蓝色=窗" in result.prompt
    assert "玻璃" in result.prompt


def test_prompt_lineart_style_omits_palette_legend() -> None:
    result = RenderPromptBuilder().build(
        model=None, room_type="客厅", style_name="现代简约",
        style_prompt_config=None, has_control_image=True, control_map_style="lineart",
    )
    assert "语义分区图" not in result.prompt     # 线框自解释,无需图例


def test_prompt_no_legend_without_control_image() -> None:
    result = RenderPromptBuilder().build(
        model=None, room_type="客厅", style_name="现代简约",
        style_prompt_config=None, has_control_image=False, control_map_style="semantic",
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
    assert "窗户跨墙移位" in result.negative_prompt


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
        control_map_style="solid", furniture_wireframe=True,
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
        control_map_style="solid", furniture_wireframe=True,
        furniture_names=["沙发", "电视柜", "茶几", "餐桌"],
    )
    assert "电视柜与沙发面对面摆放" in result.prompt
    assert "茶几位于沙发正前方" in result.prompt


def test_prompt_anchor_absent_without_wireframe() -> None:
    # 家具框没进控制图(none 路径):不注入锚定/关系句
    result = RenderPromptBuilder().build(
        model=None, room_type="起居室", style_name="奶油风",
        style_prompt_config=None, has_control_image=True,
        control_map_style="solid", furniture_wireframe=False,
        furniture_spots=[_spot("沙发", 0.5, 2.0)],
        furniture_names=["沙发", "电视柜"],
    )
    assert "占位框的对应位置" not in result.prompt
    assert "面对面摆放" not in result.prompt


def test_prompt_wireframe_flag_injects_furniture_placeholder_clause() -> None:
    # LI-4:家具体块进控制图时,第一跳必须声明线框=占位语义
    # (2026-07-13 真机失真:框被画成金属架、沙发自行摆位)
    result = RenderPromptBuilder().build(
        model=None, room_type="客厅", style_name="奶油风",
        style_prompt_config=None, has_control_image=True,
        control_map_style="solid", furniture_wireframe=True,
    )
    assert "家具摆放占位标记" in result.prompt
    assert "不得残留任何线框" in result.prompt
    assert "金属框架" in result.negative_prompt


def test_prompt_without_wireframe_flag_stays_clean() -> None:
    # 开关关(furniture_control_style=none 路径):不注入占位句/负面词,配方不变
    result = RenderPromptBuilder().build(
        model=None, room_type="客厅", style_name="奶油风",
        style_prompt_config=None, has_control_image=True,
        control_map_style="solid",
    )
    assert "占位标记" not in result.prompt
    assert "金属框架" not in result.negative_prompt


def test_prompt_filled_control_declares_dual_image_roles_and_door_protection() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="步入式衣柜",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        furniture_filled=True,
    )
    assert "图1是白模结构控制图，图2是语义分区图" in result.prompt
    assert "紫色=通用家具占位实体" in result.prompt
    assert "门区必须保持为门" in result.prompt
    assert "灰色实体几何块与图2中的家具语义色块" in result.prompt
    assert "门洞变成柜体" in result.negative_prompt


def test_prompt_declares_current_furniture_category_colors() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="主卧",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        furniture_filled=True,
        furniture_names=["床", "床头柜", "衣柜"],
    )

    assert "紫色=床" in result.prompt
    assert "黄色=床头柜" in result.prompt
    assert "橙红色=衣柜" in result.prompt
    assert "每个色块的屏幕位置、朝向和体量就是对应家具的硬约束" in result.prompt


def test_prompt_directional_furniture_preserves_headboard_wall_attachment() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="主卧",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        furniture_filled=True,
        furniture_directional=True,
        furniture_names=["床", "床头柜", "衣柜"],
    )

    assert "高薄板是床头板" in result.prompt
    assert "所在方向及其贴靠墙面" in result.prompt
    assert "不得翻转、旋转或移动到其他墙面" in result.prompt


def test_prompt_bathroom_filled_control_requires_identifiable_fixtures() -> None:
    result = RenderPromptBuilder().build(
        model=None,
        room_type="卫生间",
        style_name="现代简约",
        style_prompt_config=None,
        has_control_image=True,
        control_map_style="solid",
        furniture_filled=True,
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


def test_prompt_lineart_style_omits_door_semantics() -> None:
    # lineart 控制图门不是实心黑,不注入该句
    result = RenderPromptBuilder().build(
        model=None, room_type="客厅", style_name="奶油风",
        style_prompt_config=None, has_control_image=True,
        control_map_style="lineart",
    )
    assert "黑色实心矩形" not in result.prompt
