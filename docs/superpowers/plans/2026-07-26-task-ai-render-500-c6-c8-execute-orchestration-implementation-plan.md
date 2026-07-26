# AI-RENDER-500 C6/C7/C8：candidate-first execute 编排、预算与最终裁决实施计划

状态: 功能完成（2026-07-26；execute 生产启用受 B2 GO 阻塞）

父任务：[AI-RENDER-500 阶段 C 实施计划](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md)

详细设计：[阶段 C：针对性重试、局部修复与候选裁决设计](../specs/2026-07-26-ai-render-stage-c-retry-local-repair-design.md) §5.2、§5.4、§8-§13

## 范围说明

C6、C7、C8 共享同一套 execute 编排核心（决策、A/B 比较、attempt 预算、模式门禁），合并为 `candidate_orchestrator.py` 交付。本计划覆盖三者的编排逻辑层；pipeline 的侵入性 candidate-first 分流与真实付费 repair/regenerate 接线属于 execute 准入后的工作（见「边界与后续」）。

## 交付（C6 编排核心）

- [x] `app/domains/rendering/candidate_orchestrator.py`：
  - `CandidateOrchestrator`：execute-only 编排器，构造即拒绝 plan_only/off 策略；
  - `decide`：经 `plan_recovery` 纯函数 + `RecoveryDecisionService` 幂等持久化 execute 决策，记录 claim_token_fenced provenance；
  - `compare`：复用 C4 `compare_candidates` 保护区漂移硬闸；
  - `generation_attempts_used` / `repair_attempts_used`：attempt 预算计数（C7 硬上限）；
  - `frozen_execute_policy`：从 job 冻结快照重建 execute 策略，非 execute/损坏 → None（pipeline 走既有 selected 流程）。
- [x] `CandidateVerdict` / `CandidateAction`：execute 裁决输入（Q0-Q3 结构化事实）与编排结果契约。
- [x] contracts 扩展 `RECOVERY_SCOPE_*` 常量。

## 钉住的铁律（设计 §2）

- 先有候选后做裁决：execute 下未经质量闸与候选裁决的图片不得标记 selected（由 `CandidateOrchestrator` 仅在 execute 接管保证）；
- 只消费稳定 issue code / 对象 ID / bbox / 置信度 / 报告 hash，不解析自由文本；
- Q3 UNKNOWN 在 execute 下稳定 FAIL，绝不触发付费修复（即使局部 issue + 可用 region）；
- B 硬漂移绝不 EDIT_ACCEPTED（C4 硬闸不被 Q3 pass / 供应商成功绕过）；
- 有限恢复：generation ≤ 2、repair ≤ 1（attempt 预算计数）。

## 测试（tests/domains/rendering/test_candidate_orchestrator.py，6 项）

- [x] 非 execute 策略构造即拒绝；`frozen_execute_policy` 对非 execute 快照返回 None；
- [x] ACCEPT_PRIMARY 决策幂等持久化（重复决策同一行）；
- [x] Q3 UNKNOWN → execute FAIL，绝不产出 LOCAL_BBOX_REPAIR；
- [x] 保护区大片漂移 → EDIT_REJECTED_DRIFT；
- [x] generation/repair attempt 预算计数准确。

## 验证记录

- C6 编排测试：`6 passed`。
- 渲染域全量回归：`tests/domains/rendering 577 passed`，无破坏。
- `uv run ruff check app tests`：通过。

## 边界与后续

- **pipeline candidate-first 分流**（generation A 先落 candidate 而非直接 selected、同步 Q0-Q3 质量闸、真实付费 repair attempt 调供应商、A2 全局重生成、最终唯一 selected 的 fencing 事务）：execute 受 B2 `GO` 阻塞，当前无法以真实付费链路端到端验证，故 pipeline 侵入性分流刻意未完成——避免引入无法验证的生产路径。`CandidateOrchestrator` 提供经测试的决策/比较/预算原语，pipeline 接线在 execute 准入（C9 双 GO）后进行。
- **C7 全局重生成与备用模型**：`USE_BACKUP_MODEL` 决策路径已在 planner + orchestrator 中实现并测试（备用模型未准入前 `backup_available=False`，规划器不输出不可执行的 USE_BACKUP_MODEL）；真实 A2 regeneration 调用接线同上述边界。
- **C8 最终裁决**：候选排序规则由 planner + comparison + `CandidateVerdict.new_blocking_issue` 共同实现；唯一 selected 的 fencing 事务接线同上。

## 生产启用门禁

execute 生产启用必须同时满足（设计 §5.4、§17）：
1. B2 正式准入结论为 `GO`；
2. 阶段 C 固定评测集达到 §16 门槛（C9）；
3. 主/修复模型配置冻结并具备价格快照；
4. 保护区漂移硬闸已启用且不可配置跳过；
5. 旧 refiner 已关闭；
6. 配置发布双人复核 + 一键切回 plan_only/off。

未满足前，默认模式保持 `off`/`plan_only`，不得以「代码已完成」替代生产准入。
