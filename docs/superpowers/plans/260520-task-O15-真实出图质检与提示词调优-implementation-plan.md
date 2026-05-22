# 任务 O15: 真实出图质检与提示词调优实施计划

状态: 已完成

## 任务目标

在 O14 已验证真实 AI 渲染端到端链路可跑通的基础上，新增一个显式手动执行的真实出图评估脚本，用于小批量生成真实效果图、保存本地图片和评估报告，并给出人工质检清单，为后续提示词调优提供可复盘依据。

## 涉及文件或模块

- `apps/api/app/domains/rendering/live_evaluation.py`
- `apps/api/scripts/evaluate_real_render_outputs.py`
- `apps/api/tests/domains/test_render_live_evaluation.py`
- `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
- `docs/superpowers/plans/260520-task-O15-真实出图质检与提示词调优-implementation-plan.md`

## 开发步骤

- [x] 新增任务级计划，并在 MVP 主计划和后 MVP 优化总计划中关联 O15。
- [x] 先补充评估报告生成逻辑的单元测试，覆盖自动检查、报告 JSON 和人工质检 Markdown。
- [x] 实现真实出图评估报告辅助模块。
- [x] 新增 `scripts/evaluate_real_render_outputs.py` 手动脚本，复用当前 LLM/图片生成配置生成小批量真实效果图。
- [x] 执行真实出图评估脚本，记录输出图片、报告路径和自动检查结果。
- [x] 同步更新 O15 任务状态、验证结果和后续建议。

## 验证方式

- `uv run pytest tests/domains/test_render_live_evaluation.py -v`
- `uv run ruff check app/domains/rendering/live_evaluation.py scripts/evaluate_real_render_outputs.py tests/domains/test_render_live_evaluation.py`
- `uv run python -m py_compile scripts/evaluate_real_render_outputs.py`
- `uv run python scripts/evaluate_real_render_outputs.py --max-cases 2`
- `git diff --check`

## 可能影响的上下游模块

- 上游依赖 O8/O14 已配置的真实 AI 渲染适配器和 `.env` 中的 LLM 图片生成配置。
- 下游为提示词调优、人工质检、真实渲染效果回归对比提供输入。
- 本任务不修改 API 契约、数据库结构、前端或 OpenAPI 生成产物。

## 风险与边界

- 真实评估脚本会调用外部图片生成供应商，必须手动显式执行，不纳入普通测试和 CI。
- 报告只记录供应商请求 ID、图片路径、尺寸和自动检查结果，不输出或保存任何 API key。
- 本任务只建立质检和调优入口，不承诺一次性解决所有风格稳定性问题。

## 验证结果（2026-05-20）

- `uv run pytest tests/domains/test_render_live_evaluation.py -v`: 通过，`2 passed`。
- `uv run ruff check app/domains/rendering/live_evaluation.py scripts/evaluate_real_render_outputs.py tests/domains/test_render_live_evaluation.py`: 通过。
- `uv run python -m py_compile scripts/evaluate_real_render_outputs.py`: 通过。
- `uv run python scripts/evaluate_real_render_outputs.py --max-cases 2`: 通过，生成 `2` 张真实效果图，自动检查 `2` 通过、`0` 失败。
- `git diff --check`: 通过。

真实评估产出:

- 输出目录: `/private/var/folders/ht/0ybd35dj41nb6pj9q0mfvkqm0000gn/T/wangjia-sh-o15-render-eval-20qjpdz2`
- JSON 报告: `/private/var/folders/ht/0ybd35dj41nb6pj9q0mfvkqm0000gn/T/wangjia-sh-o15-render-eval-20qjpdz2/report.json`
- Markdown 报告: `/private/var/folders/ht/0ybd35dj41nb6pj9q0mfvkqm0000gn/T/wangjia-sh-o15-render-eval-20qjpdz2/report.md`
- `living-room-modern-minimal.png`: `image/png`，`1024x1024`，`1246192` bytes，provider request id `e37921fe-299a-4b8b-b673-ba3484eecc54`。
- `master-bedroom-warm-wood.png`: `image/png`，`1024x1024`，`1330470` bytes，provider request id `be952828-c12b-4a4c-86b8-bb195861293e`。

人工抽查结论:

- 两张图均为可识别的室内空间，无明显文字、水印或人物。
- `living-room-modern-minimal` 基本符合现代简约观感，但仍是通用客厅视角，后续需要继续强化户型约束。
- `master-bedroom-warm-wood` 木质材质和暖色调明显，符合 `warm_wood` 方向，可作为下一轮提示词对比基线。
