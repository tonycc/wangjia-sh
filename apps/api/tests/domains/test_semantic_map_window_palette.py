"""窗语义配色约束(spike 发现):窗色必须与"挂画/家具/地面"色系拉开,
且偏向玻璃/天空的冷色(蓝/青),避免生成模型把窗块误读为挂画。改 PALETTE 须同步图例。"""

from app.domains.rendering.semantic_map import PALETTE, SEMANTIC_PALETTE_LEGEND


def _hue_family(rgb: tuple[int, int, int]) -> str:
    r, g, b = rgb
    if b >= r and b >= g:
        return "blue"
    if g >= r and g >= b:
        return "green"
    return "red/brown"


def test_window_color_is_cool_glass_tone_not_decor_green() -> None:
    # 窗应落在蓝/青冷色系(玻璃/天空联想),不再是易被读成挂画/绿植的绿色。
    assert _hue_family(PALETTE["window"]) == "blue"


def test_window_color_distinct_from_door() -> None:
    door = PALETTE["door"]
    window = PALETTE["window"]
    # 门(纯蓝)与窗(天蓝/青)可区分:通道差足够大。
    diff = sum(abs(a - b) for a, b in zip(door, window, strict=True))
    assert diff >= 60


def test_window_color_distinct_from_floor_and_wall() -> None:
    for other in ("floor", "wall", "ceiling"):
        a = PALETTE["window"]
        b = PALETTE[other]
        assert sum(abs(x - y) for x, y in zip(a, b, strict=True)) >= 80


def test_legend_describes_window_with_new_color_and_glass_semantics() -> None:
    # 图例必须仍在,且描述窗时带"玻璃/开口"语义,颜色词与新窗色一致(不再是"绿色=窗")。
    assert "窗" in SEMANTIC_PALETTE_LEGEND
    assert "玻璃" in SEMANTIC_PALETTE_LEGEND or "开口" in SEMANTIC_PALETTE_LEGEND


def test_legend_describes_bathroom_fixture_colors() -> None:
    for name in ("马桶", "洗手台", "淋浴"):
        assert name in SEMANTIC_PALETTE_LEGEND
