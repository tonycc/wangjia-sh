"""Phase B Stage 0 spike：阿里线稿条件控制能否从透视线框图生成忠实又好看的室内图？

用真实 DashScope key 运行：
    cd apps/api
    DASHSCOPE_API_KEY=sk-xxx uv run python ../../scripts/wanxiang_lineart_spike.py

产物存到 /tmp/phase_b_spike/：control_wireframe.png（控制图）+ output_reference.png（出图）。
然后人眼判断：出图是否(1)忠实于线框结构(墙/门窗位置)、(2)好看。
"""
import base64
import math
import os
import sys

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "apps", "api"))

from app.domains.rendering.control_maps import RasterCanvas  # noqa: E402
from app.domains.rendering.perspective import Camera, project_point  # noqa: E402

OUT_DIR = "/tmp/phase_b_spike"
ENDPOINT = (
    "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
)
PROMPT = (
    "现代简约风格的客厅，写实室内设计效果图，自然采光，eye-level 透视视角，构图整洁。"
    "严格保持参考图中的墙体、门、窗位置与房间结构。"
)


def build_room_wireframe() -> bytes:
    """画一个 4m(x) x 3m(z) x 2.8m(y) 的房间，远墙有窗、右墙有门，透视线框。"""
    width = height = 1280
    camera = Camera(
        eye=(0.6, 1.5, 0.4),
        target=(2.2, 1.4, 3.0),
        up=(0.0, 1.0, 0.0),
        fov_horizontal_rad=math.radians(60),
        width=width,
        height=height,
    )
    floor = [(0, 0, 0), (4, 0, 0), (4, 0, 3), (0, 0, 3)]
    ceiling = [(0, 2.8, 0), (4, 2.8, 0), (4, 2.8, 3), (0, 2.8, 3)]
    window = [(1.2, 1.0, 3), (2.8, 1.0, 3), (2.8, 2.2, 3), (1.2, 2.2, 3)]
    door = [(4, 0, 1.0), (4, 2.1, 1.0), (4, 2.1, 1.9), (4, 0, 1.9)]

    edges: list[tuple[tuple, tuple]] = []
    for loop in (floor, ceiling, window, door):
        for i in range(len(loop)):
            edges.append((loop[i], loop[(i + 1) % len(loop)]))
    for i in range(4):  # vertical wall posts
        edges.append((floor[i], ceiling[i]))

    canvas = RasterCanvas(width, height, (255, 255, 255))
    for start, end in edges:
        p_start = project_point(start, camera)
        p_end = project_point(end, camera)
        if p_start is not None and p_end is not None:
            canvas.draw_line(p_start, p_end, (0, 0, 0), thickness=3)
    return canvas.to_png()


def generate_from_reference(api_key: str, image_png: bytes) -> str:
    image_b64 = base64.b64encode(image_png).decode("ascii")
    body = {
        "model": "wan2.7-image-pro",
        "input": {
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"image": f"data:image/png;base64,{image_b64}"},
                        {"text": PROMPT},
                    ],
                }
            ]
        },
        "parameters": {"size": "1280*1280", "n": 1},
    }
    response = httpx.post(
        ENDPOINT,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json=body,
        timeout=300,
    )
    print("wan2.7-image 参考图 status:", response.status_code)
    payload = response.json()
    if response.status_code >= 400:
        raise SystemExit(f"调用失败: {payload}")
    for item in payload["output"]["choices"][0]["message"]["content"]:
        if isinstance(item, dict) and item.get("image"):
            return item["image"]
    raise SystemExit(f"响应里没有图片 URL: {payload}")


def main() -> None:
    api_key = os.environ.get("DASHSCOPE_API_KEY")
    if not api_key:
        raise SystemExit("请先 export DASHSCOPE_API_KEY=sk-xxx")
    os.makedirs(OUT_DIR, exist_ok=True)

    wireframe = build_room_wireframe()
    control_path = os.path.join(OUT_DIR, "control_wireframe.png")
    with open(control_path, "wb") as handle:
        handle.write(wireframe)
    print(f"控制图已存: {control_path} —— 先看这张线框是否像个透视房间")

    image_url = generate_from_reference(api_key, wireframe)
    image_bytes = httpx.get(image_url, timeout=120).content
    out_path = os.path.join(OUT_DIR, "output_reference.png")
    with open(out_path, "wb") as handle:
        handle.write(image_bytes)
    print(f"出图已存: {out_path}")
    print("\n现在人眼判断 output_reference.png：(1) 是否忠实于线框结构  (2) 是否好看")


if __name__ == "__main__":
    main()
