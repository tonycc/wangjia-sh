"""线框泄漏启发式:谷值细线密度高 → 家具占位框残留(含浅灰框)。"""

import io

from PIL import Image, ImageDraw

from app.domains.rendering.prompt import RenderPromptBuilder
from app.domains.rendering.quality import looks_like_wireframe_leak


def _png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_looks_like_wireframe_leak_detects_box_outlines() -> None:
    image = Image.new("RGB", (512, 512), (240, 240, 240))
    draw = ImageDraw.Draw(image)
    # 模拟床/衣柜空心线框(近黑)
    for box in ((80, 120, 280, 280), (320, 80, 460, 400), (100, 320, 300, 460)):
        draw.rectangle(box, outline=(10, 10, 10), width=2)
    assert looks_like_wireframe_leak(_png_bytes(image)) is True


def test_looks_like_wireframe_leak_detects_grey_box_outlines() -> None:
    # 真机泄漏常见:浅灰空心框叠在暖色地板上(旧暗像素启发式会漏)
    image = Image.new("RGB", (512, 512), (220, 210, 195))
    draw = ImageDraw.Draw(image)
    for box in ((80, 120, 280, 280), (320, 80, 460, 400), (100, 320, 300, 460)):
        draw.rectangle(box, outline=(150, 145, 140), width=2)
    assert looks_like_wireframe_leak(_png_bytes(image)) is True


def test_looks_like_wireframe_leak_ignores_solid_furniture() -> None:
    image = Image.new("RGB", (512, 512), (230, 225, 215))
    draw = ImageDraw.Draw(image)
    draw.rectangle((60, 100, 260, 300), fill=(120, 90, 70))
    draw.rectangle((300, 80, 470, 420), fill=(200, 200, 205))
    draw.ellipse((180, 340, 320, 460), fill=(90, 110, 80))
    assert looks_like_wireframe_leak(_png_bytes(image)) is False


def test_looks_like_wireframe_leak_empty_bytes() -> None:
    assert looks_like_wireframe_leak(None) is False
    assert looks_like_wireframe_leak(b"") is False


def test_build_refine_wireframe_cleanup_prompt() -> None:
    result = RenderPromptBuilder().build_refine_wireframe_cleanup(
        "现代简约", furniture_names=["床", "衣柜", "衣架"],
    )
    assert "线框" in result.prompt
    assert "床、衣柜、衣架" in result.prompt
    assert "不是建筑结构" in result.prompt
    assert "灰色线框" in result.negative_prompt or "线框" in result.negative_prompt
