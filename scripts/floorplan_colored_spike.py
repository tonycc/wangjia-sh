"""户型彩平图 Stage 0 spike：俯视线稿 → 无文字彩色带家具平面图，质量够不够？

用真实 DashScope key 运行：
    cd apps/api
    DASHSCOPE_API_KEY=sk-xxx uv run python ../../scripts/floorplan_colored_spike.py

产物存到 /tmp/floorplan_spike/：lineart.png（线稿）+ colored.png（出图）。
人眼判断 colored.png：(1) 房间分隔/墙体忠实于线稿，(2) 好看像彩平图（家具+材质），(3) 无文字。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "apps", "api"))

from app.domains.rendering.control_maps import RasterCanvas  # noqa: E402
from app.integrations.ai_render.base import AiRenderRequest  # noqa: E402
from app.integrations.ai_render.wanxiang_images import WanxiangImageRenderAdapter  # noqa: E402

OUT_DIR = "/tmp/floorplan_spike"
PROMPT = (
    "一张彩色俯视室内平面图（彩平图），按参考线稿的房间分隔与墙体布局，"
    "为每个房间铺木地板或瓷砖材质，并摆放合适的家具："
    "客厅放沙发茶几电视柜，卧室放床和衣柜，厨房放橱柜灶台，卫生间放洁具，"
    "现代简约风格，俯视正交视角，整洁清晰。"
    "严格保持参考图中的墙体与房间分隔位置。"
    "不要任何文字、标注、尺寸、数字、水印、图例。"
)


def build_floorplan_lineart() -> bytes:
    """手绘一个简单 2 室户型的俯视线稿：外墙 + 4 个房间分隔 + 几个门洞缺口。"""
    size = 1280
    canvas = RasterCanvas(size, size, (255, 255, 255))
    black = (0, 0, 0)

    def rect(x1: int, y1: int, x2: int, y2: int) -> None:
        canvas.draw_polyline(
            [(x1, y1), (x2, y1), (x2, y2), (x1, y2)], black, thickness=4, closed=True
        )

    # outer wall
    rect(140, 160, 1140, 1120)
    # vertical split (left rooms | right area) at x=620
    canvas.draw_line((620, 160), (620, 720), black, thickness=4)
    # horizontal split (top | bottom) at y=620 on the left
    canvas.draw_line((140, 620), (620, 620), black, thickness=4)
    # right-side split: 客厅(bottom) / 厨房(top) at y=520
    canvas.draw_line((620, 520), (1140, 520), black, thickness=4)
    # door gaps: redraw small white segments over walls to suggest doorways
    for x1, y1, x2, y2 in [
        (300, 620, 380, 620),   # between top-left and bottom-left room
        (620, 360, 620, 440),   # between left-top room and right area
        (620, 800, 620, 880),   # between bottom-left room and 客厅
    ]:
        canvas.draw_line((x1, y1), (x2, y2), (255, 255, 255), thickness=6)
    return canvas.to_png()


def main() -> None:
    api_key = os.environ.get("DASHSCOPE_API_KEY")
    if not api_key:
        raise SystemExit("请先 export DASHSCOPE_API_KEY=sk-xxx")
    os.makedirs(OUT_DIR, exist_ok=True)

    lineart = build_floorplan_lineart()
    lineart_path = os.path.join(OUT_DIR, "lineart.png")
    with open(lineart_path, "wb") as handle:
        handle.write(lineart)
    print(f"线稿已存: {lineart_path} —— 先看是否像个多房间户型俯视图")

    adapter = WanxiangImageRenderAdapter(api_key=api_key)  # 默认 wan2.7-image-pro, 1280*1280
    result = adapter.render_scene(
        AiRenderRequest(
            job_id="spike",
            scene_id="floorplan",
            room_type="floorplan",
            style_code="modern_minimal",
            prompt=PROMPT,
            control_image_bytes=lineart,
        )
    )
    out_path = os.path.join(OUT_DIR, "colored.png")
    with open(out_path, "wb") as handle:
        handle.write(result.image_bytes)
    print(f"出图已存: {out_path}")
    print("\n人眼判断 colored.png：(1) 房间分隔忠实  (2) 好看像彩平图  (3) 无文字")


if __name__ == "__main__":
    main()
