# AI-RENDER-500 C9：恢复固定评测集与盲评契约冻结实施计划

状态: 已完成（2026-07-27；固定输入集、盲评标签契约、双评分/仲裁流程与验证均已冻结，未执行真实供应商调用）

任务编号：AI-RENDER-500 C9

上位计划：[AI-RENDER-500 阶段 C 针对性重试、局部修复与候选裁决实施计划](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md#c9固定评测准入与生产切换决定)

前置任务级实施计划：[AI-RENDER-500 C9 Pilot Execute 准入评测准备实施计划](2026-07-27-task-ai-render-500-c9-pilot-execute-preparation-implementation-plan.md)

## 目标

冻结阶段 C 真实 execute 固定集的输入集合、恢复盲评标签契约与双评分员/仲裁流程。固定集必须复用阶段 B 的脱敏 fixture、内容 hash、calibration/holdout 隔离与独立 generation 输出分母；盲评不得暴露候选的 A/B/A2 动作身份。本任务不接入 pipeline candidate-first，不执行真实付费调用，也不改变阶段 C `EXTEND` 准入结论。

## 涉及文件和模块

- `apps/api/eval/schemas/stage-c-recovery-evaluation-v1.json`：固定集与盲评绑定的 JSON Schema。
- `apps/api/eval/manifests/stage-c-recovery-execute-v1.json`：基于阶段 B fixture 的冻结输入集。
- `apps/api/eval/annotations/stage-c-recovery-human-annotation-v1.example.json`：不含内部主键的双评分员与仲裁示例。
- `apps/api/eval/annotations/README.md`：阶段 C 盲评与揭盲流程。
- `apps/api/tests/eval/test_stage_c_recovery_evaluation.py`：schema、fixture hash、split 隔离、样本分母和盲评身份隔离测试。

## 开发步骤

- [x] 定义恢复固定评测集 schema：输入 fixture、场景 hash、split、独立 generation 输出数、覆盖问题组和盲评绑定均必须显式可校验。
- [x] 从阶段 B `quality-v2` 脱敏 fixture 选择覆盖全部空间类型、校准/holdout 的冻结输入集；不得保留 `PLACEHOLDER_*` hash 或将同一户型族拆到两个 split。
- [x] 定义阶段 C 双评分员/仲裁标签：分别记录候选可交付性、目标问题改善、保护区漂移和最终选择；候选动作映射只允许放在 git-ignore 的揭盲表。
- [x] 更新标注 runbook，明确 run 产物、双盲、仲裁、独立 generation 分母、calibration 冻结后才可读 holdout 的纪律。
- [x] 运行新增测试、相关评测脚本测试和 Ruff；更新本计划与上位 C9 状态。

## 验证方式

```sh
cd apps/api && uv run pytest tests/eval/test_stage_c_recovery_evaluation.py tests/scripts/test_run_stage_c_recovery_eval.py tests/scripts/test_q3_annotation.py
cd apps/api && uv run ruff check eval tests/eval/test_stage_c_recovery_evaluation.py
```

## 上下游影响

- 上游依赖阶段 B `quality-v2` 已冻结的 fixture、SceneSpec hash 和户型族 split。
- 下游为 candidate-first execute 接线、真实 fixed-set run、盲评、统计与阶段 C 准入记录。
- 不兼容或未冻结的标签、空缺评分和泄漏的候选动作身份均不得形成 `GO` 证据。
