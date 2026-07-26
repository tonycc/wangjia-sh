# Task B2.7：Q3 准入评审与退出实施计划

> 上位任务：[AI-RENDER-400 阶段 B2 Q3 结构语义质量实施计划](2026-07-26-task-ai-render-400-q3-semantic-quality-implementation-plan.md)
> 状态：已完成（2026-07-26，pilot `EXTEND` 决策）

## 目标

基于已完成的 `q3-pilot-30-v1` 真实 shadow 结果，形成不夸大证据的 B2 准入记录。当前
30 输出 pilot 不具备人工双评分、校准和正式 holdout 条件，因此本任务只能生成 `EXTEND`，
不得形成 `GO`、`NO_GO` 或改变线上 hard gate。

## 涉及模块

- `apps/api/runs/q3/pilot-real-20260726/summary.json`：git-ignore 的真实运行汇总证据。
- `apps/api/scripts/score_q3_shadow_pilot.py`：工程运行指标口径。
- `docs/superpowers/plans/2026-07-26-ai-render-400-q3-pilot-admission-record.md`：脱敏准入记录与 `EXTEND` 决策。
- `docs/superpowers/plans/2026-07-26-task-ai-render-400-q3-semantic-quality-implementation-plan.md`：B2.7 状态和退出记录。
- `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`：MVP 主计划状态。

## 实施步骤

- [x] 核验 30 个 selected 资产各自锚定独立且成功的 generation attempt，排除 quality 重试重复计数。
- [x] 从真实 shadow summary 提取分子、分母、单侧 95% Wilson 区间、时延和成本，写入脱敏准入记录。
- [x] 按上位设计门槛判断是否具备 `GO` 条件；缺少人工真值或正式 holdout 时强制 `EXTEND`。
- [x] 验证准入记录不建议开启 hard gate，并同步上位计划状态。

## 验证方式

```sh
cd apps/api
uv run python scripts/score_q3_shadow_pilot.py \
  --predictions runs/q3/pilot-real-20260726/predictions.jsonl \
  --attempts runs/q3/pilot-real-20260726/attempts.jsonl \
  --out runs/q3/pilot-real-20260726/summary.json
uv run pytest tests/scripts/test_score_q3_shadow_pilot.py tests/scripts/test_q3_eval.py -q
uv run ruff check scripts/q3_eval.py scripts/score_q3_shadow_pilot.py tests/scripts
```

已执行：重新由 30 条脱敏 prediction/attempt JSONL 生成 `summary.json`，并运行
`12 passed` 的 shadow scorer/Q3 evaluator 测试与上述 Ruff 检查；`git diff --check` 全绿。
此前本轮已完成 fake 与真实 shadow smoke，以及受影响的 `181 passed` 回归；本任务未新增
数据库结构，因此不需要 migration。

## 边界

- 本轮不可用 30 输出替代设计规定的 ≥100 case、双评分员、仲裁、calibration 与冻结后的 holdout。
- `UNKNOWN`、严格 JSON 有效率和技术成功率是工程事实，不得伪装成结构字段的 P/R/F1。
- B2.7 自动产生的结论只用于确定下一步工作，任何硬门、用户可见失败或状态机变更均需后续单独确认。
- 本任务只完成 pilot 决策记录；AI-RENDER-400 仍待正式人工标注、calibration 和 holdout，不得据此标记整体任务完成。
