# AI-RENDER-500 C9-R1：Q3 离线保守回放实施计划

状态: 已完成（2026-07-27；真实 39 输出/63 panel 纯离线回放通过，下一项 D6-A）

任务编号：AI-RENDER-500 C9-R1

上位计划：[AI-RENDER-500 阶段 C 针对性重试、局部修复与候选裁决实施计划](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md)

关联计划：[AI-RENDER-600 尽快上线受控演练路线调整实施计划](2026-07-27-task-ai-render-600-fast-track-controlled-drill-plan-adjustment-implementation-plan.md)

## 1. 目标与边界

复用阶段 C 已冻结的 39 条 calibration 输出、63 张盲评 panel、Q3 报告和人工终值，完成
一次不产生新增模型成本和人工成本的离线策略回放，为 D6-A 自动化验收和 D6-B 专用内部
租户演练冻结最小保守策略。

本任务只允许读取既有审计产物，不重新生成装修图片、不调用 quality VLM、不新增人工标签，
不运行正式 holdout。回放通过只代表满足内部演练前置条件，不得写成
`READY_FOR_HOLDOUT`、阶段 C `GO` 或公开生产准入。

## 2. 涉及文件或模块

- `apps/api/scripts/stage_c_q3_conservative_replay.py`
- `apps/api/scripts/replay_stage_c_q3_calibration.py`
- `apps/api/tests/scripts/test_stage_c_q3_conservative_replay.py`
- `docs/superpowers/plans/2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md`
- `docs/superpowers/plans/2026-07-27-task-ai-render-600-ai-only-online-cutover-implementation-plan.md`
- `docs/superpowers/plans/2026-07-27-task-ai-render-600-cleanup-checklist.md`
- `docs/superpowers/specs/README.md`
- `docs/project-progress.md`

真实回放报告写入 `apps/api/runs/stage-c/stage-c-calibration-v1/`，继续遵守现有运行产物
忽略规则，不提交 panel、人工标注或回放输出。

## 3. 保守策略

- 自动接受仅允许同时满足：原决策为 `ACCEPT_PRIMARY`、主图 Q0-Q2 为 `PASS`、Q3 为
  `PASS`、Q3 issue code 为空。
- 其他具备完整主图证据的结果全部转为 `MANUAL_REVIEW`，不得自动选择 A2，也不得触发
  新的全局重生成。
- 主图缺失、确定性门禁失败或审计结构损坏时稳定失败或 fail-closed 拒绝回放。
- 人工标签和失败归因只用于计算回放后的已知 false positive/negative containment 指标，
  不得参与单条策略决策。
- D6-B 即使得到 `AUTO_ACCEPT_PRIMARY` 建议，仍必须遵守逐输出人工确认，不向真实用户
  自动交付。
- `MANUAL_REVIEW` 是内部演练运营处置，不新增或替代 `RecoveryDecisionV1` 动作；D6-B
  必须冻结 `render_recovery_max_generation_attempts=1`、空备用模型和禁止自动用户交付，
  使全局重生成和备用模型付费调用保持关闭。

## 4. 实施步骤

- [x] 核对 calibration 审计、人工终值和 Q3 证据结构，确认可纯离线复算。
- [x] 创建任务级实施计划并挂接上位 C9 任务。
- [x] 实现严格校验、纯函数回放、汇总指标和内部演练门判定。
- [x] 实现只读输入、拒绝覆盖和 SHA-256 固定输入校验的命令行入口。
- [x] 增加策略分支、人工标签不参与决策、已知误差收敛和 fail-closed 回归。
- [x] 对真实 39 条输出执行回放，记录输入/输出 hash、策略分布和门禁结论。
- [x] 运行定向测试、相关阶段 C 回归、ruff 和 `git diff --check`。
- [x] 同步上位计划、阶段 D 计划、清理清单、规格索引和项目进度。
- [x] 提交本任务独立变更。

## 5. 验证方式

```sh
cd apps/api
uv run pytest tests/scripts/test_stage_c_q3_conservative_replay.py
uv run pytest tests/scripts/test_stage_c_recovery_audit.py \
  tests/scripts/test_stage_c_recovery_scoring.py \
  tests/domains/rendering/test_recovery_planner.py
uv run ruff check scripts/stage_c_q3_conservative_replay.py \
  scripts/replay_stage_c_q3_calibration.py \
  tests/scripts/test_stage_c_q3_conservative_replay.py
uv run python scripts/replay_stage_c_q3_calibration.py \
  --audit runs/stage-c/stage-c-calibration-v1/calibration-audit.json \
  --expected-audit-sha256 9f5528a3172faf537024bbe80f3742545b1c7ac0bf076387ef8ff043bf875a8d \
  --out runs/stage-c/stage-c-calibration-v1/c9-r1-conservative-replay-v1.json
cd ../..
git diff --check
```

## 6. 上下游影响

- 上游继续保留阶段 C `EXTEND`、22 个 Q3 false negative、15 个 false positive、12 个
  false failure 和 24 次全局重生成无人工收益的原始结论。
- 本任务不改变 Q3 Prompt、模型、schema、API、数据库、计费或生产默认模式。
- 本任务通过后，下一项为 D6-A 自动化端到端与失败注入；D6-B 仍需另行冻结专用租户、
  批次规模、成本、deadline、人工确认和回退参数。
- 正式 calibration、holdout、扩大灰度和真实用户自动交付继续由阶段 C `GO` 阻塞。

## 7. 完成条件

1. 回放决策只依赖系统证据，改变人工标签不会改变单条策略结果。
2. 已知 Q3 false positive 不再自动选择，已知 Q3 false negative 不再自动失败。
3. 回放全局重生成和新增付费调用均为 0，所有非干净通过结果收敛到人工复核或稳定失败。
4. 真实回放、定向测试、相关回归和静态检查全部通过。
5. 计划与进度文档如实同步到下一项 D6-A。

## 8. 实施结果

- 冻结 audit SHA-256：
  `9f5528a3172faf537024bbe80f3742545b1c7ac0bf076387ef8ff043bf875a8d`。
- 保守策略 SHA-256：
  `43de54600b472ee90493f0085c29db4565956d2d6ad6e80c7a4357dbc358b010`。
- 本地回放报告 SHA-256：
  `973d72d6c08fcc38e0fd2bd4f47214825a388eb383c48ad6ce5d1a35cc892503`；
  报告位于 gitignored 运行目录，不提交真实 panel 或人工标签。
- 39 条输出的建议分布为 `AUTO_ACCEPT_PRIMARY=8`、`MANUAL_REVIEW=31`、
  `STABLE_FAILURE=0`；新增 generation、quality VLM 和人工标签均为 0。
- 15 个已知 Q3 false positive 自动选择数降为 0，22 个已知 Q3 false negative
  自动失败数降为 0；24 个无人工收益的全局重生成全部被抑制。
- 8 条自动接受中有 1 条人工标签为 unknown，因此 D6-B 仍必须逐输出人工确认。
- `MANUAL_REVIEW` 为运营处置，不是新运行时动作；D6-B 必须将最大 generation 次数设为
  1、清空备用模型并关闭自动用户交付。
- 定向回归 `7 passed`，阶段 C 审计/评分/规划器相关回归 `24 passed`，ruff 通过；真实
  回放重复执行逐字节一致。
- 内部演练门结论为 `PASS`；阶段 C 正式结论仍为 `EXTEND`，
  `ready_for_holdout=false`。
