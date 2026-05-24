# Task 7 管理端登录、权限与审计基础实施计划

**任务编号:** Task 7

**任务名称:** 管理端登录、权限与审计基础

**状态:** 已完成

## 1. 目标

从固定管理端 token 过渡到可追溯的管理员身份、角色权限和审计事件；支持本地开发登录，并为高风险操作记录默认租户上下文、管理员和目标对象。

## 2. 涉及文件或模块

- Modify: `apps/api/app/db/models.py`
- Create: `apps/api/app/db/migrations/versions/260524_create_admin_auth_audit.py`
- Create/Modify: `apps/api/app/domains/admin/auth.py`
- Create/Modify: `apps/api/app/domains/admin/audit.py`
- Modify: `apps/api/app/domains/admin/router.py`
- Modify: `apps/api/app/core/config.py`
- Modify: `apps/api/app/core/security.py`
- Modify: `apps/api/app/domains/leads/router.py`
- Modify: `apps/api/app/domains/rendering/router.py`
- Modify: `apps/api/app/domains/styles/router.py`
- Create: `apps/api/tests/api/test_admin_auth_routes.py`
- Create: `apps/api/tests/domains/test_admin_audit.py`
- Modify: `apps/api/tests/api/test_lead_routes.py`
- Modify: `apps/api/tests/api/test_scene_retry_routes.py`
- Modify: `apps/api/tests/api/test_style_template_routes.py`
- Modify: `apps/api/tests/api/test_openapi_contract.py`
- Modify: `apps/admin-web/src/api/client.ts`
- Modify: `apps/admin-web/src/router.ts`
- Create: `apps/admin-web/src/views/login/index.vue`
- Modify: `apps/admin-web/src/app.vue`
- Modify: `apps/admin-web/scripts/validate-ui-contract.mjs`
- Generate: `packages/api-client/openapi.json`
- Generate: `packages/api-client/src/generated/schema.d.ts`
- Modify: `docs/superpowers/plans/260523-task-web-admin-overall-implementation-plan.md`
- Modify: `docs/superpowers/plans/260524-task-7-admin-auth-audit-implementation-plan.md`

## 3. 开发步骤

- [x] **Step 7.1: 写管理员登录和权限失败测试**

  创建 `apps/api/tests/api/test_admin_auth_routes.py`，验证：

  - `POST /api/v1/admin/auth/login` 使用本地管理员账号密码返回管理员信息和 session token。
  - `GET /api/v1/admin/auth/me` 使用 session token 返回当前管理员。
  - 无效账号密码返回 401。
  - read-only 管理员可以访问只读接口，但不能执行线索跟进、场景重试和风格模板更新。

  运行：

  ```sh
  cd apps/api
  uv run pytest tests/api/test_admin_auth_routes.py::test_admin_login_returns_session_and_current_admin -v
  ```

  预期：因路由尚不存在失败。

- [x] **Step 7.2: 写审计失败测试**

  创建 `apps/api/tests/domains/test_admin_audit.py`，验证审计服务记录：

  - `tenant_id` 为 `system_default`。
  - `admin_user_id` 为当前管理员。
  - `action`、`target_type`、`target_id`、`metadata` 能被保存。

  运行：

  ```sh
  cd apps/api
  uv run pytest tests/domains/test_admin_audit.py -v
  ```

  预期：因模型和服务尚不存在失败。

- [x] **Step 7.3: 新增数据库模型和迁移**

  在 `apps/api/app/db/models.py` 新增：

  - `AdminUser`: `id`、`tenant_id`、`username`、`password_hash`、`display_name`、`role`、`active`。
  - `AdminSession`: `id`、`tenant_id`、`admin_user_id`、`token_hash`、`expires_at`、`revoked_at`。
  - `AdminAuditEvent`: `id`、`tenant_id`、`admin_user_id`、`action`、`target_type`、`target_id`、`metadata_json`。

  创建 `apps/api/app/db/migrations/versions/260524_create_admin_auth_audit.py`，包含对应表、索引和回滚。

- [x] **Step 7.4: 新增管理员 auth service 和 schema**

  在 `apps/api/app/domains/admin/auth.py` 中新增：

  - 角色集合：`read-only`、`customer-service`、`task-ops`、`config-admin`、`super-admin`。
  - 登录请求和响应 schema。
  - 当前管理员 schema。
  - 会话 token 生成、hash、验证。
  - 本地开发管理员 seed/登录逻辑。
  - 权限检查辅助函数。

- [x] **Step 7.5: 改造 admin 鉴权依赖**

  在 `apps/api/app/core/security.py` 中让 `require_admin_token` 返回可追溯的 `AdminPrincipal`，优先验证 admin session token；保留本地固定 token fallback，仅当 `admin_api_token` 配置存在时可用。新增角色依赖：

  - `require_admin_roles(...)`
  - read-only: 只读。
  - customer-service: 线索跟进。
  - task-ops: 场景重试。
  - config-admin: 风格模板更新。
  - super-admin: 全部操作。

- [x] **Step 7.6: 新增管理员 auth 路由**

  在 `apps/api/app/domains/admin/router.py` 增加：

  - `POST /api/v1/admin/auth/login`
  - `GET /api/v1/admin/auth/me`

  并更新 OpenAPI 契约测试。

- [x] **Step 7.7: 接入权限和审计**

  更新高风险路由：

  - `PATCH /api/v1/admin/leads/{lead_id}` 需要 `customer-service` 或 `super-admin`，成功后记录 `lead.update`。
  - `POST /api/v1/admin/render-scenes/{scene_id}/retry` 需要 `task-ops` 或 `super-admin`，成功后记录 `render_scene.retry`。
  - `PATCH /api/v1/admin/style-templates/{template_id}` 需要 `config-admin` 或 `super-admin`，成功后记录 `style_template.update`。

  只读 admin 路由仍接受任意有效管理员角色。

- [x] **Step 7.8: 后端验证和 OpenAPI 生成**

  运行：

  ```sh
  cd apps/api
  uv run pytest tests/api/test_admin_auth_routes.py tests/domains/test_admin_audit.py tests/api/test_lead_routes.py tests/api/test_scene_retry_routes.py tests/api/test_style_template_routes.py tests/api/test_openapi_contract.py -v
  uv run ruff check app/core/security.py app/domains/admin app/domains/leads/router.py app/domains/rendering/router.py app/domains/styles/router.py tests/api/test_admin_auth_routes.py tests/domains/test_admin_audit.py tests/api/test_lead_routes.py tests/api/test_scene_retry_routes.py tests/api/test_style_template_routes.py tests/api/test_openapi_contract.py
  uv run alembic upgrade head
  uv run python scripts/export_openapi.py
  cd ../..
  npm --workspace packages/api-client run generate
  npm --workspace packages/api-client run typecheck
  npm run check:openapi-drift
  ```

- [x] **Step 7.9: 管理端 client 与登录态**

  在 `apps/admin-web/src/api/client.ts` 中：

  - 新增 `adminLogin()`、`getCurrentAdmin()`。
  - 支持从 `localStorage` 读取 admin session token。
  - 保留 `VITE_ADMIN_API_TOKEN` 静态 token fallback，但不再默认写死 `local-admin-token`。
  - 提供 `setAdminSessionToken()`、`clearAdminSessionToken()`。

- [x] **Step 7.10: 新增登录页和路由守卫**

  创建 `apps/admin-web/src/views/login/index.vue`，提供本地管理员登录表单、错误提示和加载状态。

  更新 `apps/admin-web/src/router.ts`：

  - 增加 `/login` 路由。
  - 无 token 时跳转登录页。
  - 已登录访问 `/login` 时回到 Dashboard。

  更新 `apps/admin-web/src/app.vue`，登录页不展示管理端侧栏 shell。

- [x] **Step 7.11: 管理端 UI 契约与验证**

  更新 `apps/admin-web/scripts/validate-ui-contract.mjs`，增加登录页和路由守卫相关检查。

  运行：

  ```sh
  cd apps/admin-web
  npm run validate:ui
  npm run typecheck
  npm run lint
  npm run build
  ```

- [x] **Step 7.12: 浏览器验收**

  在本地后端和管理端 dev server 可用时验收：

  - 未登录访问 Dashboard 跳转 `/login`。
  - 本地管理员登录成功后进入 Dashboard。
  - Dashboard 和列表类只读页面可访问。
  - 高风险操作由后端审计表记录。

- [x] **Step 7.13: 提交任务改动**

  提交信息建议：

  ```sh
  git commit -m "Add admin auth roles and audit trail"
  ```

## 4. 验证方式

- `cd apps/api && uv run pytest tests/api/test_admin_auth_routes.py tests/domains/test_admin_audit.py tests/api/test_lead_routes.py tests/api/test_scene_retry_routes.py tests/api/test_style_template_routes.py tests/api/test_openapi_contract.py -v`
- `cd apps/api && uv run ruff check app/core/security.py app/domains/admin app/domains/leads/router.py app/domains/rendering/router.py app/domains/styles/router.py tests/api/test_admin_auth_routes.py tests/domains/test_admin_audit.py tests/api/test_lead_routes.py tests/api/test_scene_retry_routes.py tests/api/test_style_template_routes.py tests/api/test_openapi_contract.py`
- `cd apps/api && uv run alembic upgrade head`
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

- 管理端所有 API 请求将优先使用管理员 session token，影响本地开发和浏览器验收流程。
- 高风险操作新增审计写入，后续配置中心和更多运营操作可以复用。
- 新增数据库表和 migration，部署环境需要执行 Alembic upgrade。
- 本任务预留角色权限，但不实现完整后台管理员管理界面。
