# Task 6 Dashboard 聚合指标实施计划

**任务编号:** Task 6

**任务名称:** Dashboard 聚合指标

**状态:** 已完成

## 1. 目标

用后端聚合接口替代管理端 Dashboard 从多个列表临时计算指标的方式，提供任务、失败场景、线索、启用风格和接口健康摘要，同时保留最近任务与最近线索展示。

## 2. 涉及文件或模块

- Create: `apps/api/app/domains/admin/__init__.py`
- Create: `apps/api/app/domains/admin/dashboard.py`
- Create: `apps/api/app/domains/admin/router.py`
- Modify: `apps/api/app/main.py`
- Create: `apps/api/tests/api/test_admin_dashboard_routes.py`
- Modify: `apps/api/tests/api/test_openapi_contract.py`
- Modify: `apps/admin-web/src/api/client.ts`
- Modify: `apps/admin-web/src/views/dashboard/index.vue`
- Modify: `apps/admin-web/scripts/validate-ui-contract.mjs`
- Generate: `packages/api-client/openapi.json`
- Generate: `packages/api-client/src/generated/schema.d.ts`
- Modify: `docs/superpowers/plans/260523-task-web-admin-overall-implementation-plan.md`
- Modify: `docs/superpowers/plans/260523-task-6-dashboard-summary-implementation-plan.md`

## 3. 开发步骤

- [x] **Step 6.1: 写后端失败测试**

  创建 `apps/api/tests/api/test_admin_dashboard_routes.py`，验证：

  - `GET /api/v1/admin/dashboard/summary` 使用 admin token 返回聚合摘要。
  - 返回字段包含 `task_counts`、`failed_scene_count`、`lead_counts`、`enabled_style_count`、`api_health`、`recent_render_jobs`、`recent_leads`。
  - 缺失 admin token 返回 401。
  - 指标由数据库聚合而来，不需要前端加载完整列表。

  运行：

  ```sh
  cd apps/api
  uv run pytest tests/api/test_admin_dashboard_routes.py::test_admin_dashboard_summary_returns_aggregated_metrics -v
  ```

  预期：因路由尚不存在失败。

- [x] **Step 6.2: 新增 Dashboard schema 和聚合 service**

  在 `apps/api/app/domains/admin/dashboard.py` 中新增：

  - `AdminDashboardApiHealth`
  - `AdminDashboardSummary`
  - `AdminDashboardService`

  聚合内容：

  - `task_counts`: 按渲染任务状态统计。
  - `failed_scene_count`: 失败场景总数。
  - `lead_counts`: 线索总数和按状态统计。
  - `enabled_style_count`: 已启用风格模板数量。
  - `api_health`: 至少包含 `status` 和 `message`，正常时为 `ok`。
  - `recent_render_jobs`: 最近 6 条任务。
  - `recent_leads`: 最近 6 条线索。

- [x] **Step 6.3: 新增 admin router 并挂载**

  创建 `apps/api/app/domains/admin/router.py`，新增：

  ```text
  GET /api/v1/admin/dashboard/summary
  ```

  使用 `require_admin_token` 鉴权，并在 `apps/api/app/main.py` 挂载 router。

- [x] **Step 6.4: 更新 OpenAPI 契约测试**

  更新 `apps/api/tests/api/test_openapi_contract.py`，确认新增 path 暴露，response schema 为 `AdminDashboardSummary`，组件 schema 包含 `AdminDashboardSummary` 与 `AdminDashboardApiHealth`。

- [x] **Step 6.5: 更新 API client 与生成类型**

  在 `apps/admin-web/src/api/client.ts` 中新增 `AdminDashboardSummary` 类型和 `getAdminDashboardSummary()`，调用：

  ```text
  GET /api/v1/admin/dashboard/summary
  ```

  通过 OpenAPI export 和生成脚本更新 `packages/api-client`。

- [x] **Step 6.6: 更新 Dashboard 页面**

  在 `apps/admin-web/src/views/dashboard/index.vue` 中：

  - 将 `loadDashboard()` 改为调用 `getAdminDashboardSummary()`。
  - 删除从 `listAdminRenderJobs()`、`listAdminLeads()`、`listStyleTemplates()` 并发加载再本地聚合的逻辑。
  - 指标卡片使用后端 `task_counts`、`failed_scene_count`、`lead_counts`、`enabled_style_count`、`api_health`。
  - 最近任务和最近线索使用 summary 返回的 `recent_render_jobs`、`recent_leads`。
  - 保留接口异常时的错误提示面板。

- [x] **Step 6.7: 更新 UI 契约**

  更新 `apps/admin-web/scripts/validate-ui-contract.mjs`，确保 Dashboard 必需文案包含“后端聚合指标”、“接口健康”、“最近渲染任务”、“最近咨询线索”，并避免重新引入多个列表接口临时聚合的文案。

- [x] **Step 6.8: 后端与契约验证**

  运行：

  ```sh
  cd apps/api
  uv run pytest tests/api/test_admin_dashboard_routes.py tests/api/test_openapi_contract.py -v
  uv run ruff check app/domains/admin app/main.py tests/api/test_admin_dashboard_routes.py tests/api/test_openapi_contract.py
  uv run python scripts/export_openapi.py
  cd ../..
  npm --workspace packages/api-client run generate
  npm --workspace packages/api-client run typecheck
  npm run check:openapi-drift
  ```

- [x] **Step 6.9: 管理端验证**

  运行：

  ```sh
  cd apps/admin-web
  npm run validate:ui
  npm run typecheck
  npm run lint
  npm run build
  ```

- [x] **Step 6.10: 浏览器验收**

  在本地后端和管理端 dev server 可用时验收：

  - Dashboard 展示后端聚合指标。
  - Dashboard 不依赖一次性加载完整任务、线索和风格列表。
  - 最近任务和最近线索仍可跳转详情。
  - 后端接口异常时能显示具体失败信息。

  已通过本地后端 `127.0.0.1:8002` 与管理端 `127.0.0.1:4175` 验收，DOM 快照确认 Dashboard 展示“后端聚合指标”、接口健康和最近任务/线索；最近任务链接到 `/render-jobs/{job_id}`，最近线索链接到 `/leads/{lead_id}`。接口响应确认 `recent_render_jobs` 使用轻量 `RenderJobListItem`，未包含 `structure_snapshot` 或 `scenes`。

- [x] **Step 6.11: 提交任务改动**

  提交信息建议：

  ```sh
  git commit -m "Add admin dashboard summary endpoint"
  ```

## 4. 验证方式

- `cd apps/api && uv run pytest tests/api/test_admin_dashboard_routes.py tests/api/test_openapi_contract.py -v`
- `cd apps/api && uv run ruff check app/domains/admin app/main.py tests/api/test_admin_dashboard_routes.py tests/api/test_openapi_contract.py`
- `cd apps/api && uv run python scripts/export_openapi.py`
- `npm --workspace packages/api-client run generate`
- `npm --workspace packages/api-client run typecheck`
- `npm run check:openapi-drift`
- `cd apps/admin-web && npm run validate:ui`
- `cd apps/admin-web && npm run typecheck`
- `cd apps/admin-web && npm run lint`
- `cd apps/admin-web && npm run build`
- `git diff --check`

## 5. 可能影响的上下游模块

- Dashboard 页面从多个列表接口聚合改为依赖单个摘要接口，可减少前端加载成本。
- 新增 admin domain router，但不修改数据库结构，不新增 migration。
- 后续 Task 7 的管理员权限和审计可以沿用同一个 `app.domains.admin` 模块边界。
