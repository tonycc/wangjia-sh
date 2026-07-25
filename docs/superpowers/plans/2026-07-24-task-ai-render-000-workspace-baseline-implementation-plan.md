# AI-RENDER-000 工作区基线整理实施计划

- 日期：2026-07-24
- 状态：已完成（2026-07-24）
- 上级实施计划：[AI 装修渲染平台 MVP 实施计划](2026-05-02-ai-interior-platform-mvp-implementation-plan.md)
- 目标设计：[AI 唯一生产渲染链优化设计](../specs/2026-07-24-ai-only-production-rendering-design.md)

## 1. 任务目标

当前工作区同时存在 PBR 收尾、PBR 路由加固、Blender 运行时调整、小程序流程修复和 AI 唯一生产链设计文档。此任务不实现新的渲染能力，也不删除现有业务代码；只将设计基线、可恢复检查点和逐 hunk 处置清单建立完成。

完成后，后续任务必须以 AI 唯一生产链设计为准，且可以从检查点中按需提取仍有价值的通用修复。逐文件处置结果见[工作区改动处置清单](2026-07-24-task-ai-render-000-workspace-disposition.md)。

## 2. 涉及文件与模块

- `docs/superpowers/specs/2026-07-24-ai-only-production-rendering-design.md`
- `docs/superpowers/specs/README.md`
- `docs/superpowers/specs/2026-07-18-scene-first-rendering-architecture.md`
- `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 本文件
- 当前未提交的 API、管理端、小程序、生成契约、部署文档与测试改动

## 3. 实施步骤

- [x] 创建隔离分支 `codex/ai-rendering-baseline`，不覆盖当前工作区。
- [x] 提交 AI 唯一生产链规格、规格索引、历史架构状态和本任务计划，形成权威设计基线（`74c2d32`）。
- [x] 基于设计基线创建 PBR 收尾改动的 WIP 检查点分支与可恢复提交（`codex/pbr-rollout-checkpoint`，`c8c1cf2`）。
- [x] 对检查点相对设计基线的每个文件和必要 hunk 标记 `保留 | 改写 | 删除`，并记录理由、归属后续任务和不可直接复用的边界。
- [x] 回到 `codex/ai-rendering-baseline`，确认工作区只包含已提交的设计基线与处置清单。
- [x] 验证分支、提交、处置清单和文档链接；更新本计划与上级计划为已完成。

## 4. 处置原则

- PBR、Blender、shadow、PBR 路由、PBR 专属质量闸和运营开关：标记为删除，不继续投入。
- 已修复的用户显式点击渲染、稳定错误提示、事务/租约/幂等、通用场景编译和控制图输入：逐 hunk 评估后保留或改写。
- API client 和 OpenAPI 生成物不能手工修补；只有对应后端契约被保留时才在后续任务重新生成。
- 不执行 `git reset --hard`、`git checkout --`、批量删除或丢弃未提交工作。

## 5. 验证方式

- `git status --short`：设计基线分支干净，检查点分支包含可恢复 WIP 提交。
- `git log --oneline --decorate -n 5`：可识别设计基线和 WIP 检查点。
- `git diff --check`：文档和处置清单无空白错误。
- 手动检查：规格、主实施计划与任务级计划的状态、链接、术语及退出条件一致。

## 6. 影响与后续任务

- 不改变运行时代码、数据库 schema、API 契约或小程序行为。
- AI-RENDER-001 必须在本任务完成后创建，且仅执行供应商能力 Spike。
- 后续保留或改写的 hunk 只能从 WIP 检查点按需提取，不将 PBR 收尾提交直接合入 AI 主链。

## 7. 验证记录

- 设计基线分支：`codex/ai-rendering-baseline`，提交 `74c2d32`。
- WIP 检查点分支：`codex/pbr-rollout-checkpoint`，提交 `c8c1cf2`，相对设计基线包含 35 个文件。
- `git status --short`：回到设计基线后无未提交改动。
- `git diff --check`：通过。
- 相对链接与主实施计划、任务级计划、处置清单已人工核对。
