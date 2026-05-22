# 任务 O16: 结构约束提示词增强实施计划

状态: 已完成

## 任务目标

在 O7 控制图和 O15 真实出图评估的基础上，将户型空间模型摘要转成可读的结构约束句，随 `AiRenderRequest` 传递给真实 AI 渲染适配器，并在评估报告中记录约束内容，为后续提示词调优和有/无约束对比提供依据。

## 涉及文件或模块

- `apps/api/app/integrations/ai_render/base.py`
- `apps/api/app/integrations/ai_render/openai_images.py`
- `apps/api/app/integrations/ai_render/token_plan_images.py`
- `apps/api/app/domains/rendering/control_maps.py`
- `apps/api/app/domains/rendering/pipeline.py`
- `apps/api/app/domains/rendering/live_evaluation.py`
- `apps/api/scripts/evaluate_real_render_outputs.py`
- `apps/api/tests/domains/test_control_maps.py`
- `apps/api/tests/workers/test_mock_render_pipeline.py`
- `apps/api/tests/integrations/test_openai_image_render.py`
- `apps/api/tests/integrations/test_token_plan_image_render.py`
- `apps/api/tests/domains/test_render_live_evaluation.py`
- `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`

## 开发步骤

- [x] 新增任务级计划，并在 MVP 主计划和后 MVP 优化总计划中关联 O16。
- [x] 先补充失败测试，覆盖空间模型约束生成、pipeline 传参、adapter prompt 拼接和评估报告记录约束。
- [x] 扩展 `AiRenderRequest`，增加内部 `layout_constraints` 字段。
- [x] 新增 `LayoutConstraintBuilder`，从 `SpatialModel` 提取房间、墙体、门窗和结构构件摘要。
- [x] pipeline 在准备控制图时同步生成每个场景的结构约束，并传给 renderer。
- [x] OpenAI Images 和 Token Plan adapter 将结构约束写入 prompt。
- [x] 评估脚本和报告记录本次请求使用的结构约束，支持后续对比。
- [x] 执行验证并同步任务状态。

## 验证方式

- `uv run pytest tests/domains/test_control_maps.py tests/workers/test_mock_render_pipeline.py tests/integrations/test_openai_image_render.py tests/integrations/test_token_plan_image_render.py tests/domains/test_render_live_evaluation.py -v`
- `uv run ruff check app/integrations/ai_render/base.py app/integrations/ai_render/openai_images.py app/integrations/ai_render/token_plan_images.py app/domains/rendering/control_maps.py app/domains/rendering/pipeline.py app/domains/rendering/live_evaluation.py scripts/evaluate_real_render_outputs.py tests/domains/test_control_maps.py tests/workers/test_mock_render_pipeline.py tests/integrations/test_openai_image_render.py tests/integrations/test_token_plan_image_render.py tests/domains/test_render_live_evaluation.py`
- `uv run python -m py_compile scripts/evaluate_real_render_outputs.py`
- `git diff --check`

## 可能影响的上下游模块

- 上游依赖 O7 的 `SpatialModelBuilder` 解析结果和 O8 的真实渲染 adapter。
- 下游影响真实 AI 图片 prompt 内容，但不修改外部 API 契约、数据库结构或 OpenAPI 生成产物。
- Mock adapter 可继续忽略新增字段，避免影响现有本地演示。

## 风险与边界

- 本任务只增强文本提示词和报告记录，不保证供应商一定严格遵守户型结构。
- Token Plan 当前仍按文本方式接收控制约束，本任务不引入新的供应商多模态图片上传协议。
- 约束句必须保持简短、稳定、可测试，避免把完整 mesh 原文塞进 prompt。

## 验证结果（2026-05-20）

- `uv run pytest tests/domains/test_control_maps.py tests/workers/test_mock_render_pipeline.py tests/integrations/test_openai_image_render.py tests/integrations/test_token_plan_image_render.py tests/domains/test_render_live_evaluation.py -v`: 通过，`32 passed`。
- `uv run ruff check app/integrations/ai_render/base.py app/integrations/ai_render/openai_images.py app/integrations/ai_render/token_plan_images.py app/domains/rendering/control_maps.py app/domains/rendering/pipeline.py app/domains/rendering/live_evaluation.py scripts/evaluate_real_render_outputs.py tests/domains/test_control_maps.py tests/workers/test_mock_render_pipeline.py tests/integrations/test_openai_image_render.py tests/integrations/test_token_plan_image_render.py tests/domains/test_render_live_evaluation.py`: 通过。
- `uv run python -m py_compile scripts/evaluate_real_render_outputs.py`: 通过。
- `uv run python scripts/evaluate_real_render_outputs.py --max-cases 1`: 通过，生成 `1` 张带结构约束的真实效果图，自动检查 `1` 通过、`0` 失败，`layout_constraint_count=4`。
- `git diff --check`: 通过。

真实评估产出:

- 输出目录: `/private/var/folders/ht/0ybd35dj41nb6pj9q0mfvkqm0000gn/T/wangjia-sh-o15-render-eval-ncf2yz5a`
- Markdown 报告: `/private/var/folders/ht/0ybd35dj41nb6pj9q0mfvkqm0000gn/T/wangjia-sh-o15-render-eval-ncf2yz5a/report.md`
- 样本: `living-room-modern-minimal.png`，`image/png`，`1024x1024`，`1227979` bytes，provider request id `2509a011-ffa8-4069-a990-27edb783cf51`。

人工抽查结论:

- 本次真实图无明显文字、水印或人物。
- 图中出现梁、柱和门窗等固定结构，和新增约束句方向一致。
- 仍需后续任务继续做“控制图真实多模态输入”或更严格的结构一致性评分，本任务只完成文本约束增强。
