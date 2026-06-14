# 户型彩平图 Stage 0（无文字彩平图 spike）实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 验证"俯视线稿 → 无文字彩色带家具平面图"这条路——把一张多房间俯视线稿喂 wan2.7-image，看能否生成忠实于线稿房间分隔、好看像彩平图、且不带文字的图。这是彩平图功能的硬门槛。

**Architecture:** 一次性脚本：用 `control_maps.RasterCanvas` 手绘一张简单多房间俯视线稿（1280×1280），复用已合并的 `WanxiangImageRenderAdapter`（把线稿作 base64 参考图 + 无文字彩平图 prompt），人眼判断输出。

**Tech Stack:** Python、`control_maps.RasterCanvas`、`WanxiangImageRenderAdapter`、阿里云 DashScope。

**Spec:** `docs/superpowers/specs/2026-06-14-floorplan-colored-preview-design.md`

**命令在 `apps/api/` 下执行。ruff line-length=100。**

---

## 重要：本计划只覆盖 Stage 0（spike + 人工门槛）

spike 是经验性硬门槛：通过（俯视彩平图忠实+好看+无文字）才值得建后端线稿/overlay/端点/小程序。**Stage 1-3 的详细计划在 spike 通过后另写。**

## 文件结构

| 动作 | 文件 | 职责 |
|------|------|------|
| 新建 | `scripts/floorplan_colored_spike.py` | 手绘多房间俯视线稿 + 调 wan（无文字彩平图）+ 存输出 |

---

## Task 1: 彩平图 spike 脚本 + 人工门槛（探索性，非 TDD）

**Files:** Create `scripts/floorplan_colored_spike.py`

**说明**：这是 **spike（探索）任务**，验证靠人眼判断出图质量，不是自动断言。脚本用 `RasterCanvas` 画一张简单的多房间俯视线稿（矩形房间 + 门洞缺口），复用 `WanxiangImageRenderAdapter` 把线稿作参考图、配"无文字彩平图" prompt 出图。

- [ ] **Step 1: 写 spike 脚本** — 创建 `scripts/floorplan_colored_spike.py`：

```python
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
        canvas.draw_polyline([(x1, y1), (x2, y1), (x2, y2), (x1, y2)], black, thickness=4, closed=True)

    # outer wall
    rect(140, 160, 1140, 1120)
    # vertical split (left rooms | right area) at x=620
    canvas.draw_line((620, 160), (620, 720), black, thickness=4)
    # horizontal split (top | bottom) at y=620 on the left
    canvas.draw_line((140, 620), (620, 620), black, thickness=4)
    # right-side split: 客厅(bottom) / 厨房(top) at y=520
    canvas.draw_line((620, 520), (1140, 520), black, thickness=4)
    # door gaps: redraw small white segments over walls to suggest doorways
    for (x1, y1, x2, y2) in [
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
```

- [ ] **Step 2: 本地验证线稿能画出来（不调 API）**

Run: `cd /Users/max/projects/wangjia-sh/apps/api && uv run python -c "import sys; sys.path.insert(0,'../../scripts'); import floorplan_colored_spike as s; png=s.build_floorplan_lineart(); open('/tmp/fp_lineart.png','wb').write(png); print('lineart bytes:', len(png))"`
Expected: 打印正的字节数；`/tmp/fp_lineart.png` 是一张能看出多房间分隔的俯视线稿（打开看一眼）。

- [ ] **Step 3: ruff + 提交脚本**

```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check ../../scripts/floorplan_colored_spike.py
cd /Users/max/projects/wangjia-sh
git add scripts/floorplan_colored_spike.py
git commit -m "feat(floorplan): add colored-floorplan Stage 0 spike script"
```

- [ ] **Step 4:【人工门槛】用真实 key 跑 spike 并判断**

> 需真实 DashScope key（北京区、图像模型），由人执行：

```bash
cd /Users/max/projects/wangjia-sh/apps/api
DASHSCOPE_API_KEY=sk-你的key uv run python ../../scripts/floorplan_colored_spike.py
```

打开 `/tmp/floorplan_spike/lineart.png` 与 `colored.png`，判断：
- [ ] 出图的**房间分隔/墙体**与线稿大致对应（不是另画一个户型）。
- [ ] 出图**好看、像彩平图**（每个房间有家具+材质、俯视）。
- [ ] 出图**没有文字/数字/标注**（prompt 已禁止）。

**门槛决策：**
- ✅ 三项满足 → spike 通过，进入 **Stage 1-3 计划编写**（后端线稿+overlay+端点+小程序）。
- ⚠️ 忠实度不够（AI 改了房间分隔）→ 调线稿画法/prompt 强度，或考虑 ControlNet 强约束；记录现象再决定。
- ⚠️ 还带文字 → 调 prompt（强化"无文字"），或后续靠裁剪/再生成。
- ❌ 整体不行 → 回报，重评彩平图方案（可能换确定性家具图块法/方案一）。

---

## 门槛之后

spike 通过后写 **Stage 1-3 实现计划**：
1. 后端俯视线稿渲染（复用 `control_maps` + 固定画布 `CanvasTransform`）。
2. overlay 元数据计算（房间质心+面积+指北针，同一像素空间）。
3. 生成端点（`floorplans/router.py`，输入 plan/structure → `{image_url, canvas, overlay}`）。
4. 小程序 `floorplan-confirm` 美化预览（按钮 + 显示 + 叠加标注，矢量布局保留）。

## Self-Review 记录
- **Spec 覆盖**：本计划覆盖 spec §6 Stage 0（spike）；Stage 1-3 明确延后，符合 spec「spike 硬门槛」。
- **无占位符**：脚本完整可跑；Task 是探索性 spike（已声明），门槛决策三分支明确。
- **复用**：`RasterCanvas`（画线稿）、`WanxiangImageRenderAdapter`（参考图+无文字 prompt，已在 main）。
