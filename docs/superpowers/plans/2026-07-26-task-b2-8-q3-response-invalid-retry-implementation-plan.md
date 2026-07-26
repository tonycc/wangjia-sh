# Task B2.8：Q3 严格响应稳定化实施计划

> 上位任务：[AI-RENDER-400 阶段 B2 Q3 结构语义质量实施计划](2026-07-26-task-ai-render-400-q3-semantic-quality-implementation-plan.md)  
> 状态：已完成（2026-07-26）

## 目标

降低 `quality_vlm_response_invalid` 的 shadow `UNKNOWN` 比例，同时不放宽
`semantic-quality-report-v1` 的严格解析契约。对供应商已经成功返回、但 JSON 无法通过
严格校验的情况，最多补发一次独立 Q3 调用；每次外部调用均须先独立提交一条
`quality_vlm` attempt，保留请求 ID、usage 和响应 hash（可得时）。

## 涉及模块

- `apps/api/app/integrations/quality_vlm/base.py`：无效响应的可审计异常类型。
- `apps/api/app/integrations/quality_vlm/openai_compatible.py`：保留无效供应商响应的安全留痕。
- `apps/api/app/workers/quality_tasks.py`：冻结 retry policy、独立 attempt 与最终收敛。
- `apps/api/app/domains/rendering/config_freeze.py`：升级 Q3 policy version。
- `apps/api/tests/integrations/quality_vlm/`、`apps/api/tests/workers/test_quality_tasks.py`：契约与回归测试。
- `docs/superpowers/plans/`：任务状态和 pilot 证据口径。

## 实施步骤

- [x] 为严格响应失败增加不含原始内容的 receipt 异常，保留 `response_hash`、请求 ID 与 usage（可得时）。
- [x] 将 Q3 policy 升级为 v2：新 job 对同一输入最多额外执行一次 `response_invalid` 重试；旧 v1 快照保持零次重试。
- [x] 保证补发调用先创建并提交新的 `quality_vlm` attempt；首次无效 attempt 标记 FAILED，成功重试保存 semantic 报告并保持 selected/场景/job 不变。
- [x] 保证二次无效或其他错误只产生最终 `UNKNOWN`，不进入无限重试，不放宽 JSON schema。
- [x] 添加 adapter/worker 回归测试，运行受影响 pytest、Ruff 与 fake shadow smoke；本次不重复发起真实 30 输出跑批，避免产生额外供应商成本。
- [x] 更新上位计划和准入记录，说明此修复不改变 `EXTEND` 或 hard gate 状态。

## 验证方式

```sh
cd apps/api
uv run pytest tests/integrations/quality_vlm tests/workers/test_quality_tasks.py -q
uv run ruff check app/integrations/quality_vlm app/workers/quality_tasks.py \
  app/domains/rendering/config_freeze.py tests/integrations/quality_vlm tests/workers/test_quality_tasks.py
uv run python scripts/run_q3_shadow_pilot.py --mode fake --execute --label fake-retry-v2
```

## 边界

- 不接受围栏、自由文本、字段缺失或未知字段；重试不是放宽契约。
- 不自动重试 timeout、限流或 5xx；它们保留既有 transient/outbox 语义。
- 不改变 selected 资产、场景/job 状态、配额、通知或用户端行为。
- retry policy 只影响新冻结的 Q3 v2 job；旧快照不会因运行时配置变化而改变。

## 验证记录

- adapter 回归覆盖无效响应 receipt；worker 回归覆盖 v2 首次无效后第二个独立 attempt 成功、
  v1 零次补发、usage/request ID/response hash 留痕与 delivery state 不变。
- fake 端到端批次 `q3-pilot-fake-retry-v2c` 完成 30/30 输出；脱敏导出与 scorer 验证
  `PASS=30`、`UNKNOWN=0`、严格 JSON 和技术成功均为 `30/30`。汇总文件位于 git-ignore 的
  `apps/api/runs/q3/pilot-fake-retry-v2c-20260726/summary.json`。
- `uv run pytest tests/integrations/quality_vlm tests/workers/test_quality_tasks.py
  tests/domains/rendering/test_quality_vlm_config.py -q`：`57 passed`（22 条既有 Pillow deprecation warnings）。
- 受影响 Ruff 与 `git diff --check` 全绿。
