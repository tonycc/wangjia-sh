# AI-RENDER-500 C9：Calibration 失败归因与 Holdout 门禁实施计划

状态: 已完成

任务编号：AI-RENDER-500 C9

上位计划：[AI-RENDER-500 阶段 C 针对性重试、局部修复与候选裁决实施计划](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md#c9固定评测准入与生产切换决定)

前置任务级实施计划：[AI-RENDER-500 C9 Calibration 揭盲评分实施计划](2026-07-27-task-ai-render-500-c9-calibration-reveal-scoring-implementation-plan.md)

## 目标

对 `stage-c-calibration-v1` 的 24 个全局重生成负样本、15 个误接受和 12 个误失败形成
逐输出、脱敏、可复算的根因报告，区分 Q3 false positive、Q3 false negative、deterministic
质量闸、候选裁决和 evidence unknown。与此同时修复 fixed-set runner 的 holdout 准入缺口：
holdout 必须在供应商调用前校验独立的 calibration freeze 文件、双人批准、冻结 summary
hash、manifest hash 和配置 hash；当前 `EXTEND` summary 不得生成 freeze 或进入 holdout。

本任务不根据负样本直接放宽 Q3、不修改 Prompt/模型/阈值、不运行新 calibration 或 holdout。
质量策略修正必须以逐例归因结果另立任务，并在新版本 calibration 中重新验证。

## 涉及文件和模块

- `apps/api/scripts/stage_c_recovery_audit.py`：人工终值、reveal、质量报告和系统选择的逐例归因
  纯逻辑。
- `apps/api/scripts/audit_stage_c_recovery_calibration.py`：从数据库导出脱敏 Q0–Q3/恢复决策
  证据并生成 audit JSON。
- `apps/api/eval/schemas/stage-c-recovery-calibration-audit-v1.json`：逐例归因报告契约。
- `apps/api/eval/schemas/stage-c-recovery-calibration-freeze-v1.json`：允许 holdout 的独立双人
  批准与配置冻结契约。
- `apps/api/scripts/run_stage_c_execute_fixed_set.py`：holdout 前置 freeze fail-closed 门禁。
- `apps/api/tests/scripts/test_stage_c_recovery_audit.py`：归因、脱敏、身份漂移和 schema 测试。
- `apps/api/tests/scripts/test_run_stage_c_execute_fixed_set.py`：缺失/损坏/EXTEND/单人批准/
  manifest 漂移门禁测试。
- `apps/api/eval/annotations/README.md`：归因与 holdout freeze 操作边界。
- `apps/api/runs/stage-c/stage-c-calibration-v1/calibration-audit.json`：git-ignore 的真实逐例报告。
- C9 上位计划、准入记录和本任务计划：同步真实结论与下一步。

## 开发步骤

- [x] 将 annotation、reveal、bindings 和数据库 candidate/report/decision 严格配对；输出仅保留
  case/output/panel alias、action、质量决策、issue code 和人工标签。
- [x] 冻结并统计 `q3_false_positive_selected`、`q3_false_negative_primary`、
  `false_failure_primary_available`、`global_regeneration_no_human_benefit`、
  `deterministic_human_disagreement` 和 `human_unknown` 根因。
- [x] 生成 schema 合法且不含 scene/asset/attempt/report/decision ID、URL、对象路径、Prompt
  或供应商 request 的真实 audit。
- [x] 冻结 calibration freeze schema；要求 `READY_FOR_HOLDOUT`、summary/annotation/reveal/
  manifest hash、完整配置 hash 集合、两个不同批准 alias 和批准时间。
- [x] fixed-set runner 在 `split=holdout` 时必须显式传入 freeze 文件并在输出目录、数据库和
  供应商调用前完成校验；calibration 不接受该参数。
- [x] 运行定向 pytest、Ruff、schema、脱敏和 OpenAPI 漂移检查。
- [x] 更新 C9 准入记录和计划并提交；真实 audit 保持 git-ignore，当前状态继续 `EXTEND`。

## 验证方式

```sh
cd apps/api
uv run pytest tests/scripts/test_stage_c_recovery_audit.py \
  tests/scripts/test_run_stage_c_execute_fixed_set.py \
  tests/scripts/test_stage_c_recovery_scoring.py
uv run ruff check scripts/stage_c_recovery_audit.py \
  scripts/audit_stage_c_recovery_calibration.py \
  scripts/run_stage_c_execute_fixed_set.py \
  tests/scripts/test_stage_c_recovery_audit.py \
  tests/scripts/test_run_stage_c_execute_fixed_set.py
npm run check:openapi-drift
```

## 上下游影响

- 上游是冻结的 calibration summary、annotation、reveal、bindings 和不可变数据库证据。
- 下游是 Q3/重生成/候选裁决修正任务、新版本 calibration、受控故障重放和配置冻结。
- Freeze 文件只能在新 calibration 已满足门槛后由后续工具生成；当前
  `calibration_verdict=EXTEND` 不允许手写绕过。
- 本任务仅封堵 holdout 误运行并固化根因证据，不改变生产模式或任何供应商配置。

## 实施结果

- 真实 audit 共 39 个输出，SHA-256=
  `9f5528a3172faf537024bbe80f3742545b1c7ac0bf076387ef8ff043bf875a8d`。
- 根因计数：`q3_false_negative_primary=22`、
  `q3_false_positive_selected=15`、`false_failure_primary_available=12`、
  `global_regeneration_no_human_benefit=24`、`human_unknown=30`、
  `system_selection_mismatch=28`；未观察到 `deterministic_human_disagreement`。
- fixed-set runner 只允许 `stage-c-recovery-calibration-summary-v2` 的
  `READY_FOR_HOLDOUT` 结果配合双人批准 freeze 进入 holdout；当前 v1 `EXTEND` summary
  无法通过。静态输入门禁先于输出目录、数据库和供应商调用，当前租户 renderer/recovery
  hash 在任何供应商调用前复核。
- 归因结论要求另立质量策略修正任务并运行新 calibration；本任务未修改 Prompt、模型、
  threshold、Q3 hard gate 或生产配置，也未运行 holdout。

## 验证结果

- `uv run pytest ... tests/eval`：`115 passed`。
- 定向 `uv run ruff check ...`：通过。
- 真实 audit schema 与敏感字段扫描：通过。
- `npm run check:openapi-drift`：通过。
- `git diff --check`：通过。
