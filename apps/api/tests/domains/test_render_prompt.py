from app.domains.rendering.control_maps import (
    OpeningGeometry,
    Point2D,
    RoomGeometry,
    SpatialModel,
)
from app.domains.rendering.prompt import RenderPromptBuilder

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
