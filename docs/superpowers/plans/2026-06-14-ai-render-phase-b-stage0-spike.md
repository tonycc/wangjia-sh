# Phase B Stage 0（线稿条件控制 spike）实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用一张「透视房间线框图」验证阿里线稿条件控制能否生成忠实于该结构、又好看的室内效果图——这是 Phase B 的硬门槛。

**Architecture:** 先写一个纯 Python 透视投影核心（无 numpy/Blender，复用 `control_maps.RasterCanvas` 画线），再写一次性 spike 脚本：用投影核心画一个简单房间的透视线框图，喂给阿里 wan2.7-image（参考图方式），人眼判断输出是否忠实+好看。

**Tech Stack:** Python 3.12、纯 Python 向量/矩阵数学、`control_maps.RasterCanvas`、httpx、阿里云 DashScope multimodal-generation。

**Spec:** `docs/superpowers/specs/2026-06-14-ai-render-phase-b-geometry-faithful-design.md`

**所有 pytest 命令在 `apps/api/` 下执行（`uv run pytest`）。ruff line-length=100。**

---

## 重要：本计划只覆盖 Stage 0（spike + 其投影核心）

Stage 0 是**经验性硬门槛**：spike 通过（阿里线稿出图忠实又好看）才值得建 Stage 1-3 的完整 3D 管线；而且 spike 的结果还会决定 Stage 2 适配器用哪种方式（doodle vs 参考图）。因此：

- **本计划 = Task 1（投影核心，会被 Stage 1 复用）+ Task 2（spike 脚本 + 人工门槛）。**
- **Stage 1-3（3D 拉伸/相机/管线/适配器接入）的详细计划在 spike 通过后另写**——避免在验证前就把可能作废的管线代码计划掉。

## 文件结构

| 动作 | 文件 | 职责 |
|------|------|------|
| 新建 | `apps/api/app/domains/rendering/perspective.py` | 纯 Python 透视投影核心：`Camera` + `project_point`（Stage 1 复用） |
| 新建 | `apps/api/tests/domains/test_perspective.py` | 投影不变量单测 |
| 新建 | `scripts/wanxiang_lineart_spike.py` | 一次性 spike：画线框图 + 调阿里 + 存输出（人工评判） |

---

## Task 1: 纯 Python 透视投影核心

**Files:**
- Create: `apps/api/app/domains/rendering/perspective.py`
- Test: `apps/api/tests/domains/test_perspective.py`

**说明**：用「不变量」断言（而非手算精确像素）测试投影正确性——更稳、也是几何代码的良好测试设计。

- [ ] **Step 1: 写失败测试** — 创建 `apps/api/tests/domains/test_perspective.py`：

```python
import math

from app.domains.rendering.perspective import Camera, project_point


def _camera() -> Camera:
    return Camera(
        eye=(0.0, 0.0, 0.0),
        target=(0.0, 0.0, 1.0),
        up=(0.0, 1.0, 0.0),
        fov_horizontal_rad=math.radians(60),
        width=200,
        height=200,
    )


def test_point_straight_ahead_projects_to_center() -> None:
    px, py = project_point((0.0, 0.0, 5.0), _camera())
    assert abs(px - 100) <= 1
    assert abs(py - 100) <= 1


def test_point_behind_camera_returns_none() -> None:
    assert project_point((0.0, 0.0, -5.0), _camera()) is None


def test_higher_world_point_projects_higher_in_image() -> None:
    # +y in world should map to a smaller py (closer to top of image)
    _, py_low = project_point((0.0, 0.0, 5.0), _camera())
    _, py_high = project_point((0.0, 1.0, 5.0), _camera())
    assert py_high < py_low


def test_horizontal_offsets_are_symmetric_about_center() -> None:
    px_a, _ = project_point((0.5, 0.0, 5.0), _camera())
    px_b, _ = project_point((-0.5, 0.0, 5.0), _camera())
    # equidistant from center, on opposite sides
    assert (px_a - 100) == -(px_b - 100)
    assert px_a != px_b
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains/test_perspective.py -v`
Expected: FAIL（`perspective` 模块不存在 → ImportError）

- [ ] **Step 3: 实现** — 创建 `apps/api/app/domains/rendering/perspective.py`：

```python
import math
from dataclasses import dataclass

Vec3 = tuple[float, float, float]


def _sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _normalize(a: Vec3) -> Vec3:
    length = math.sqrt(_dot(a, a))
    if length == 0.0:
        return (0.0, 0.0, 0.0)
    return (a[0] / length, a[1] / length, a[2] / length)


@dataclass(frozen=True)
class Camera:
    eye: Vec3
    target: Vec3
    up: Vec3
    fov_horizontal_rad: float
    width: int
    height: int


def project_point(point: Vec3, camera: Camera) -> tuple[int, int] | None:
    """Project a 3D world point to 2D pixel coords. None if behind the camera."""
    forward = _normalize(_sub(camera.target, camera.eye))
    right = _normalize(_cross(forward, camera.up))
    true_up = _cross(right, forward)

    d = _sub(point, camera.eye)
    xc = _dot(d, right)
    yc = _dot(d, true_up)
    zc = _dot(d, forward)
    if zc <= 1e-6:
        return None

    tan_half = math.tan(camera.fov_horizontal_rad / 2.0)
    aspect = camera.width / camera.height

    ndc_x = (xc / zc) / tan_half
    ndc_y = (yc / zc) * aspect / tan_half

    px = round((ndc_x + 1.0) / 2.0 * camera.width)
    py = round((1.0 - ndc_y) / 2.0 * camera.height)
    return px, py
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains/test_perspective.py -v`
Expected: PASS（4 passed）

- [ ] **Step 5: ruff + 提交**

```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/rendering/perspective.py tests/domains/test_perspective.py
cd /Users/max/projects/wangjia-sh
git add apps/api/app/domains/rendering/perspective.py apps/api/tests/domains/test_perspective.py
git commit -m "feat(render): add pure-python perspective projection core for Phase B"
```

---

## Task 2: Spike 脚本 + 人工门槛（探索性，非 TDD）

**Files:**
- Create: `scripts/wanxiang_lineart_spike.py`

**说明**：这是 **spike（探索）任务**，不是 TDD 实现。它的"验证"是**人眼判断出图质量**，不是自动断言。脚本用 Task 1 的投影把一个简单房间画成透视线框图，编码为 base64 喂给 wan2.7-image（参考图方式，复用我们已验证可用的 multimodal-generation 协议 + 加一张输入图）。

- [ ] **Step 1: 写 spike 脚本** — 创建 `scripts/wanxiang_lineart_spike.py`：

```python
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
```

- [ ] **Step 2: 本地跑通脚本结构（不调真实 API）**

确认脚本能画出控制图（导入/投影/RasterCanvas 正常）。临时把 `main()` 末尾的 API 调用注释掉，或运行：

Run: `cd /Users/max/projects/wangjia-sh/apps/api && uv run python -c "import sys; sys.path.insert(0,'.'); sys.path.insert(0,'../../scripts'); import wanxiang_lineart_spike as s; open('/tmp/wf.png','wb').write(s.build_room_wireframe()); print('wireframe ok')"`
Expected: 打印 `wireframe ok`，`/tmp/wf.png` 是一张能看出透视房间轮廓的线框图（打开看一眼）。

- [ ] **Step 3: ruff + 提交脚本**

```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check ../../scripts/wanxiang_lineart_spike.py
cd /Users/max/projects/wangjia-sh
git add scripts/wanxiang_lineart_spike.py
git commit -m "feat(render): add Phase B Stage 0 lineart-conditioning spike script"
```

- [ ] **Step 4:【人工门槛】用真实 key 跑 spike 并判断**

> 此步需要真实 DashScope key（北京区、能用图像模型），由人执行：

```bash
cd /Users/max/projects/wangjia-sh/apps/api
DASHSCOPE_API_KEY=sk-你的key uv run python ../../scripts/wanxiang_lineart_spike.py
```

打开 `/tmp/phase_b_spike/control_wireframe.png` 和 `output_reference.png`，判断：
- [ ] 控制线框图本身像个透视房间（若不像 → 调 `build_room_wireframe` 的相机参数再跑）。
- [ ] 出图**忠实于线框结构**：墙面走向、窗在远墙、门在右墙，大致对应。
- [ ] 出图**视觉好看**，像真实室内效果图。

**门槛决策：**
- ✅ 三项都满足 → spike 通过。记录"wan2.7-image 参考图方式可用"，进入 **Stage 1-3 计划编写**（届时适配器用参考图方式）。
- ⚠️ 参考图方式忠实度不够 → 在脚本里加一个 `generate_from_doodle()`（`wanx` 图像编辑 `function=doodle`、`is_sketch=true`），对比；以 DashScope「通用图像编辑」文档确认 doodle 端点/参数。
- ❌ 两种都不行 → **停止当前路线**，回报：阿里线稿条件控制不足以支撑"结构正确"，需回退腾讯混元 depth/lineart 或自建 SD/Flux+ControlNet（另写新 spec）。

---

## 门槛之后

spike 通过后，再写 **Phase B Stage 1-3 实现计划**，覆盖：
1. `perspective.py` 扩展：从 `SpatialModel` 拉伸目标房间为 3D + 相机 heuristic + 生成透视线框控制图（复用 Task 1 投影 + `RasterCanvas`）。
2. `wanxiang_images.py`：`control_maps` 非空时按 spike 赢家方式（参考图 / doodle）发送控制图。
3. `pipeline.py`：每场景生成透视线框图、经 `AiRenderRequest.control_maps` 传给适配器。
4. 单测 + 集成 + 真实 E2E（mock 户型 → 逐房间忠实出图 → 人工比对）。

## Self-Review 记录

- **Spec 覆盖**：本计划覆盖 spec §5（Stage 0 spike）+ §6 的投影核心基础；§6-8 的完整管线明确延后到门槛之后，符合 spec §4「spike 是硬门槛」与 §10「失败则重评」。
- **无占位符**：Task 1 代码完整可跑；Task 2 是探索性 spike（已声明），其"验证"是人工评判，门槛决策三分支明确。
- **类型一致**：`Camera`、`project_point` 在 Task 1 定义，Task 2 spike 按同签名导入使用。
