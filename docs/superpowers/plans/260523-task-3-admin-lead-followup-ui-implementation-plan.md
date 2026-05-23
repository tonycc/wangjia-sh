# Task 3 管理端线索跟进 UI 实施计划

**任务编号:** Task 3

**任务名称:** 管理端线索跟进 UI

**状态:** 已完成

## 1. 目标

让客服在管理端完成线索查看、状态更新、备注添加和关联任务跳转。页面复用当前管理端 Vue 3 + Element Plus 的 `ops-page`、`content-panel`、`data-table` 等样式，不新增管理端登录或权限功能。

## 2. 涉及文件或模块

- Modify: `apps/admin-web/src/api/client.ts`
- Modify: `apps/admin-web/src/router.ts`
- Modify: `apps/admin-web/src/views/leads/index.vue`
- Create: `apps/admin-web/src/views/leads/detail.vue`
- Modify: `apps/admin-web/scripts/validate-ui-contract.mjs`
- Modify: `docs/superpowers/plans/260523-task-web-admin-overall-implementation-plan.md`
- Modify: `docs/superpowers/plans/260523-task-3-admin-lead-followup-ui-implementation-plan.md`

## 3. 开发步骤

- [x] **Step 3.1: 写 UI 契约失败检查**

  扩展 `apps/admin-web/scripts/validate-ui-contract.mjs`，要求 `src/views/leads/detail.vue` 包含“线索详情”、“跟进状态”、“跟进备注”、“保存跟进”、“关联渲染任务”等关键文案。运行：

  ```sh
  cd apps/admin-web
  npm run validate:ui
  ```

  预期：因详情页尚不存在失败。

  实际：`npm run validate:ui` 因 `src/views/leads/detail.vue` 不存在失败，符合预期。

- [x] **Step 3.2: 增加 API client 方法**

  在 `apps/admin-web/src/api/client.ts` 增加类型和方法：

  - `ConsultLeadDetail`
  - `UpdateConsultLeadRequest`
  - `getAdminLead(leadId)`
  - `updateAdminLead(leadId, body)`

- [x] **Step 3.3: 增加路由**

  在 `apps/admin-web/src/router.ts` 增加 `/leads/:leadId`，props 传入 `leadId`。

- [x] **Step 3.4: 列表增加详情入口**

  在 `apps/admin-web/src/views/leads/index.vue` 中将线索 ID 或操作列改为可跳转详情，并保留关联任务跳转。

- [x] **Step 3.5: 创建线索详情页**

  创建 `apps/admin-web/src/views/leads/detail.vue`，包含：

  - 基础信息描述列表。
  - 手机号脱敏展示。
  - 状态选择 `new/contacted/invalid/closed`。
  - 跟进备注 textarea。
  - 保存跟进按钮。
  - 跟进记录列表。
  - 关联渲染任务链接。

- [x] **Step 3.6: 管理端验证**

  运行：

  ```sh
  cd apps/admin-web
  npm run validate:ui
  npm run typecheck
  npm run lint
  npm run build
  ```

  实际：`npm run validate:ui`、`npm run typecheck`、`npm run lint`、`npm run build` 均已通过。

- [x] **Step 3.7: 浏览器验收**

  在后端和管理端开发服务可用时打开 `/leads`，确认：

  - 可以从线索列表进入详情。
  - 可以修改状态并保存备注。
  - 保存后跟进记录出现在详情页。
  - 可跳转关联渲染任务。

  实际：使用临时 SQLite 后端和管理端 dev server 验收 `/leads/e665b342-36e9-4b50-874a-53c3e7f4079a`。页面展示“线索详情”、脱敏手机号、关联渲染任务、跟进状态、跟进备注、跟进记录“已电话联系，用户希望周末回访”；保存按钮在状态未变且备注为空时禁用。

- [x] **Step 3.8: 提交任务改动**

  提交信息建议：

  ```sh
  git commit -m "Add admin lead followup UI"
  ```

## 4. 验证方式

- `cd apps/admin-web && npm run validate:ui`
- `cd apps/admin-web && npm run typecheck`
- `cd apps/admin-web && npm run lint`
- `cd apps/admin-web && npm run build`
- `git diff --check`
- 如本地后端和开发服务可用，使用浏览器验收 `/leads` 和 `/leads/:leadId`。

## 5. 可能影响的上下游模块

- 依赖 Task 2 新增的 `GET /api/v1/admin/leads/{lead_id}` 和 `PATCH /api/v1/admin/leads/{lead_id}`。
- 不改变小程序端线索提交流程。
- 后续 Task 7 管理端登录权限完成后，可把当前本地 admin token 方案替换成正式管理员会话。
