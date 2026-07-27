# AI-RENDER-500 C9：真实 Calibration Fixed-Set 执行计划

状态: 已完成（2026-07-27；代码修复 `cef8973`，运行记录 `58c3a3f`）

任务编号：AI-RENDER-500 C9

上位计划：[AI-RENDER-500 阶段 C 针对性重试、局部修复与候选裁决实施计划](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md#c9固定评测准入与生产切换决定)

前置任务级实施计划：[AI-RENDER-500 C9 Calibration/Holdout 执行分层门禁实施计划](2026-07-27-task-ai-render-500-c9-split-execution-gate-implementation-plan.md)

## 目标

对冻结评测租户执行阶段 C calibration split 的 39 个真实基础 generation 输出，允许 candidate-first pipeline 按冻结策略触发真实 repair/A2；生成内部 bindings、匿名盲评图片/清单和受限 reveal map。本任务只完成 calibration 运行与证据完整性检查，不读取 reveal map、不运行 holdout、不填写人工标签、不形成阶段 C最终 `GO/EXTEND/NO-GO`。

## 涉及文件和模块

- `apps/api/scripts/run_stage_c_execute_fixed_set.py`：执行 calibration split。
- `apps/api/scripts/run_q3_shadow_pilot.py`：execute 下复用 pipeline 已落质量报告，续跑 FAILED candidate 时不重复供应商调用。
- `apps/api/tests/scripts/test_run_q3_shadow_pilot.py`：覆盖 execute 质量去重与 FAILED candidate 幂等续跑。
- `apps/api/runs/stage-c/stage-c-calibration-v1/calibration/`：git-ignore 的真实运行产物。
- `docs/superpowers/plans/2026-07-26-ai-render-500-stage-c-admission-record.md`：仅记录真实运行是否完成、输出数和待人工评测状态。
- `docs/superpowers/plans/2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md`：关联本任务与 C9 当前状态。

## 开发步骤

- [x] 只读核对候选评测租户的 B2 GO、recovery mode、策略/model hash、repair/backup 模型、正数价格快照和对象存储配置。
- [x] 固定 run 标签 `stage-c-calibration-v1`、split `calibration` 和空输出目录；确认 manifest 展开为 calibration 39 输出。
- [x] 通过显式 `--execute --mode real --recovery-mode execute --no-isolate --split calibration` 运行真实 fixed-set。
- [x] 修复真实续跑暴露的 execute 重复 Q3 与 FAILED candidate 重跑：复用 pipeline 已落质量报告和既有失败候选，补充幂等回归测试后再继续同一 run。
- [x] 只检查 bindings 与盲评材料的数量、匿名性、文件完整性及 reveal map 文件存在/hash；人工评分前不读取 reveal map 内容。
- [x] 更新准入记录和计划状态；calibration 完整运行后仍保持 `EXTEND`，等待双评分与仲裁。
- [x] 提交本任务范围内的计划/准入记录更新（`58c3a3f`）；`runs/` 真实产物保持 git-ignore。

## 验证方式

```sh
cd apps/api
uv run python scripts/run_stage_c_execute_fixed_set.py \
  --label stage-c-calibration-v1 \
  --tenant-id <frozen-eval-tenant> \
  --out runs/stage-c/stage-c-calibration-v1/calibration \
  --split calibration --execute --mode real \
  --recovery-mode execute --no-isolate
```

运行后只验证：

- `bindings.json` 与 `blind-panels.json` 均为 `split=calibration`、39 条记录；
- 每个 blind record 有 1--3 个 panel，所有 panel 文件存在且可解码；
- 盲评材料不含 asset/action/provider/object path/URL；
- `reveal-map.json` 存在且记录 SHA-256，人工评分前不读取内容；
- run 目录没有被 Git 跟踪。

## 上下游影响

- 上游依赖 B2 `GO`、冻结 execute 配置、真实供应商模型与对象存储。
- 下游是 calibration 双评分员、仲裁、阈值/配置冻结，再执行 holdout 15 输出。
- 本任务会产生真实供应商调用与费用，但不会切换生产默认模式或提前推进阶段 C 结论。

## 预检记录

2026-07-27 选择专用评测租户 `stage-c-execute-v1`。只读快照验证结果：recovery mode=`execute`、质量准入=`GO`、policy/准入记录/质量 policy/质量模型 hash 均存在，主模型、repair 模型与 Q3 Quality VLM 均具备正数价格快照，对象存储 backend/bucket/凭证已配置。备用模型未配置，但冻结策略快照构建成功，当前 calibration 可按无 backup 路径执行。

首次真实运行在 14/39 处 fail-closed：Q3 重评尝试删除已被 `render_recovery_decision_reports` 引用的 `render_quality_reports` 行，PostgreSQL 以外键冲突拒绝；异常收尾随后因 session 未 rollback 触发 `PendingRollbackError`。已创建 job/attempt/asset 保留，不改分母、不删除证据；修复并验证后使用相同 run 标签幂等续跑。

修复后定向 pytest `27 passed`、目标 Ruff 通过。中断现场唯一一条重复 Q3 `RUNNING` attempt 在确认同输入已有 semantic report 后终态化为 `FAILED/quality_vlm_interrupted`；供应商 request 与费用证据保留，未删除任何行、未重新调用供应商。

同一 run 标签续跑完成 39/39 个 calibration 输出：27 个 job/scene `SUCCEEDED`、12 个 `FAILED`，共 63 个资产（27 `selected`、36 `candidate`）和 128 个 attempt（63 generation、65 quality_vlm；112 `SUCCEEDED`、16 `FAILED`、0 `RUNNING`）。盲评包含 39 条输出记录、63 个随机 panel，全部图片可解码且不含资产/动作/供应商/对象路径/URL 身份。`reveal-map.json` 未读取，文件大小 49,148 bytes，SHA-256=`b73ef0deebe143d42adc0200eeda716e3a5f72ddfec970a88b10ab5a993c1a0b`。全部 run 产物受 `.gitignore` 保护。
