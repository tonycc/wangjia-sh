# 任务 O12 文档体系收敛 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:verification-before-completion. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 明确主计划、后 MVP 优化总计划和 `docs/project-progress.md` 的职责，降低文档失同步风险。

**Architecture:** 主实施计划继续作为 MVP 与后 MVP 优化执行状态的主索引；后 MVP 优化总计划作为 O1-O13 的优化任务清单和完成口径；任务级实施计划记录单任务步骤、验证和状态；`docs/project-progress.md` 改为阶段性盘点/归档，不再承担实时任务状态职责。

**Tech Stack:** Markdown 文档、相对链接、`rg`、`git diff --check`。

**状态:** 已完成

---

## 1. 文件范围

- 修改: `docs/project-progress.md`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
- 修改: `docs/superpowers/plans/260519-task-O12-文档体系收敛-implementation-plan.md`

## 2. 执行步骤

- [x] **步骤 1: 收敛 `project-progress` 职责**

  修改 `docs/project-progress.md` 顶部说明:

  - 明确该文件是阶段性盘点，不是实时任务状态源。
  - 当前实时状态以主实施计划和后 MVP 优化总计划为准。
  - 分支、提交和任务状态不在该文件中实时维护。
  - 保留既有历史内容作为阶段性归档。

- [x] **步骤 2: 在主计划补充文档职责口径**

  在主实施计划 `## 8. 后 MVP 系统优化执行状态` 前后补充说明:

  - 本文档是当前开发任务状态主索引。
  - 后 MVP 优化任务明细以 `260518-post-mvp-system-optimization-plan.md` 为准。
  - `docs/project-progress.md` 仅做阶段性盘点。

- [x] **步骤 3: 在后 MVP 优化总计划补充文档职责口径**

  在执行规则中补充:

  - O1-O13 的实时状态以本文档和各任务级计划为准。
  - `docs/project-progress.md` 不再要求每任务同步更新。
  - 需要盘点时再按阶段更新 `project-progress`。

- [x] **步骤 4: 运行文档验证**

  执行:

  ```sh
  rg -n "阶段性盘点|实时任务状态源|后 MVP 系统优化总计划|project-progress" docs/project-progress.md docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md
  git diff --check
  ```

- [x] **步骤 5: 更新计划状态**

  验证通过后更新:

  - `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
  - `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
  - `docs/superpowers/plans/260519-task-O12-文档体系收敛-implementation-plan.md`

  将 O12 标记为 `已完成`，并将 O13 标记为 `未开始（下一项）`。

## 3. 验证结果

验证时间: 2026-05-19

- `rg -n "阶段性盘点|实时任务状态源|后 MVP 系统优化总计划|project-progress" docs/project-progress.md docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`: 通过。
- `git diff --check`: 通过。
