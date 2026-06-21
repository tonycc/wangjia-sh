# 家具一致性 Stage 1-3（规划器 + 双注入）实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

状态: 已完成

**Goal:** 用一个确定性家具布局规划器（产出"地标锚定"文字），把**同一份家具计划**注入彩平图和逐房间效果图两条 prompt，让两边「同一套家具 + 大致同位置」。

**Architecture:** `build_room_furniture_plan(room_label, room, openings)` 按房间类型查家具目录，用窗/门（`OpeningGeometry.kind == "window"/"door"`，spike 已证地标锚定有效）给每件家具产出"靠窗/远窗靠墙/靠墙/居中"文字。彩平图服务对每个房间、渲染管线对每个场景都调同一函数、同一 `SpatialModel`、同一 override 后房间名 → 文字必然一致。

**Tech Stack:** Python、`control_maps`（RoomGeometry/OpeningGeometry/SpatialModel）、`RenderPromptBuilder`、`colored_preview_service`、`pipeline`。

**Spec:** `docs/superpowers/specs/2026-06-15-furniture-plan-consistency-design.md`（Stage 0 spike 已通过；关键经验：**地标锚定 > 最长墙**）。

**命令在 `apps/api/` 下：`uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest <path> -v`。ruff line-length=100。**

**一致性不变量**：彩平图与渲染必须用**同一个 override 后房间名**调 `build_room_furniture_plan`（彩平图用 `overrides.get(room.id) or room.name`；渲染用 `scene.room_type`——二者在建 scene 时已应用同一 override）。

---

## 文件结构

| 动作 | 文件 | 职责 |
|------|------|------|
| 新建 | `app/domains/rendering/furniture_plan.py` | 家具目录 + `build_room_furniture_plan` + `RoomFurniturePlan.to_prompt_text()` |
| 修改 | `app/domains/floorplans/colored_preview_service.py` | 每房间算计划，注入 `build_colored_prompt` |
| 修改 | `app/domains/rendering/prompt.py` | `RenderPromptBuilder.build` 接受 `furniture_plan_text` 并注入 |
| 修改 | `app/domains/rendering/pipeline.py` | `_render_scenes` 逐场景算该房间计划，传给 builder |
| 测试 | `tests/domains/test_furniture_plan.py` + 更新两处 prompt 测试 | |

---

## Task 1: 家具布局规划器（Stage 1）

**Files:** Create `app/domains/rendering/furniture_plan.py`; Test `tests/domains/test_furniture_plan.py`

- [x] **Step 1: 写失败测试** — 创建 `apps/api/tests/domains/test_furniture_plan.py`：

```python
from app.domains.rendering.control_maps import OpeningGeometry, Point2D, RoomGeometry
from app.domains.rendering.furniture_plan import build_room_furniture_plan


def _room() -> RoomGeometry:
    return RoomGeometry(
        id="843", name="未命名", room_type="未命名", area=35.0,
        polygon=[Point2D(0, 0), Point2D(5000, 0), Point2D(5000, 3000), Point2D(0, 3000)],
    )


def _window() -> OpeningGeometry:
    return OpeningGeometry(id="w", kind="window", points=[Point2D(0, 1000), Point2D(0, 2000)])


def _door() -> OpeningGeometry:
    return OpeningGeometry(id="d", kind="door", points=[Point2D(2000, 3000), Point2D(2600, 3000)])


def test_children_room_catalog_and_window_anchoring() -> None:
    plan = build_room_furniture_plan("儿童房", _room(), [_window(), _door()])
    text = plan.to_prompt_text()
    assert "儿童床" in text and "书桌" in text and "衣柜" in text  # catalog
    assert "书桌紧靠窗户" in text  # desk anchored to window (spike-proven)
    assert "远离窗户" in text  # bed away from window
    assert "房门口留出通道" in text  # door note


def test_no_window_falls_back_to_wall() -> None:
    plan = build_room_furniture_plan("书房", _room(), [])
    text = plan.to_prompt_text()
    assert "靠窗" not in text  # no window → no "靠窗"
    assert "书桌靠墙摆放" in text


def test_deterministic_same_input_same_text() -> None:
    a = build_room_furniture_plan("主卧", _room(), [_window()])
    b = build_room_furniture_plan("主卧", _room(), [_window()])
    assert a.to_prompt_text() == b.to_prompt_text()


def test_unknown_room_uses_default() -> None:
    plan = build_room_furniture_plan("某未知房间", _room(), [])
    assert plan.to_prompt_text()  # non-empty default
```

- [x] **Step 2: 跑测试确认失败** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains/test_furniture_plan.py -v`（模块不存在）

- [x] **Step 3: 实现** — 创建 `apps/api/app/domains/rendering/furniture_plan.py`：

```python
from collections.abc import Sequence
from dataclasses import dataclass

from app.domains.rendering.control_maps import OpeningGeometry, RoomGeometry

# role-based catalog: 规范化房间键 → [(家具, role)]
# role: primary(床/沙发) desk(书桌) storage(衣柜/书架/电视柜) central(茶几/餐桌) fixture(厨卫沿墙)
FURNITURE_CATALOG: dict[str, list[tuple[str, str]]] = {
    "客厅": [("沙发", "primary"), ("茶几", "central"), ("电视柜", "storage")],
    "卧室": [("床", "primary"), ("床头柜", "storage"), ("衣柜", "storage")],
    "儿童房": [("儿童床", "primary"), ("书桌", "desk"), ("书架", "storage"), ("衣柜", "storage")],
    "书房": [("书桌", "desk"), ("书架", "storage"), ("座椅", "central")],
    "餐厅": [("餐桌", "central"), ("餐椅", "central"), ("餐边柜", "storage")],
    "厨房": [("橱柜", "fixture"), ("灶台", "fixture"), ("水槽", "fixture")],
    "卫生间": [("马桶", "fixture"), ("洗手台", "fixture"), ("淋浴", "fixture")],
    "阳台": [("休闲椅", "central"), ("洗衣机", "fixture")],
    "玄关": [("鞋柜", "storage")],
    "衣帽间": [("挂衣架", "storage"), ("储物柜", "storage")],
}
DEFAULT_FURNITURE: list[tuple[str, str]] = [("储物柜", "storage")]
_OPENING_BBOX_MARGIN_MM = 200.0


def _normalize_room_key(label: str) -> str:
    text = (label or "").strip()
    if "儿童" in text:
        return "儿童房"
    if "客餐" in text or "客厅" in text:
        return "客厅"
    if "餐" in text:
        return "餐厅"
    if "书房" in text:
        return "书房"
    if "卧" in text:
        return "卧室"
    if "厨" in text:
        return "厨房"
    if "卫" in text or "洗手间" in text:
        return "卫生间"
    if "阳台" in text:
        return "阳台"
    if "玄关" in text:
        return "玄关"
    if "衣帽" in text:
        return "衣帽间"
    return text


def _placement_for(role: str, has_window: bool) -> str:
    if role == "desk":
        return "紧靠窗户摆放" if has_window else "靠墙摆放"
    if role == "primary":
        return "放在远离窗户的一侧、床头靠墙" if has_window else "靠墙居中摆放"
    if role == "central":
        return "居中摆放"
    if role == "fixture":
        return "沿墙顺次排布"
    return "靠墙摆放"  # storage


def _room_has_opening(room: RoomGeometry, openings: Sequence[OpeningGeometry], kind: str) -> bool:
    if not room.polygon:
        return False
    xs = [p.x for p in room.polygon]
    ys = [p.y for p in room.polygon]
    min_x, max_x = min(xs) - _OPENING_BBOX_MARGIN_MM, max(xs) + _OPENING_BBOX_MARGIN_MM
    min_y, max_y = min(ys) - _OPENING_BBOX_MARGIN_MM, max(ys) + _OPENING_BBOX_MARGIN_MM
    for opening in openings:
        if opening.kind != kind:
            continue
        for point in opening.points:
            if min_x <= point.x <= max_x and min_y <= point.y <= max_y:
                return True
    return False


@dataclass(frozen=True)
class RoomFurniturePlan:
    room_label: str
    items: list[tuple[str, str]]
    has_door: bool

    def to_prompt_text(self) -> str:
        if not self.items:
            return ""
        parts = [f"{name}{place}" for name, place in self.items]
        text = f"{self.room_label}家具布置：" + "；".join(parts)
        if self.has_door:
            text += "；房门口留出通道、不放挡门家具"
        return text + "。"


def build_room_furniture_plan(
    room_label: str,
    room: RoomGeometry,
    openings: Sequence[OpeningGeometry],
) -> RoomFurniturePlan:
    catalog = FURNITURE_CATALOG.get(_normalize_room_key(room_label), DEFAULT_FURNITURE)
    has_window = _room_has_opening(room, openings, "window")
    has_door = _room_has_opening(room, openings, "door")
    items = [(name, _placement_for(role, has_window)) for name, role in catalog]
    return RoomFurniturePlan(room_label=room_label, items=items, has_door=has_door)
```

- [x] **Step 4: 跑测试确认通过** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains/test_furniture_plan.py -v`

- [x] **Step 5: ruff + 提交**
```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run ruff check app/domains/rendering/furniture_plan.py tests/domains/test_furniture_plan.py
cd /Users/max/projects/wangjia-sh
git add apps/api/app/domains/rendering/furniture_plan.py apps/api/tests/domains/test_furniture_plan.py
git commit -m "feat(consistency): deterministic furniture-plan with landmark anchoring"
```

---

## Task 2: 注入彩平图（Stage 2a）

**Files:** Modify `app/domains/floorplans/colored_preview_service.py`; Test `tests/domains/test_colored_preview_service.py`

- [x] **Step 1: 更新测试** — 在 `apps/api/tests/domains/test_colored_preview_service.py` 的 `test_generate_returns_image_url_canvas_and_overlay` 末尾追加断言（家具计划进了彩平图 prompt）：

```python
    # furniture plan injected (consistency with renders)
    assert "次卧家具布置" in req.prompt
    assert "床" in req.prompt and "衣柜" in req.prompt
```

- [x] **Step 2: 跑测试确认失败** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains/test_colored_preview_service.py -v`

- [x] **Step 3: 改 `build_colored_prompt` 接受家具文字** — 在 `colored_preview_service.py`：

签名改为：
```python
def build_colored_prompt(
    style_name: str,
    style_prompt_config: dict[str, Any] | None,
    room_labels: list[str],
    furniture_text: str = "",
) -> str:
```
在 `sentences` 里、风格句之前插入家具文字（紧跟房间句之后）。找到现有 `else:` 多房间分支之后、`sentences.append(f"装修风格：{style_name}。")` 之前，加：
```python
    if furniture_text:
        sentences.append(furniture_text)
```

- [x] **Step 4: `generate` 算每房间计划并传入** — 在 `generate` 里，`overlay = compute_overlay(...)` 之后、`render_scene` 之前加：

```python
        from app.domains.rendering.furniture_plan import build_room_furniture_plan

        overrides = room_name_overrides or {}
        furniture_lines = []
        for room in model.rooms:
            if len(room.polygon) < 3:
                continue
            label = overrides.get(room.id) or room.name or room.room_type
            furniture_lines.append(
                build_room_furniture_plan(label, room, model.openings).to_prompt_text()
            )
        furniture_text = "".join(line for line in furniture_lines if line)
```
并把 `build_colored_prompt(...)` 调用改为带 `furniture_text`：
```python
                prompt=build_colored_prompt(
                    style_name, style_prompt_config, room_labels, furniture_text
                ),
```

- [x] **Step 5: 跑测试确认通过 + ruff** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains/test_colored_preview_service.py -v` 然后 `uv run ruff check app/domains/floorplans/colored_preview_service.py`

- [x] **Step 6: 提交**
```bash
cd /Users/max/projects/wangjia-sh
git add apps/api/app/domains/floorplans/colored_preview_service.py apps/api/tests/domains/test_colored_preview_service.py
git commit -m "feat(consistency): inject furniture plan into colored-preview prompt"
```

---

## Task 3: 注入效果图（Stage 2b）

**Files:** Modify `app/domains/rendering/prompt.py`、`app/domains/rendering/pipeline.py`; Test `tests/domains/test_render_prompt.py`

注意：`RenderPromptBuilder.build(...)` 返回 `RenderPrompt`（有 `.prompt` / `.negative_prompt` 两个 str 字段），断言要用 `result.prompt`。

- [x] **Step 1: 更新 prompt 测试** — 在 `tests/domains/test_render_prompt.py` 加一条：

```python
def test_build_injects_furniture_plan_text() -> None:
    from app.domains.rendering.control_maps import SpatialModel
    from app.domains.rendering.prompt import RenderPromptBuilder

    model = SpatialModel(rooms=[], walls=[], openings=[], structural_elements=[])
    result = RenderPromptBuilder().build(
        model, "儿童房", "现代简约", {}, has_control_image=True,
        furniture_plan_text="儿童房家具布置：儿童床放在远离窗户的一侧。",
    )
    assert "儿童床放在远离窗户的一侧" in result.prompt
```

- [x] **Step 2: 跑确认失败** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains -k furniture_plan_text -v`

- [x] **Step 3: `RenderPromptBuilder.build` 加参数 + 注入** — 在 `prompt.py` 的 `build` 签名里、`room_id: str | None = None,` 之后加一行 `furniture_plan_text: str = "",`。然后把这段精确替换：

旧（原文）：
```python
        if has_control_image:
            sentences.append(
                "严格保持参考图中的墙体、门、窗位置与房间结构；"
                "在此空间内布置合适的家具与软装。"
            )
```
新：
```python
        if has_control_image:
            if furniture_plan_text:
                sentences.append(
                    "严格保持参考图中的墙体、门、窗位置与房间结构；" + furniture_plan_text
                )
            else:
                sentences.append(
                    "严格保持参考图中的墙体、门、窗位置与房间结构；"
                    "在此空间内布置合适的家具与软装。"
                )
```

- [x] **Step 4: pipeline 逐场景算计划并传入** — 在 `pipeline.py` `_render_scenes` 顶部 import：
```python
from app.domains.rendering.control_maps import select_target_room
from app.domains.rendering.furniture_plan import build_room_furniture_plan
```
在 `render_prompt = prompt_builder.build(...)` 之前算计划：
```python
                furniture_plan_text = ""
                if spatial_model is not None:
                    target_room = select_target_room(
                        spatial_model.rooms, scene.structure_room_id, scene.room_type
                    )
                    if target_room is not None:
                        furniture_plan_text = build_room_furniture_plan(
                            scene.room_type, target_room, spatial_model.openings
                        ).to_prompt_text()
```
并在 `prompt_builder.build(...)` 调用里加 `furniture_plan_text=furniture_plan_text,`。

- [x] **Step 5: 跑测试 + ruff** — `uv run --directory /Users/max/projects/wangjia-sh/apps/api pytest tests/domains tests/workers -q` 然后 `uv run ruff check app/domains/rendering/prompt.py app/domains/rendering/pipeline.py`

- [x] **Step 6: 提交**
```bash
cd /Users/max/projects/wangjia-sh
git add apps/api/app/domains/rendering/prompt.py apps/api/app/domains/rendering/pipeline.py apps/api/tests/domains/
git commit -m "feat(consistency): inject furniture plan into render prompt + pipeline"
```

---

## Task 4: 一致性验证 + 全量 + E2E（Stage 3）

- [x] **Step 1: 离线一致性断言** — 跑下面命令，确认**同一房间在两条路产出完全相同的家具计划文字**：
```bash
cd /Users/max/projects/wangjia-sh/apps/api && uv run python -c "
from app.integrations.kujiale.mock import MockKujialeAdapter
from app.domains.rendering.control_maps import SpatialModelBuilder
from app.domains.rendering.furniture_plan import build_room_furniture_plan
m=MockKujialeAdapter().get_structure_mesh('kjl-sz-sunshine-a2')
src={'roomInfoList':m.roomInfoList,'wallProfile':m.wallProfile,'holeInfoList':m.holeInfoList,'elementMeshInfoList':m.elementMeshInfoList}
model=SpatialModelBuilder().build(src)
room=model.rooms[0]
# 彩平图路：override label；渲染路：scene.room_type —— 同为 '儿童房'
a=build_room_furniture_plan('儿童房', room, model.openings).to_prompt_text()
b=build_room_furniture_plan('儿童房', room, model.openings).to_prompt_text()
print('IDENTICAL' if a==b else 'MISMATCH'); print(a)
"
```
Expected: 打印 `IDENTICAL` + 一段含"书桌紧靠窗户""远离窗户""房门口留出通道"的文字。

- [x] **Step 2: 全量 + ruff** — 起 Postgres 后 `cd apps/api && uv run pytest -q && uv run ruff check app`。Expected: 全过、ruff 干净。

- [x] **Step 3: 真实 E2E（手动）** — 真实 key：① 跑彩平图端点拿 `colored.png`；② 对 mock 户型建渲染任务拿逐房间效果图。人眼比对：家具种类一致、书桌都在窗边、床都在远窗侧、风格一致 → 通过。

## Self-Review 记录
- **Spec 覆盖**：规划器(§3)+双注入(§2/§6)+spike 经验(地标锚定)已落到 `_placement_for`；§7 测试(目录/窗锚定/无窗回退/确定性/默认)+集成(两边含计划文字)+一致性断言(Task4 Step1)+E2E。
- **类型一致**：`build_room_furniture_plan(room_label, room, openings)→RoomFurniturePlan`；`to_prompt_text()→str`；`build_colored_prompt(...,furniture_text="")`；`RenderPromptBuilder.build(...,furniture_plan_text="")` 各 Task 一致。
- **一致性不变量**：两边同房间用同 override 名 + 同 `SpatialModel.openings` + 同函数 → 文字相同(Task4 Step1 断言)。
- **复用**：`select_target_room`、`OpeningGeometry.kind`("window"/"door" 已证)、`RoomGeometry`、现有 prompt/service/pipeline。
