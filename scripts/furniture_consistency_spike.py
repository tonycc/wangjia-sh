"""家具一致性 Stage 0 spike：同一段家具布局文字，分别注入彩平图和透视效果图。

运行(需真实北京区图像 key)：
    cd apps/api
    DASHSCOPE_API_KEY=sk-xxx uv run python ../../scripts/furniture_consistency_spike.py

产物 /tmp/furniture_spike/：colored.png(彩平图) + render.png(透视效果图) + 两张控制图。
人眼判断：两张是不是同一个房间——同套家具(儿童床/书桌/书架/衣柜)、床靠同一面墙。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "apps", "api"))

from app.domains.floorplans.colored_preview import render_floorplan_lineart  # noqa: E402
from app.domains.rendering.control_maps import SpatialModelBuilder  # noqa: E402
from app.domains.rendering.perspective import render_room_wireframe  # noqa: E402
from app.integrations.ai_render.base import AiRenderRequest  # noqa: E402
from app.integrations.ai_render.wanxiang_images import WanxiangImageRenderAdapter  # noqa: E402
from app.integrations.kujiale.mock import MockKujialeAdapter  # noqa: E402

OUT = "/tmp/furniture_spike"
ROOM = "儿童房"
# 手写的「家具布局文字」——Stage 1 的规划器将自动生成这种文字。
# 关键：用两视角都能看到的「窗户」作共享地标锚定，避免"最长的墙"这种有歧义的措辞。
FURNITURE_TEXT = (
    "家具布置：书桌紧靠窗户摆放并配座椅；儿童床放在远离窗户的一侧、床头靠墙；"
    "衣柜和书架靠床同一侧的墙；房门口留出通道、不放挡门家具。"
)
COLORED_PROMPT = (
    f"一张彩色俯视室内平面图（彩平图），按参考线稿的外轮廓布置。整套户型只有一个房间：{ROOM}。"
    f"{FURNITURE_TEXT}只在这一个房间内摆放上述家具，不要添加任何内部隔墙或房间分隔。"
    "现代简约风格，俯视正交视角，整洁清晰。不要任何文字、标注、尺寸、数字、水印、图例。"
)
RENDER_PROMPT = (
    f"室内透视实景效果图，{ROOM}，现代简约风格。{FURNITURE_TEXT}"
    "严格保持参考图中的墙体、门、窗位置与房间比例，按上述布置摆放家具，光线自然。"
)


def build_model():
    mesh = MockKujialeAdapter().get_structure_mesh("kjl-sz-sunshine-a2")
    source = {
        "roomInfoList": mesh.roomInfoList,
        "wallProfile": mesh.wallProfile,
        "holeInfoList": mesh.holeInfoList,
        "elementMeshInfoList": mesh.elementMeshInfoList,
    }
    return SpatialModelBuilder().build(source)


def main() -> None:
    api_key = os.environ.get("DASHSCOPE_API_KEY")
    if not api_key:
        raise SystemExit("请先 export DASHSCOPE_API_KEY=sk-xxx")
    os.makedirs(OUT, exist_ok=True)

    model = build_model()
    lineart, _ = render_floorplan_lineart(model, 1280)
    wireframe = render_room_wireframe(model, ROOM, room_id="843")
    if not wireframe:
        raise SystemExit("透视线框为空——检查 mock 房间选择")
    with open(f"{OUT}/colored_lineart.png", "wb") as handle:
        handle.write(lineart)
    with open(f"{OUT}/render_wireframe.png", "wb") as handle:
        handle.write(wireframe)

    wan = WanxiangImageRenderAdapter(api_key=api_key)
    colored = wan.render_scene(
        AiRenderRequest(
            job_id="spike", scene_id="colored", room_type="floorplan",
            style_code="modern", prompt=COLORED_PROMPT, control_image_bytes=lineart,
        )
    )
    render = wan.render_scene(
        AiRenderRequest(
            job_id="spike", scene_id="render", room_type=ROOM,
            style_code="modern", prompt=RENDER_PROMPT, control_image_bytes=wireframe,
        )
    )
    with open(f"{OUT}/colored.png", "wb") as handle:
        handle.write(colored.image_bytes or b"")
    with open(f"{OUT}/render.png", "wb") as handle:
        handle.write(render.image_bytes or b"")
    print(f"产物在 {OUT}/：colored.png 与 render.png")
    print("人眼判断：两张是否同一房间——同套家具、床靠同一面墙？")


if __name__ == "__main__":
    main()
