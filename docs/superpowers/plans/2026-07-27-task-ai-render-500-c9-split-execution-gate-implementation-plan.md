# AI-RENDER-500 C9：Calibration/Holdout 执行分层门禁实施计划

状态: 已完成（2026-07-27；已提交 `c7536e6`）

任务编号：AI-RENDER-500 C9

上位计划：[AI-RENDER-500 阶段 C 针对性重试、局部修复与候选裁决实施计划](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md#c9固定评测准入与生产切换决定)

前置任务级实施计划：[AI-RENDER-500 C9 Execute 固定集 Runner 与盲评包实施计划](2026-07-27-task-ai-render-500-c9-execute-runner-blind-package-implementation-plan.md)

## 目标

将阶段 C fixed-set runner 改为显式 split 执行：先只运行 calibration 输出，完成双盲评测、仲裁和配置冻结后，才能由新 run 标签单次执行 holdout。拒绝一次性跨 split 跑完 54 输出，避免提前消耗 holdout 或把 calibration 调参泄漏到正式样本。本任务不执行真实供应商调用、不产生阶段 C 准入结论。

## 涉及文件和模块

- `apps/api/scripts/run_stage_c_execute_fixed_set.py`：新增必填 `--split`、按 split 选择 fixture/输出和 split 专属产物元数据。
- `apps/api/tests/scripts/test_run_stage_c_execute_fixed_set.py`：覆盖 calibration/holdout 数量、缺少 split 与跨 split 执行门禁。
- `apps/api/eval/annotations/README.md`：更新 calibration 先行、holdout 后行的实际命令与 run 目录口径。
- `docs/superpowers/plans/2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md`：关联本任务计划与真实执行顺序。

## 开发步骤

- [x] 保留 manifest 的 18 fixture/54 总输出校验，并按声明的 split 选择独立 generation 输出。
- [x] 将 runner 的 split 改为必填参数，只允许 `calibration` 或 `holdout`，拒绝全量跨 split 执行。
- [x] 在 bindings、盲评包和 reveal map 中写入当前 split，并让输出数量与该 split 的冻结样本严格相等。
- [x] 补充 split 门禁与数量测试，运行定向 pytest、Ruff 和 OpenAPI 漂移检查。
- [x] 提交本任务范围改动（`c7536e6`）。

## 验证方式

```sh
cd apps/api && uv run pytest tests/scripts/test_run_stage_c_execute_fixed_set.py tests/eval/test_stage_c_recovery_evaluation.py
cd apps/api && uv run ruff check scripts/run_stage_c_execute_fixed_set.py tests/scripts/test_run_stage_c_execute_fixed_set.py
npm run check:openapi-drift
```

验证结果（2026-07-27）：定向 pytest `16 passed`，目标 Ruff 检查通过，OpenAPI 漂移检查通过。

## 上下游影响

- 上游固定 manifest 仍是完整的 18 fixture/54 输出，split 选择不改变样本、fixture 或 hash。
- 下游真实执行顺序固定为 calibration 双盲/仲裁/冻结，再 holdout 单次执行和最终统计。
- 本任务不修改生产 recovery 默认模式、模型配置、价格快照或阶段 C `EXTEND` 结论。
