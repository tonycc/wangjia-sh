# 任务 11 Vue 管理端 MVP 实施计划

> **给 agentic workers 的要求:** 必需子技能: 使用 `superpowers:executing-plans` 按步骤执行本计划。所有步骤使用复选框（`- [ ]`）语法追踪进度。

**目标:** 构建 Vue 管理端 MVP，让运营可以通过浏览器查看 Dashboard、用户、渲染任务、任务详情、风格模板和咨询线索。

**架构:** 管理端使用 Vite + Vue 3 + Vue Router + Element Plus。页面统一通过 `apps/admin-web/src/api/client.ts` 调用 FastAPI MVP 接口，接口 DTO 类型只从 `packages/api-client/src/generated/schema.d.ts` 以 type-only import 引用；不修改后端 API 契约，也不手工修改生成类型。

**技术栈:** Vue 3、Vite、TypeScript、Vue Router、Element Plus、OpenAPI 生成类型。

---

## 影响范围

- 新增: `apps/admin-web/index.html`
- 新增: `apps/admin-web/tsconfig.json`
- 新增: `apps/admin-web/vite.config.ts`
- 新增: `apps/admin-web/eslint.config.mjs`
- 新增: `apps/admin-web/src/env.d.ts`
- 新增: `apps/admin-web/src/app.vue`
- 新增: `apps/admin-web/src/styles.css`
- 新增: `apps/admin-web/src/api/client.ts`
- 新增: `apps/admin-web/src/router.ts`
- 新增: `apps/admin-web/src/views/dashboard/index.vue`
- 新增: `apps/admin-web/src/views/render-jobs/index.vue`
- 新增: `apps/admin-web/src/views/render-jobs/detail.vue`
- 新增: `apps/admin-web/src/views/style-templates/index.vue`
- 新增: `apps/admin-web/src/views/leads/index.vue`
- 新增: `apps/admin-web/src/views/users/index.vue`
- 修改: `apps/admin-web/package.json`
- 修改: `apps/admin-web/src/main.ts`
- 修改: `package-lock.json`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`

## 上下游影响

- 上游依赖任务 5、6、7、9 已完成的用户、风格、渲染、线索 API 契约。
- 当前后端 `GET /api/v1/admin/users`、`GET /api/v1/admin/render-jobs`、`POST /api/v1/admin/render-scenes/{scene_id}/retry` 仍可能返回 501；本任务只实现管理端调用、空态和失败态，不修改后端。
- 风格模板列表暂用 `GET /api/v1/style-templates` 展示已启用模板，编辑保存调用 `PATCH /api/v1/admin/style-templates/{template_id}`。完整 admin 风格列表后续由后端任务补齐。

## 执行步骤

- [x] **步骤 1: 建立管理端工程与验证基线**

补齐 `index.html`、`tsconfig.json`、`vite.config.ts`、`eslint.config.mjs`、`src/env.d.ts`、`src/app.vue`、`src/styles.css`。安装 Vue SFC 验证所需依赖，更新 `typecheck` 使用 `vue-tsc --noEmit`，并新增 `build` 命令。

- [x] **步骤 2: 构建管理端 API client**

创建 `apps/admin-web/src/api/client.ts`，实现 base URL、统一错误解析和以下函数:

- `listAdminUsers`
- `listAdminRenderJobs`
- `getAdminRenderJob`
- `retryRenderScene`
- `listStyleTemplates`
- `updateStyleTemplate`
- `listAdminLeads`

- [x] **步骤 3: 创建管理端布局和路由**

创建 `router.ts`，配置 Dashboard、用户、渲染任务、渲染任务详情、风格模板、线索页面路由。`app.vue` 使用 Element Plus 构建克制中后台布局，侧边栏包含 dashboard、render jobs、styles、leads 和 users。

- [x] **步骤 4: 实现 Dashboard 和用户列表**

Dashboard 并行加载渲染任务、线索和风格模板，展示任务数、成功数、部分成功数、失败数、线索数和启用风格数；接口失败时展示错误提示。用户列表调用 `GET /api/v1/admin/users` 并展示用户 ID、openid 摘要、手机号脱敏和绑定状态。

- [x] **步骤 5: 实现渲染任务列表与详情**

渲染任务列表调用 `GET /api/v1/admin/render-jobs`，展示状态、用户、风格、场景数量和失败摘要。详情页通过 admin 列表查找指定任务，展示户型、结构、场景、assets 和失败原因，并提供失败场景重试按钮；如果后端返回 501，应展示接口暂未实现的错误。

- [x] **步骤 6: 实现风格模板和线索管理**

风格模板页展示模板列表，允许编辑名称、描述、启用状态和 prompt/config JSON。线索页调用 `GET /api/v1/admin/leads`，支持状态和风格筛选，并展示线索 ID、用户、手机号、联系人、城市、任务、风格和状态。

- [x] **步骤 7: 执行验证并更新主计划状态**

运行:

```sh
npm --workspace apps/admin-web run typecheck
npm --workspace apps/admin-web run lint
npm --workspace apps/admin-web run build
git diff --check
```

验证通过后，将主实施计划任务 11 状态改为 `已完成`，勾选主任务步骤 1-5，并同步勾选本任务级计划已完成步骤。已执行 `npm --workspace apps/admin-web run typecheck`、`npm --workspace apps/admin-web run lint`、`npm --workspace apps/admin-web run build` 和 `git diff --check`，结果均返回 0。
