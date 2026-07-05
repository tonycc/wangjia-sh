# 任务级实施计划：OPT1-4 控制图纵横比跟随输出尺寸

- 日期：2026-07-06
- 状态：已完成（2026-07-06）——全量 733 tests passed + ruff 干净
- 所属计划：[AI 渲染链路优化阶段一](2026-07-04-ai-render-optimization-stage1-plan.md)
- 对应问题：优化方案 §2 问题 #4（控制图固定 1280×1280 方图，输出尺寸可配非方形，纵横比不一致导致几何变形）

## 现状事实（已核对代码）

- `render_room_wireframe(width=1280, height=1280)` 已参数化，pipeline 调用时不传尺寸（pipeline.py:104）；投影用 `camera.width/height` 推导纵横比，非方形画布天然正确。
- `image_size` 在 `AiModelConfig.parameters_json`：openai 形如 `"1024x1024"`（factory.py:54），ali 默认 `"2K"`（factory.py:47）且适配器把 `x` 换成 `*`——命名档位解析不出比例，须回退方图。
- pipeline 拿不到 AiModelConfig，只拿到已构建的适配器；两个真实适配器都有 `self.size` 属性（同源于 image_size 配置），worker 已有 `getattr(renderer, "close", None)` 鸭子类型惯例（tasks.py:127）——取 size 沿用同一惯例，Fake 适配器无 size → 回退方图，测试零破坏。

## 设计定案

- `integrations/ai_render/base.py`（纯模块，无依赖）新增：
  - `parse_image_size(value) -> (w, h) | None`：解析 `"1024x1024"`/`"1280*720"`（容忍空格、大小写、`×`），命名档位/非法值/非正数返回 None；
  - `control_canvas_for_image_size(value, long_edge=1280) -> (w, h)`：按解析比例长边定 1280，None 回退 (1280, 1280)。
- `RenderPipeline.__init__` 加 `control_image_size: tuple[int, int] | None = None`，场景循环把宽高传给 `render_room_wireframe`（None 时沿用 1280 方图默认）。
- `workers/tasks.py._run_render_job_pipeline`：`control_canvas_for_image_size(getattr(renderer, "size", None))` 传入 pipeline。

## 涉及文件

- `app/integrations/ai_render/base.py`、`app/domains/rendering/pipeline.py`、`app/workers/tasks.py`
- 测试：新增 `tests/integrations/test_ai_render_base.py`；`tests/workers/test_render_pipeline.py` 增补画布断言

## 开发步骤

- [x] 1. base.py 两个纯函数 + 单测（x/*/×/空格/命名档位/非法/零值；1536x1024→1280×853、竖图、回退）。
- [x] 2. pipeline 接参数并透传宽高；worker 接线（getattr 惯例，注释说明 Fake 回退）。
- [x] 3. 测试：pipeline 传 (1280, 853) 时存储的 control-maps PNG IHDR 断言为 1280×853（worker 回退行为由 getattr+默认值覆盖，未单列用例——FakeAiRenderAdapter 无 size 属性时走方图与现状一致）。
- [x] 4. 全量验证（733 passed + ruff 干净）+ 更新阶段一计划状态。

## 验证方式

```sh
cd apps/api && uv run pytest tests/integrations/test_ai_render_base.py tests/workers/test_render_pipeline.py tests/domains/test_perspective.py -q
cd apps/api && uv run pytest -q && uv run ruff check .
```

## 评审维度自检（依 2026-07-05 评审维度清单）

- 维度 4（外部调用）：不改适配器请求，仅读取其 size 配置源；命名档位（"2K"）明确回退方图不猜。✓
- 维度 6（评测体系）：控制图与产出图纵横比一致是"比例忠实"指标的前提，本任务消除口径偏差源。✓
- 维度 9（一致性）：与阶段一 OPT1-4 条目、方案 §2 #4 修复方向一致；helper 放 base.py（纯模块）而非 factory，避免 pipeline 引入 secret_crypto 依赖链，偏离已记录。✓
- 其余维度：不涉计费/schema/并发/API 契约/留存。N/A
