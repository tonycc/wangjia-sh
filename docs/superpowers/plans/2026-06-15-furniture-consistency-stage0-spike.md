# 家具一致性 Stage 0（共享家具文字 spike）实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 验证「同一段家具布局文字，分别注入彩平图生成和透视效果图生成，能否让两张图看起来是同一个房间(同套家具、床靠同一面墙)」——这是方案一的硬门槛。

**Architecture:** 一次性脚本：取 mock 户型 → 建 SpatialModel → 用现成的彩平图线稿 + 透视线框作各自控制图 → 两个 prompt 里塞**同一段手写家具文字** → 各自喂 wan2.7-image → 人眼比对两张输出。

**Tech Stack:** Python、`colored_preview.render_floorplan_lineart`、`perspective.render_room_wireframe`、`WanxiangImageRenderAdapter`、`MockKujialeAdapter`、阿里云 DashScope。

**Spec:** `docs/superpowers/specs/2026-06-15-furniture-plan-consistency-design.md`

**命令在 `apps/api/` 下执行。ruff line-length=100。**

---

## 重要：本计划只覆盖 Stage 0（spike + 人工门槛）

spike 是经验性硬门槛:通过(同文字 → 同房间感)才值得建规划器 + 接两条管线。**Stage 1-3 的详细计划在 spike 通过后另写。**

## 文件结构

| 动作 | 文件 | 职责 |
|------|------|------|
| 新建 | `scripts/furniture_consistency_spike.py` | 取 mock 户型 → 同一段家具文字注入彩平图与效果图两次生成 → 存输出 |

---

## Task 1: 家具一致性 spike 脚本 + 人工门槛（探索性，非 TDD）

**Files:** Create `scripts/furniture_consistency_spike.py`

**说明**：这是 **spike(探索)任务**，验证靠人眼判断,不是自动断言。脚本对 mock 单间(儿童房)用**同一段手写家具文字**分别生成彩平图(俯视)和效果图(透视),看两张是否一致。该手写文字正是 Stage 1 规划器将自动产出的东西。

- [ ] **Step 1: 写 spike 脚本** — 创建 `scripts/furniture_consistency_spike.py`：

```python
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
# 手写的「家具布局文字」——Stage 1 的规划器将自动生成这种文字
FURNITURE_TEXT = (
    "家具布置：儿童床靠最长的墙；书桌靠窗摆放；书架与衣柜靠墙；入口处留出通道、不放挡门家具。"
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
```

- [ ] **Step 2: 本地验证两张控制图能生成(不调 API)**

Run:
```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run python -c "import sys; sys.path.insert(0,'../../scripts'); import furniture_consistency_spike as s; m=s.build_model(); from app.domains.floorplans.colored_preview import render_floorplan_lineart; from app.domains.rendering.perspective import render_room_wireframe; la,_=render_floorplan_lineart(m,1280); wf=render_room_wireframe(m,'儿童房',room_id='843'); print('lineart',len(la),'wireframe',len(wf or b''))"
```
Expected: 打印两个正字节数(lineart 和 wireframe 都非空)。若 wireframe 为 0,说明房间没选中,停下排查。

- [ ] **Step 3: ruff + 提交脚本**
```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check ../../scripts/furniture_consistency_spike.py
cd /Users/max/projects/wangjia-sh
git add scripts/furniture_consistency_spike.py
git commit -m "feat(consistency): add furniture-plan Stage 0 spike script"
```

- [ ] **Step 4:【人工门槛】用真实 key 跑 spike 并判断**

> 需真实 DashScope key(北京区、图像模型),由人执行：
```bash
cd /Users/max/projects/wangjia-sh/apps/api
DASHSCOPE_API_KEY=sk-你的key uv run python ../../scripts/furniture_consistency_spike.py
```
打开 `/tmp/furniture_spike/colored.png` 与 `render.png`,判断：
- [ ] 两张**家具种类一致**(都有儿童床、书桌、书架、衣柜)。
- [ ] **主家具(床)靠同一面墙**、大位置对应。
- [ ] 两张**风格一致**、都像该房间。

**门槛决策：**
- ✅ 满足(看得出是同一房间) → spike 通过,进入 **Stage 1-3 计划编写**(规划器 + 注入两边管线)。
- ⚠️ 家具种类一致但位置乱 → 调家具文字的"靠墙"措辞强度,或在文字里写更显式的方位;记录再决定。
- ❌ 同文字仍各摆各的、明显两个房间 → 回报,升级**方案三(把家具画进线稿/线框做几何约束)**,另写 spec。

---

## 门槛之后

spike 通过后写 **Stage 1-3 实现计划**(对应 spec §4)：
1. `furniture_plan.py`：家具目录 + `build_room_furniture_plan(room, openings)` + `to_prompt_text()`(单测)。
2. 注入彩平图(`colored_preview_service` 每房间)与效果图(`RenderPromptBuilder`/`pipeline` 逐房间)。
3. 端到端：mock 户型生成彩平图 + 效果图,人眼比对一致性。

## Self-Review 记录
- **Spec 覆盖**：本计划覆盖 spec §4 Stage 0(spike);Stage 1-3 明确延后,符合 spec「spike 硬门槛」。
- **无占位符**：脚本完整可跑;Task 是探索性 spike(已声明),门槛决策三分支明确。
- **复用**：`render_floorplan_lineart`(彩平图线稿)、`render_room_wireframe`(透视线框)、`WanxiangImageRenderAdapter`、`MockKujialeAdapter`——均本会话已用过、已验证。
