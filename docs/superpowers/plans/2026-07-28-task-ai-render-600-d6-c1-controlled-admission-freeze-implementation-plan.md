# AI-RENDER-600 D6-C1：受控准入口径冻结实施计划

状态: 已完成（2026-07-28；零供应商调用，下一项 D6-C C2 批次冻结与授权）

任务编号：AI-RENDER-600 D6-C1

上位计划：[D6-C 公开生产质量准入实施计划](2026-07-28-task-ai-render-600-d6-c-production-quality-admission-implementation-plan.md)

## 1. 目标与边界

按“尽快完整演练新 AI 链、降低图片和人工成本”的已确认目标，冻结
`controlled_manual_review` 发布层级：仅专用范围、每个输出必须人工复核、禁止向普通用户
自动交付。现有 18 case/54 输出只用于受控链路与 holdout 决策，不声称满足上位 98%/99%
公开生产门槛。

本任务只补齐付费前口径和工具，不运行 calibration/holdout，不调用万相、Qwen 或其他
供应商，不生成图片，不取得或推定新的外发授权。线上运行模式继续保持 `off/plan_only`；
人工复核工作流仍沿用专用内部演练边界，不在本任务新增数据库表、API 或用户端入口。

## 2. 冻结决策

- 发布层级：`controlled_manual_review`。
- 自动用户交付：关闭；人工复核覆盖率要求 100%。
- 样本边界：18 case/54 输出，calibration 39、holdout 15；仅形成受控试运行证据。
- 公开生产 98%/99%：保留为未满足的上位门槛，不降级、不宣称通过。
- calibration P95：不高于 180 秒。
- 已完整计费输出的平均成本：不高于 0.50 元/输出。
- 批次成本停止线：calibration 15 元、holdout 6 元；该数值只是上限，不构成付费授权。
- 人工可交付率点估计：不低于 90%；人工无结果率不高于 10%。
- 未知人工标签、未知成本、意外重复付费调用、selected provenance 缺失均必须为 0。
- 11 个必需问题组必须全部覆盖；至少有 1 个局部修复候选，其可交付率与目标问题改善率
  均为 100%、保护区漂移率 0%。
- 全局重生成继续禁用；没有正收益证据时不得进入受控策略。

## 3. 实施步骤

- [x] 新增版本化受控准入 profile 与 JSON schema，冻结发布层级、样本边界、阈值、动作和
  费用停止线。
- [x] 扩展纯评分逻辑：保留 v1 历史输出，新增 profile 驱动的
  `stage-c-recovery-calibration-summary-v2` 与 `READY_FOR_HOLDOUT/EXTEND/NO_GO`
  判定。
- [x] 扩展正式评分 CLI，要求显式传入 profile 及其预期 SHA-256 后才输出 v2。
- [x] 新增 summary-v2 schema 和测试，证明旧 calibration 在新 profile 下仍为
  `EXTEND`，不得误放行 holdout。
- [x] 新增双人 calibration freeze 工具：只接受 v2 `READY_FOR_HOLDOUT`、冻结输入 hash、
  renderer snapshot/config hash、两个不同 approver 和 UTC 时间，拒绝覆盖与 hash 漂移。
- [x] 运行定向测试、Ruff、schema 校验、OpenAPI drift、旧链扫描和 `git diff --check`。
- [x] 同步 D6-C/阶段 D/MVP 主计划、清理清单、规格索引、runbook 和项目进度。

## 4. 涉及文件

- `apps/api/eval/policies/d6c-controlled-manual-review-v1.json`
- `apps/api/eval/schemas/d6c-controlled-admission-profile-v1.json`
- `apps/api/eval/schemas/stage-c-recovery-calibration-summary-v2.json`
- `apps/api/scripts/stage_c_recovery_scoring.py`
- `apps/api/scripts/score_stage_c_recovery_calibration.py`
- `apps/api/scripts/freeze_stage_c_calibration.py`
- `apps/api/tests/scripts/test_stage_c_recovery_scoring.py`
- `apps/api/tests/scripts/test_freeze_stage_c_calibration.py`
- D6-C runbook 与上位计划/进度文档

## 5. 验证方式

```sh
cd apps/api
uv run pytest tests/scripts/test_stage_c_recovery_scoring.py \
  tests/scripts/test_freeze_stage_c_calibration.py \
  tests/scripts/test_run_stage_c_execute_fixed_set.py \
  tests/scripts/test_d6c_admission_readiness.py
uv run ruff check scripts/stage_c_recovery_scoring.py \
  scripts/score_stage_c_recovery_calibration.py \
  scripts/freeze_stage_c_calibration.py \
  tests/scripts/test_stage_c_recovery_scoring.py \
  tests/scripts/test_freeze_stage_c_calibration.py
cd ../..
npm run check:openapi-drift
npm run check:ai-render-retired-paths
git diff --check
```

## 6. 完成条件

受控 profile、summary-v2 和双人 freeze 工具均为版本化、确定性、fail-closed，旧
calibration 不能被新工具误判为 `READY_FOR_HOLDOUT`；所有验证通过且文档同步后，C1 才
标记完成。完成 C1 仍不允许供应商调用，C2 必须另行冻结批次并取得新的明确授权。

## 7. 完成证据

- profile SHA-256：
  `cdcf33be03ea8560a8510ebaaed8702ea2651bab611164263124d80555dccca9`。
- 最新 readiness 报告 SHA-256：
  `099ba48a0ae810edaaf8a0bf73a5417d25e85967334bb88da8235d7574edcf4d`；结论保持
  `BLOCKED_BEFORE_PAID_RUN`。
- 定向回归：`46 passed`；Ruff、OpenAPI drift、旧链扫描（1057 tracked 文件、16 条
  allowlist）和 `git diff --check` 通过。
- 付费影响：供应商调用 0、生成图片 0、供应商费用 0 元。
