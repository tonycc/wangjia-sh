# AI-RENDER-500 C9：Pilot Execute 准入评测准备实施计划

状态: 已完成（2026-07-27；execute 固定集跑批前的 runner 与 Q3 补偿持久化已验证，未执行真实付费调用）

任务编号：AI-RENDER-500 C9

上位计划：[AI-RENDER-500 阶段 C 针对性重试、局部修复与候选裁决实施计划](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md#c9固定评测准入与生产切换决定)

## 目标

完成阶段 C 固定评测 runner 的 execute 准入准备：修复 Q3 `response_invalid` 补偿重试的报告持久化冲突，支持 pilot 按 `plan_only`/`execute` 覆盖恢复模式，并为新增分支补齐可重复的自动化测试。本任务不执行真实付费 execute 跑批、不产生正式准入结论，也不切换生产恢复模式。

## 涉及文件和模块

- `apps/api/app/domains/rendering/quality_service.py`：Q3 占位报告与补偿成功报告的幂等替换。
- `apps/api/scripts/run_q3_shadow_pilot.py`：隔离 tenant、恢复模式覆盖、execute 候选回收。
- `apps/api/tests/domains/rendering/test_quality_persistence.py`：报告替换的持久化测试。
- `apps/api/tests/scripts/test_run_q3_shadow_pilot.py`：pilot 新分支测试。
- `docs/superpowers/plans/2026-07-26-ai-render-500-stage-c-admission-record.md`：记录已完成的 plan_only 真实流量证据并更新 B2 前置口径。

## 开发步骤

- [x] 为 Q3 `UNKNOWN` 占位被成功补偿报告替换添加持久化测试，并保持其他冲突拒绝语义。
- [x] 为 pilot 隔离 tenant 创建、恢复模式覆盖、execute 候选资产回收和 `--no-isolate` 路径补充不调用真实供应商的测试。
- [x] 对照已提交 B2 `GO` 状态修正阶段 C 准入记录中的前置口径；保留阶段 C `EXTEND`，不得提前声明 execute 准入通过。
- [x] 运行受影响 pytest、Ruff、OpenAPI 漂移检查和后端全量 pytest。
- [x] 更新本计划和上位 C9 状态，提交本任务范围内的代码、测试与文档。

## 验证方式

```sh
cd apps/api && uv run pytest tests/domains/rendering/test_quality_persistence.py tests/scripts/test_run_q3_shadow_pilot.py tests/workers/test_quality_tasks.py
cd apps/api && uv run ruff check app/domains/rendering/quality_service.py scripts/run_q3_shadow_pilot.py tests/domains/rendering/test_quality_persistence.py tests/scripts/test_run_q3_shadow_pilot.py
npm run check:openapi-drift
cd apps/api && uv run pytest -q
```

## 上下游影响

- 上游依赖 B2 已提交的 `GO` 状态和阶段 C 的冻结模型、价格、质量配置。
- 下游为阶段 C execute 固定集跑批、人工盲评与正式准入记录；阶段 D D4-D7 继续等待阶段 C `GO`。
- runner 只允许在明确传入 `--execute` 时写入 pilot 数据；本任务的自动化测试不得调用真实供应商或修改生产 tenant 的恢复模式。
