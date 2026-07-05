from app.integrations.ai_render.base import control_canvas_for_image_size, parse_image_size


def test_parse_image_size_accepts_x_star_and_unicode_separators() -> None:
    assert parse_image_size("1024x1024") == (1024, 1024)
    assert parse_image_size("1280*720") == (1280, 720)
    assert parse_image_size("1536×1024") == (1536, 1024)
    assert parse_image_size(" 1536 X 1024 ") == (1536, 1024)


def test_parse_image_size_rejects_named_tiers_and_invalid_values() -> None:
    assert parse_image_size("2K") is None       # ali 命名档位,无法推导比例
    assert parse_image_size("auto") is None
    assert parse_image_size(None) is None
    assert parse_image_size("") is None
    assert parse_image_size("0x100") is None
    assert parse_image_size("-1024x768") is None
    assert parse_image_size("axb") is None
    assert parse_image_size("1024x768x2") is None


def test_control_canvas_scales_long_edge_and_keeps_aspect() -> None:
    assert control_canvas_for_image_size("1024x1024") == (1280, 1280)
    assert control_canvas_for_image_size("1536x1024") == (1280, 853)   # 横图
    assert control_canvas_for_image_size("1024x1536") == (853, 1280)   # 竖图
    assert control_canvas_for_image_size("1280*720") == (1280, 720)


def test_control_canvas_falls_back_to_square_when_unparseable() -> None:
    assert control_canvas_for_image_size("2K") == (1280, 1280)
    assert control_canvas_for_image_size(None) == (1280, 1280)
