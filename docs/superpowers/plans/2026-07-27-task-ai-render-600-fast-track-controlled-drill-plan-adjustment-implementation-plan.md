# AI-RENDER-600：尽快上线受控演练路线调整实施计划

状态: 已完成

任务编号：AI-RENDER-600 路线调整

上位计划：[AI-RENDER-600 阶段 D AI 唯一在线链切换实施计划](2026-07-27-task-ai-render-600-ai-only-online-cutover-implementation-plan.md)

关联计划：[AI-RENDER-500 阶段 C 针对性重试、局部修复与候选裁决实施计划](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md)

## 目标

以尽快完成完整 AI 链路、部署并开展真实演练为当前优先目标，将原先单一的生产准入门拆成：

1. **内部受控演练门**：允许在阶段 C 仍为 `EXTEND` 时，继续完成 D4-D5，并在低成本 Q3
   最小修正后，对专用内部租户执行小批量真实 `execute` 演练。
2. **公开生产自动交付门**：继续要求阶段 C 正式 `GO`、新 calibration 与一次性 holdout
   达标，不因赶进度降低真实用户交付标准。

本次只调整实施顺序、状态和验收口径，不修改 API、数据库、计费、安全策略、质量模型或
生产运行配置，也不启动新的图片生成、人工双盲或 holdout。

## 涉及文件

- `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- `docs/superpowers/plans/2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md`
- `docs/superpowers/plans/2026-07-26-ai-render-500-stage-c-admission-record.md`
- `docs/superpowers/plans/2026-07-27-task-ai-render-600-ai-only-online-cutover-implementation-plan.md`
- `docs/superpowers/plans/2026-07-27-task-ai-render-600-cleanup-checklist.md`
- `docs/superpowers/specs/README.md`
- `docs/project-progress.md`

## 调整步骤

- [x] 冻结“内部受控演练不等于公开生产启用”的双门定义和禁止事项。
- [x] 将 D4-D5 从阶段 C `GO` 前置中解锁，优先完成 API、管理端、小程序、部署依赖和静态
  退出收口。
- [x] 在 D6 前增加低成本 Q3 最小修正：优先回放既有报告；只有 Prompt/模型变化才复用现有
  63 张 panel 重跑 quality VLM，不生成装修图片、不新增人工标签。
- [x] 将 D6 拆为自动化工程验收、专用内部租户小批量真实演练、最终生产质量准入三段。
- [x] 保持当前 holdout fail-closed 门禁；不得以内部演练结果伪造
  `READY_FOR_HOLDOUT` 或阶段 C `GO`。
- [x] 同步主计划、阶段计划、清理清单、准入记录、规格索引和项目进度。
- [x] 检查标题、链接、任务状态、术语和 `git diff --check`，提交独立文档变更。

## 调整后的建议顺序

1. D4：完成小程序真实成功/失败/重新生成流程与管理端配置收口。
2. D5：完成部署依赖、运行手册、静态退出 allowlist 和发布前检查。
3. C9-R1：用既有 63 张 panel/人工终值完成 Q3 离线回放与保守演练策略；不生成新图片。
4. D6-A：完成自动化端到端、失败注入、配额/通知/幂等/fencing 验收。
5. D6-B：专用内部租户小批量运行真实 `execute`，逐输出人工确认并演练
   `execute -> plan_only -> off`。
6. D7-A：归档工程链路与内部演练证据，形成“内部演练完成、公开生产阻塞”结论。
7. 链路稳定后只运行一次新 calibration；达标后冻结配置并一次性运行 holdout。
8. 阶段 C 正式 `GO` 后再扩大灰度并将公开生产默认模式切为 `execute`，完成 D7-B。

## 内部受控演练边界

- 仅专用内部租户和内部测试账号；普通租户继续 `off/plan_only`。
- 每批设置明确的任务数、最大生成次数、成本上限和 deadline。
- 所有结果必须人工确认，只用于链路验收，不向真实用户自动交付。
- 保持 Q0-Q3、保护区漂移、成本/deadline、唯一 selected、provenance 和幂等硬约束。
- 发现错误 selected、异常付费、重复通知、越权、隐私泄漏或无法回退时立即停止并切回
  `plan_only/off`。
- 不运行正式 holdout，不生成生产 `GO`，不扩大租户范围。

## 验证方式

```sh
rg -n "内部受控演练|公开生产|D6-A|D6-B|C9-R1|READY_FOR_HOLDOUT" \
  docs/superpowers/plans docs/superpowers/specs/README.md docs/project-progress.md
git diff --check
```

## 上下游影响

- 上游阶段 C 真实 calibration 仍为 `EXTEND`，22 个 Q3 false negative、15 个 false
  positive 和 12 个 false failure 均作为已知风险，不得删除或改写。
- 下游 D4-D5 与自动化 D6-A 不再等待阶段 C `GO`；真实 D6-B 必须先完成 C9-R1，并遵守
  专用租户、人工确认和回退约束。
- 正式 holdout、公开生产 `execute`、扩大灰度和真实用户自动交付仍由阶段 C `GO` 阻塞。

## 实施结果

- D4-D5 与 C9-R1 已完成；当前下一项固定为 D6-A 自动化工程验收。
- D6-A 不等待阶段 C `GO`，现按顺序执行。
- C9-R1 使用现有 63 张 panel/人工终值完成低成本回放，没有生成新装修图片；内部演练门
  为 `PASS`，阶段 C 仍为 `EXTEND`。
- D6-B 仅专用内部租户、小批量、逐输出人工确认；D6-C 才承接新
  calibration/holdout 和公开生产质量准入。
- 相对链接检查 8 个文档全部通过，旧阻塞表述完成复核，`git diff --check` 通过。
