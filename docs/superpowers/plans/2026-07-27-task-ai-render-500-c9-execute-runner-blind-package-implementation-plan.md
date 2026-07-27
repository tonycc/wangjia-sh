# AI-RENDER-500 C9：Execute 固定集 Runner 与盲评包实施计划

状态: 已完成（2026-07-27；已提交 `151a5ce`）

任务编号：AI-RENDER-500 C9

上位计划：[AI-RENDER-500 阶段 C 针对性重试、局部修复与候选裁决实施计划](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md#c9固定评测准入与生产切换决定)

前置任务级实施计划：[AI-RENDER-500 C9 恢复固定评测集与盲评契约冻结实施计划](2026-07-27-task-ai-render-500-c9-recovery-eval-freeze-implementation-plan.md)

## 目标

为冻结的 `stage-c-recovery-execute-v1` 提供可重复的 execute fixed-set runner：复用已有 candidate-first pipeline 闭环，以显式 CLI 门禁运行 54 个基础输出；在 git-ignore run 目录写入内部绑定、盲评 panel 清单和 reveal map。主候选直接通过时只生成一个真实候选，盲评契约因此允许每个输出有 1--3 个 panel，绝不伪造第二候选。该 runner 仅准备真实评测，不在本任务中调用真实供应商、不生成正式阶段 C 准入结论。

## 涉及文件和模块

- `apps/api/scripts/run_q3_shadow_pilot.py`：抽取共享 fixture 物化与执行能力，保持既有 Q3 30 输出行为。
- `apps/api/scripts/run_stage_c_execute_fixed_set.py`：阶段 C execute 固定集 CLI、严格门禁与盲评包写入。
- `apps/api/tests/scripts/test_run_q3_shadow_pilot.py`：共享 manifest 解析回归。
- `apps/api/tests/scripts/test_run_stage_c_execute_fixed_set.py`：54 输出、显式 execute 门禁、candidate panel/reveal 身份隔离与不调用真实供应商测试。
- `apps/api/eval/schemas/stage-c-recovery-human-annotation-v1.json`：允许单候选通过输出的 1--3 个真实 panel。
- `apps/api/eval/annotations/README.md`：补充实际 runner 产物与盲评包文件口径。

## 开发步骤

- [x] 将现有 pilot 的 fixture 读取与单 case 执行抽成可复用内部接口，继续锁定 Q3 manifest 必须是 30 输出。
- [x] 新建 Stage C runner，只接受 `stage-c-recovery-evaluation-v1`、18 fixture/54 基础输出、每输出 1--3 个真实 panel 和显式 `--execute --mode real --recovery-mode execute`。
- [x] 为每个基础输出写内部 binding；按随机 blind panel 标识生成不含动作/资产 ID 的评测清单，并把 panel 到 candidate/动作/资产的映射单独写入 reveal map。
- [x] 对缺失 candidate、超出 panel 上限、错误 manifest、缺少显式 execute 或不满足 mode/recovery 门禁 fail-closed。
- [x] 运行定向 pytest、Ruff 和 OpenAPI 漂移检查，并更新计划状态。
- [x] 提交本任务范围改动（`151a5ce`）。

## 验证方式

```sh
cd apps/api && uv run pytest tests/scripts/test_run_q3_shadow_pilot.py tests/scripts/test_run_stage_c_execute_fixed_set.py
cd apps/api && uv run ruff check scripts/run_q3_shadow_pilot.py scripts/run_stage_c_execute_fixed_set.py tests/scripts/test_run_q3_shadow_pilot.py tests/scripts/test_run_stage_c_execute_fixed_set.py
npm run check:openapi-drift
```

验证结果（2026-07-27）：定向 pytest `28 passed`，目标 Ruff 检查通过，OpenAPI 漂移检查通过。

## 上下游影响

- 上游依赖 `stage-c-recovery-execute-v1` 的 fixture/hash/split 和现有 pipeline candidate-first 闭环。
- 下游为真实 execute calibration、双盲人工标注、holdout、统计与阶段 C `GO/EXTEND/NO-GO`。
- 本任务不改变生产默认模式、现有 Q3 shadow pilot、费用策略或准入结论；真实调用必须由操作者显式触发。
