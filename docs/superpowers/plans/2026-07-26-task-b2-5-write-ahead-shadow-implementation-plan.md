# Task B2.5：Write-ahead attempt 与异步 shadow 实施计划

> 上位任务：[AI-RENDER-400 阶段 B2 Q3 结构语义质量实施计划](2026-07-26-task-ai-render-400-q3-semantic-quality-implementation-plan.md)
> 状态：已完成（2026-07-26）

## 目标

在既有 B1 quality queue 与质量报告链路上接入 Q3 shadow：每次真实 Quality VLM 外部调用先持久化 `quality_vlm` attempt，按冻结输入 hash 幂等复用，并将 Q3 报告和 provenance 关联到该 attempt。任何 Q3 结果或异常均不得改变 selected、scene/job、配额或通知。

## 涉及模块

- `apps/api/app/workers/quality_tasks.py`：在 B1 确定性报告完成后调度 Q3，处理 attempt 生命周期。
- `apps/api/app/domains/rendering/quality_service.py`：允许 Q3 以 `source_attempt_id` 持久化报告并更新 provenance。
- `apps/api/app/domains/rendering/semantic_*`、`app/integrations/quality_vlm/*`：构建冻结输入、调用适配器、转换失败为 UNKNOWN。
- `apps/api/tests/workers/test_quality_tasks.py`、相关 domain/integration 测试：覆盖 write-ahead、幂等、终态收敛、报告追溯与 shadow 不变量。

## 实施步骤

- [x] 读取 B1 quality worker、attempt 生命周期与质量报告写入边界，冻结 Q3 的 input hash 组成和幂等键。
- [x] 先补 write-ahead、重复投递、成功/超时/解析失败/worker 恢复的失败测试。
- [x] 实现 `quality_vlm` attempt 的创建、认领、终结和恢复，外部调用前提交事务。
- [x] 仅在 B1 报告完成后构造四图与 `SemanticExpectationV1`，调用独立适配器并写入 Q3 报告/provenance。
- [x] 将配置或 provider 异常保守落为 UNKNOWN；确认不触碰 selected、scene/job、配额和通知。
- [x] 执行受影响测试、全量后端 pytest、Ruff、migration 升级与差异检查；同步更新上位计划状态。

## 验收结果

- `tests/workers/test_quality_tasks.py`、相关持久化、语义契约和 Quality VLM 测试通过。
- `uv run alembic upgrade head` 成功；未新增 schema/migration。
- `uv run pytest -q` 通过；`uv run ruff check app tests scripts` 全绿。

## 验证

```sh
cd apps/api
uv run pytest tests/workers/test_quality_tasks.py -q
uv run pytest tests/domains/rendering/test_quality_persistence.py -q
uv run pytest tests/integrations/quality_vlm -q
uv run pytest -q
uv run ruff check app tests scripts
uv run alembic upgrade head
```

## 风险与边界

- `quality_vlm` 仅 shadow；失败、超时或无效 JSON 只能生成可审计 UNKNOWN，不得阻断渲染交付。
- `source_attempt_id` 必须引用既有 `RenderAttempt`，沿用 `ON DELETE RESTRICT`，不新增 attempt schema/migration。
- 依赖冻结质量模型配置；模型删除或能力不匹配必须在不调用供应商的前提下终结 attempt。
