# Task 5 用户详情与用户运营实施计划

**任务编号:** Task 5

**任务名称:** 用户详情与用户运营

**状态:** 已完成

## 1. 目标

补齐管理端用户详情能力，运营可以从用户列表进入单个用户详情，查看手机号绑定状态、今日额度、最近渲染任务和最近咨询线索；手机号和 openid 保持脱敏或摘要展示。

## 2. 涉及文件或模块

- Modify: `apps/api/app/domains/users/schemas.py`
- Modify: `apps/api/app/domains/users/service.py`
- Modify: `apps/api/app/domains/users/router.py`
- Modify: `apps/api/tests/api/test_user_quota_routes.py`
- Modify: `apps/api/tests/api/test_openapi_contract.py`
- Modify: `apps/admin-web/src/api/client.ts`
- Modify: `apps/admin-web/src/router.ts`
- Modify: `apps/admin-web/src/app.vue`
- Modify: `apps/admin-web/src/views/users/index.vue`
- Create: `apps/admin-web/src/views/users/detail.vue`
- Modify: `apps/admin-web/scripts/validate-ui-contract.mjs`
- Generate: `packages/api-client/openapi.json`
- Generate: `packages/api-client/src/generated/schema.d.ts`
- Modify: `docs/superpowers/plans/260523-task-web-admin-overall-implementation-plan.md`
- Modify: `docs/superpowers/plans/260523-task-5-user-detail-operations-implementation-plan.md`

## 3. 开发步骤

- [x] **Step 5.1: 写后端失败测试**

  在 `apps/api/tests/api/test_user_quota_routes.py` 增加管理端用户详情测试，验证：

  - `GET /api/v1/admin/users/{user_id}` 使用 admin token 返回用户基础信息、`phone_bound`、`quota`、`recent_render_jobs`、`recent_leads`。
  - 最近任务只包含该用户任务。
  - 最近线索只包含该用户线索，手机号脱敏。
  - 缺失 admin token 返回 401。
  - 不存在用户返回 404。

  运行：

  ```sh
  cd apps/api
  uv run pytest tests/api/test_user_quota_routes.py::test_admin_user_detail_route_returns_quota_jobs_and_leads -v
  ```

  预期：因路由尚不存在失败。

- [x] **Step 5.2: 新增后端用户详情 schema 与 service**

  在 `apps/api/app/domains/users/schemas.py` 增加 `AdminUserDetail`，包含：

  - `id`
  - `openid`
  - `phone`
  - `phone_bound`
  - `quota`
  - `recent_render_jobs`
  - `recent_leads`

  在 `UserService` 中新增 `get_admin_user_detail(user_id: str) -> AdminUserDetail`，复用已有脱敏逻辑，并查询该用户最近 5 条渲染任务和最近 5 条线索。

- [x] **Step 5.3: 新增后端详情路由**

  在 `apps/api/app/domains/users/router.py` 新增：

  ```text
  GET /api/v1/admin/users/{user_id}
  ```

  使用 `require_admin_token` 鉴权，用户不存在时返回 404。

- [x] **Step 5.4: 更新 OpenAPI 契约测试**

  更新 `apps/api/tests/api/test_openapi_contract.py`，确认新增 admin user detail path 暴露，response schema 为 `AdminUserDetail`，且组件 schema 包含 `AdminUserDetail`。

- [x] **Step 5.5: 更新 API client 与生成类型**

  在 `apps/admin-web/src/api/client.ts` 中新增 `AdminUserDetail` 类型和 `getAdminUser(userId)`，调用：

  ```text
  GET /api/v1/admin/users/{user_id}
  ```

  通过 OpenAPI export 和生成脚本更新 `packages/api-client`。

- [x] **Step 5.6: 用户列表接入详情入口**

  在 `apps/admin-web/src/views/users/index.vue` 中：

  - 将用户 ID 渲染为详情链接。
  - 增加“查看详情”操作入口。
  - 保留搜索、openid 摘要、手机号脱敏和绑定状态。
  - 删除“剩余额度 MVP 未接入”占位文案，改为引导进入详情查看额度。

- [x] **Step 5.7: 新增用户详情页**

  创建 `apps/admin-web/src/views/users/detail.vue`，展示：

  - 用户基础信息：用户 ID、openid 摘要、手机号脱敏、绑定状态。
  - 额度信息：今日限制、已用、剩余。
  - 最近渲染任务：任务 ID、状态、户型、风格、完成/失败、创建时间，并链接到任务详情。
  - 最近咨询线索：线索 ID、手机号脱敏、城市、跟进状态，并链接到线索详情。
  - 加载失败提示、返回列表按钮。

- [x] **Step 5.8: 更新路由、页面元信息和 UI 契约**

  在 `apps/admin-web/src/router.ts` 增加 `/users/:userId` 路由；在 `apps/admin-web/src/app.vue` 增加用户详情页 meta 和 active path 处理；在 `apps/admin-web/scripts/validate-ui-contract.mjs` 增加用户列表与详情的必需文案检查。

- [x] **Step 5.9: 后端与契约验证**

  运行：

  ```sh
  cd apps/api
  uv run pytest tests/api/test_user_quota_routes.py tests/api/test_openapi_contract.py -v
  uv run ruff check app/domains/users tests/api/test_user_quota_routes.py tests/api/test_openapi_contract.py
  uv run python scripts/export_openapi.py
  cd ../..
  npm --workspace packages/api-client run generate
  npm --workspace packages/api-client run typecheck
  npm run check:openapi-drift
  ```

- [x] **Step 5.10: 管理端验证**

  运行：

  ```sh
  cd apps/admin-web
  npm run validate:ui
  npm run typecheck
  npm run lint
  npm run build
  ```

- [x] **Step 5.11: 浏览器验收**

  在本地后端和管理端 dev server 可用时验收：

  - 用户列表可以进入用户详情。
  - 用户详情展示手机号绑定状态、今日额度、最近任务和最近线索。
  - 最近任务和线索链接可进入对应详情页。

  已通过本地后端 `127.0.0.1:8002` 与管理端 `127.0.0.1:4175` 验收，DOM 快照确认 `/users` 包含详情入口，`/users/e95408f1-9c28-4d55-914f-d8c6894fec98` 包含“今日额度 / 最近渲染任务 / 最近咨询线索”，并展示任务与线索详情链接。

- [x] **Step 5.12: 提交任务改动**

  提交信息建议：

  ```sh
  git commit -m "Add admin user detail operations view"
  ```

## 4. 验证方式

- `cd apps/api && uv run pytest tests/api/test_user_quota_routes.py tests/api/test_openapi_contract.py -v`
- `cd apps/api && uv run ruff check app/domains/users tests/api/test_user_quota_routes.py tests/api/test_openapi_contract.py`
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

- 新增管理端用户详情 API 和生成类型，管理端用户详情页直接依赖该接口。
- 本任务不修改数据库结构，不新增 migration。
- 最近任务和最近线索仅做运营查看，不改变渲染任务、线索或额度状态。
