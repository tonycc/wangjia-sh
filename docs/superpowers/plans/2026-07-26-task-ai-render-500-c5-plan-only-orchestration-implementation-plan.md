# AI-RENDER-500 C5：plan_only 恢复编排实施计划

状态: 已完成（2026-07-26）

父任务：[AI-RENDER-500 阶段 C 实施计划](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md)

详细设计：[阶段 C：针对性重试、局部修复与候选裁决设计](../specs/2026-07-26-ai-render-stage-c-retry-local-repair-design.md) §5.3、§8

## 目标

在真实阶段 B 质量报告之后自动生成恢复决策和预计成本，但不调用额外模型。

## 交付

- [x] `app/domains/rendering/recovery_orchestrator.py`：`run_plan_only_recovery`——读取 job 冻结的 `recovery` 策略，仅 `plan_only` 模式产出决策；加载该资产全部 deterministic + semantic 报告，提取稳定 issue code / 对象定位 / Q3 状态（含 `unknown_reason`、`quality_vlm_error_code`），经 `plan_recovery` 生成 `RecoveryDecisionV1`，由 `RecoveryDecisionService` 幂等持久化并写 provenance。
- [x] 质量 worker 接入：`quality_tasks._run_plan_only_recovery_safe` 在 Q3 shadow 结算后调用，与 Q3 同一条失败隔离纪律（任何异常只记日志、绝不向上传播、绝不改交付态）。
- [x] 模式门禁：`off` / `execute` / 快照损坏 / 报告未就绪（乱序缺失）均不产出决策。
- [x] 幂等：重复触发对同一决策输入命中唯一键，不产生重复决策行。

## 铁律（钉死）

- plan_only 不创建 generation/repair attempt，不调用供应商（付费调用数恒为 0）。
- 不改变 selected、场景状态或配额。
- 决策事实全部来自已落库报告的稳定 issue code / 对象定位 / Q3 状态，绝不解析自由文本。

## 测试（tests/domains/rendering/test_recovery_orchestrator.py，6 项）

- [x] `off` / `execute` 模式不产出决策。
- [x] plan_only 干净资产产出 `ACCEPT_PRIMARY` 决策，且 attempt 数、selected、scene 状态不变。
- [x] 重复触发幂等（同一决策行，无重复）。
- [x] Q3 UNKNOWN → `DEFER`，reason_code 含 `q3_unknown`。
- [x] 报告缺失（乱序）→ 不产出决策。

## 验证记录

- C5 测试：`6 passed`。
- 质量 worker 集成回归（plan_only 接入点）：`tests/workers/test_quality_tasks.py 34 passed`，B1/Q3 无回归。
- `uv run ruff check app tests`：通过。
