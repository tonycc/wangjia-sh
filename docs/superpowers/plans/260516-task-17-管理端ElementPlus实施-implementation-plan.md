# 任务 17: 管理端 Element Plus 实施计划

状态: 已完成

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不补做 Web 管理端高保真原型的前提下，基于现有 Vue 3 管理端，用 Element Plus 落地左侧导航栏 + 右侧内容区域的中后台工作台体验。

**Architecture:** 继续沿用 `apps/admin-web` 的 Vue 3、Vite、TypeScript、Vue Router 和 Element Plus 架构，不新增后端 API，不手工修改 `packages/api-client/src/generated/*`。本任务只做管理端前端结构、页面信息密度、运营状态展示和本地验证契约的收敛。

**Tech Stack:** Vue 3、TypeScript、Vite、Vue Router、Element Plus、现有 `apps/admin-web/src/api/client.ts`。

---

## 涉及文件或模块

- 修改: `apps/admin-web/src/app.vue`
- 修改: `apps/admin-web/src/styles.css`
- 修改: `apps/admin-web/src/views/dashboard/index.vue`
- 修改: `apps/admin-web/src/views/render-jobs/index.vue`
- 修改: `apps/admin-web/src/views/render-jobs/detail.vue`
- 修改: `apps/admin-web/src/views/style-templates/index.vue`
- 修改: `apps/admin-web/src/views/leads/index.vue`
- 修改: `apps/admin-web/src/views/users/index.vue`
- 可能新增: `apps/admin-web/scripts/validate-ui-contract.mjs`
- 修改: `apps/admin-web/package.json`
- 修改: `docs/project-progress.md`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`

## 上下游影响

- 上游依赖: 现有管理端 API 封装和 OpenAPI 生成类型。
- 下游影响: 管理端本地运营工作台、任务排查、线索查看、风格模板管理和用户查询体验。
- 不涉及: 数据库结构变更、后端 API 契约变更、小程序页面变更、真实密钥配置。

## 开发步骤

- [x] **步骤 1: 建立管理端 UI 契约验证**

  新增 `apps/admin-web/scripts/validate-ui-contract.mjs`，并在 `package.json` 增加 `validate:ui`。先验证它在当前管理端实现下失败，失败点应指向本任务要求的左侧导航、右侧内容区域、关键页面入口、运营文案和敏感信息展示约束。

  验证结果（2026-05-16）: `npm --prefix apps/admin-web run validate:ui` 已按预期失败，失败点覆盖管理端应用外壳 class、全局样式 class、Dashboard 运营文案、渲染任务筛选/等待时长、详情页操作边界、风格模板 Prompt 摘要、线索跟进和用户额度/脱敏文案。

- [x] **步骤 2: 收敛管理端应用外壳**

  将 `apps/admin-web/src/app.vue` 调整为固定左侧导航栏 + 右侧内容区域。左侧导航保留 Dashboard、渲染任务、风格模板、线索管理、用户列表；右侧顶部展示当前页面标题、环境标识和刷新/运营入口，避免营销式 hero 和装饰性布局。

- [x] **步骤 3: 统一管理端全局样式**

  在 `apps/admin-web/src/styles.css` 中建立中后台通用样式: 页面标题、工具栏、筛选栏、指标卡、内容面板、表格密度、状态标签、脱敏字段和响应式最小宽度。界面保持 Element Plus 风格，不做高保真静态复刻。

- [x] **步骤 4: 优化 Dashboard 信息密度**

  调整 `dashboard/index.vue`，聚合任务、线索、风格模板关键指标，保留加载、失败和空态。最近渲染任务与最近咨询线索使用 Element Plus 表格展示，手机号继续脱敏。

- [x] **步骤 5: 优化渲染任务列表和详情**

  调整 `render-jobs/index.vue` 和 `render-jobs/detail.vue`，突出状态筛选、失败摘要、场景完成情况和失败场景重试入口。危险或恢复类操作必须保持明确边界，不在成功场景展示重试动作。

- [x] **步骤 6: 优化风格模板、线索和用户页面**

  调整 `style-templates/index.vue`、`leads/index.vue` 和 `users/index.vue`，使用 Element Plus 表格、表单控件、开关、标签和空态组件呈现既有数据。手机号、openid 和密钥类信息只展示脱敏或摘要，不展示明文敏感信息。

- [x] **步骤 7: 通过管理端 UI 契约验证**

  执行 `npm --prefix apps/admin-web run validate:ui`，确认管理端包含左侧导航、核心页面入口、关键运营文案和敏感信息禁止明文展示约束。

  验证结果（2026-05-16）: `npm --prefix apps/admin-web run validate:ui` 通过，`npm --prefix apps/admin-web run typecheck` 通过。

- [x] **步骤 8: 自动验证**

  执行以下命令并记录结果:

  ```sh
  npm --prefix apps/admin-web run typecheck
  npm --prefix apps/admin-web run lint
  npm --prefix apps/admin-web run build
  npm --prefix apps/admin-web run validate:ui
  git diff --check
  ```

  验证结果（2026-05-16）:

  - `npm --prefix apps/admin-web run typecheck`: 通过
  - `npm --prefix apps/admin-web run lint`: 通过
  - `npm --prefix apps/admin-web run build`: 通过
  - `npm --prefix apps/admin-web run validate:ui`: 通过
  - `git diff --check`: 通过

- [x] **步骤 9: 页面运行验收**

  启动管理端本地开发服务，检查 Dashboard、渲染任务列表、渲染任务详情、风格模板、线索管理和用户列表页面。确认左侧导航固定、右侧内容区域可用，页面没有明显遮挡、溢出、不可读文本或敏感明文展示。

  验收结果（2026-05-16）: 本地启动 `http://127.0.0.1:4174/` 后检查 `/`、`/render-jobs`、`/render-jobs/mock-job-id`、`/style-templates`、`/leads`、`/users`。浏览器校验显示 6 个路由均存在左侧导航和右侧内容区，标题匹配，无页面级横向溢出，无侧边栏与内容区重叠，内容面板无内部横向溢出。

- [x] **步骤 10: 更新计划和进度文档**

  验证通过后，更新主实施计划中任务 17 状态、本文档步骤状态和 `docs/project-progress.md`。未实现或未验证的项目保持未勾选。

## 验证方式

- 自动验证: `typecheck`、`lint`、`build`、`validate:ui`、`git diff --check`。
- 人工验证: 本地管理端页面逐页检查，重点确认左侧导航 + 右侧内容结构、信息密度、状态标签、空态、失败态和敏感信息脱敏。

## 文档更新点

- 主实施计划追加任务 17，并关联本文档。
- 项目进度报告更新当前任务、下一步和本地验证结果。
- 若实现过程中调整范围，先更新本文档再继续开发。
