# Task 4 渲染任务列表与详情排查增强实施计划

**任务编号:** Task 4

**任务名称:** 渲染任务列表与详情排查增强

**状态:** 已完成

## 1. 目标

补齐管理端渲染任务列表的创建时间、更新时间、耗时和结果入口，并让任务详情页改用独立详情 API，展示状态时间线和中间产物入口。后端新增管理端单任务详情接口，前端不再通过加载全量列表查找单条任务。

## 2. 涉及文件或模块

- Inspect: `apps/api/app/domains/rendering/schemas.py`（已有任务时间字段，无需改动）
- Modify: `apps/api/app/domains/rendering/service.py`
- Modify: `apps/api/app/domains/rendering/router.py`
- Modify: `apps/api/tests/api/test_render_job_routes.py`
- Modify: `apps/api/tests/api/test_openapi_contract.py`
- Modify: `apps/admin-web/src/api/client.ts`
- Modify: `apps/admin-web/src/views/render-jobs/index.vue`
- Modify: `apps/admin-web/src/views/render-jobs/detail.vue`
- Modify: `apps/admin-web/scripts/validate-ui-contract.mjs`
- Generate: `packages/api-client/openapi.json`
- Generate: `packages/api-client/src/generated/schema.d.ts`
- Modify: `docs/superpowers/plans/260523-task-web-admin-overall-implementation-plan.md`
- Modify: `docs/superpowers/plans/260523-task-4-render-job-diagnostics-implementation-plan.md`

## 3. 开发步骤

- [x] **Step 4.1: 补充后端路由测试**

  在 `apps/api/tests/api/test_render_job_routes.py` 增加测试，验证：

  - `GET /api/v1/admin/render-jobs/{job_id}` 管理员可以读取任意用户任务。
  - 缺失 admin token 返回 401。
  - 不存在任务返回 404。

  最终通过完整后端路由测试验证。

- [x] **Step 4.2: 新增后端单任务详情接口**

  在 `RenderJobService` 中新增 `get_admin_render_job(job_id: str) -> RenderJob`，复用当前详情加载所需关联数据。新增路由：

  ```text
  GET /api/v1/admin/render-jobs/{job_id}
  ```

  使用 `require_admin_token` 鉴权，缺失任务返回 404。

- [x] **Step 4.3: 更新 OpenAPI 契约测试**

  更新 `apps/api/tests/api/test_openapi_contract.py`，确认新增 admin detail path 暴露，且 response schema 为 `RenderJob`。

- [x] **Step 4.4: 更新 API client**

  在 `apps/admin-web/src/api/client.ts` 中让 `getAdminRenderJob(jobId)` 直接调用 `GET /api/v1/admin/render-jobs/{job_id}`，不再通过 `listAdminRenderJobs()` 查找。

- [x] **Step 4.5: 写 UI 契约失败检查**

  扩展 `apps/admin-web/scripts/validate-ui-contract.mjs`，要求：

  - `src/views/render-jobs/index.vue` 包含“创建时间”、“更新时间”、“耗时”、“结果入口”。
  - `src/views/render-jobs/detail.vue` 包含“状态时间线”、“中间产物入口”、“创建时间”、“更新时间”。

- [x] **Step 4.6: 增强任务列表**

  在 `apps/admin-web/src/views/render-jobs/index.vue` 中：

  - 删除“当前 MVP API 未返回创建时间”的旧提示。
  - 增加创建时间、更新时间、耗时列。
  - 增加结果入口列，优先链接第一个可预览资产；没有资产时展示“暂无结果”。
  - 保留状态筛选、失败筛选、详情入口。

- [x] **Step 4.7: 增强任务详情**

  在 `apps/admin-web/src/views/render-jobs/detail.vue` 中：

  - 保留现有基础信息、户型结构预览、失败场景重试、渲染结果预览。
  - 增加创建时间、更新时间、耗时展示。
  - 增加“状态时间线”区域，使用 `created_at`、`updated_at`、任务状态和场景状态派生展示。
  - 增加“中间产物入口”区域，展示 `structure_snapshot.raw_snapshot_url` 和 `floor_plan_snapshot.raw_snapshot_url` 链接；为空时展示“未返回”。
  - 使用独立详情 API 加载，不再从列表查找。

- [x] **Step 4.8: 后端与契约验证**

  运行：

  ```sh
  cd apps/api
  uv run pytest tests/api/test_render_job_routes.py tests/api/test_openapi_contract.py -v
  uv run ruff check app/domains/rendering tests/api/test_render_job_routes.py tests/api/test_openapi_contract.py
  uv run python scripts/export_openapi.py
  cd ../..
  npm --workspace packages/api-client run generate
  npm --workspace packages/api-client run typecheck
  npm run check:openapi-drift
  ```

- [x] **Step 4.9: 管理端验证**

  运行：

  ```sh
  cd apps/admin-web
  npm run validate:ui
  npm run typecheck
  npm run lint
  npm run build
  ```

- [x] **Step 4.10: 浏览器验收**

  在本地后端和管理端 dev server 可用时验收：

  - 任务列表展示创建时间、更新时间、耗时、结果入口。
  - 任务详情通过独立详情 API 渲染。
  - 详情页展示状态时间线和中间产物入口。

  已通过本地后端 `127.0.0.1:8002` 与管理端 `127.0.0.1:4175` 验收，DOM 快照确认列表包含“创建时间 / 更新时间 / 耗时 / 结果入口”，详情包含“状态时间线 / 中间产物入口 / 结构快照 / 户型快照”。

- [x] **Step 4.11: 提交任务改动**

  提交信息建议：

  ```sh
  git commit -m "Enhance admin render job diagnostics flow"
  ```

## 4. 验证方式

- `cd apps/api && uv run pytest tests/api/test_render_job_routes.py tests/api/test_openapi_contract.py -v`
- `cd apps/api && uv run ruff check app/domains/rendering tests/api/test_render_job_routes.py tests/api/test_openapi_contract.py`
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

- 管理端任务详情页将减少一次全量列表依赖，后续任务规模扩大时更稳。
- OpenAPI 和生成类型新增 admin detail path，管理端引用生成类型。
- 本任务不修改数据库结构，不新增 migration，不改变小程序用户侧任务详情接口。
