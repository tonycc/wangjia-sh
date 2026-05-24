# Task 8 配置中心第一阶段实施计划

**任务编号:** Task 8

**任务名称:** 配置中心第一阶段

**状态:** 已完成

## 1. 目标

落地单租户阶段的管理端配置中心，支持免费额度、渲染策略和运营开关的读取与保存；所有配置归属默认租户 `system_default`，保存动作需要 `config-admin` 或 `super-admin` 权限并写入审计。

## 2. 涉及文件或模块

- Modify: `apps/api/app/db/models.py`
- Create: `apps/api/app/db/migrations/versions/260524_create_admin_configs.py`
- Create: `apps/api/app/domains/admin/config_schemas.py`
- Create: `apps/api/app/domains/admin/config_service.py`
- Modify: `apps/api/app/domains/admin/router.py`
- Create: `apps/api/tests/api/test_admin_config_routes.py`
- Modify: `apps/api/tests/api/test_openapi_contract.py`
- Modify: `apps/admin-web/src/api/client.ts`
- Modify: `apps/admin-web/src/router.ts`
- Modify: `apps/admin-web/src/app.vue`
- Create: `apps/admin-web/src/views/config/quota.vue`
- Create: `apps/admin-web/src/views/config/rendering.vue`
- Create: `apps/admin-web/src/views/config/feature-flags.vue`
- Modify: `apps/admin-web/scripts/validate-ui-contract.mjs`
- Generate: `packages/api-client/openapi.json`
- Generate: `packages/api-client/src/generated/schema.d.ts`
- Modify: `docs/superpowers/plans/260523-task-web-admin-overall-implementation-plan.md`
- Modify: `docs/superpowers/plans/260524-task-8-admin-config-center-implementation-plan.md`

## 3. 开发步骤

- [x] **Step 8.1: 写配置中心 API 失败测试**

  创建 `apps/api/tests/api/test_admin_config_routes.py`，覆盖：

  - `GET /api/v1/admin/config/quota` 返回默认租户免费额度配置。
  - `PATCH /api/v1/admin/config/quota` 保存 `daily_free_quota` 并写入审计。
  - `GET/PATCH /api/v1/admin/config/rendering` 支持 `render_job_queue_backend`、`ai_renderer_mode`、`render_job_expire_after_minutes`、`render_job_expiry_check_interval_seconds`。
  - `GET/PATCH /api/v1/admin/config/feature-flags` 支持 `consult_lead_enabled`、`render_retry_enabled`、`wechat_subscribe_message_enabled`。
  - `read-only` 管理员不能保存配置，`config-admin` 可以保存。

  运行：

  ```sh
  cd apps/api
  uv run pytest tests/api/test_admin_config_routes.py -v
  ```

  预期：因配置模型、服务和路由尚不存在失败。

- [x] **Step 8.2: 新增配置存储模型和迁移**

  在 `apps/api/app/db/models.py` 新增 `AdminConfig`：

  - `id: str`
  - `tenant_id: str`
  - `key: str`
  - `value_json: dict`
  - `updated_by_admin_user_id: str | None`

  创建 `apps/api/app/db/migrations/versions/260524_create_admin_configs.py`，包含：

  - 表 `admin_configs`
  - 唯一约束 `tenant_id + key`
  - 索引 `tenant_id + key`
  - `updated_by_admin_user_id` 外键到 `admin_users.id`

- [x] **Step 8.3: 新增配置 schema 和 service**

  创建 `apps/api/app/domains/admin/config_schemas.py`：

  - `AdminQuotaConfig`
  - `UpdateAdminQuotaConfigRequest`
  - `AdminRenderingConfig`
  - `UpdateAdminRenderingConfigRequest`
  - `AdminFeatureFlagsConfig`
  - `UpdateAdminFeatureFlagsConfigRequest`

  创建 `apps/api/app/domains/admin/config_service.py`：

  - 默认配置 key: `quota`、`rendering`、`feature_flags`
  - `get_quota_config()` / `update_quota_config(...)`
  - `get_rendering_config()` / `update_rendering_config(...)`
  - `get_feature_flags_config()` / `update_feature_flags_config(...)`
  - 更新时保留未提交字段，写入 `updated_by_admin_user_id` 并返回最新 schema。

- [x] **Step 8.4: 接入配置 API、权限和审计**

  在 `apps/api/app/domains/admin/router.py` 增加：

  - `GET /api/v1/admin/config/quota`
  - `PATCH /api/v1/admin/config/quota`
  - `GET /api/v1/admin/config/rendering`
  - `PATCH /api/v1/admin/config/rendering`
  - `GET /api/v1/admin/config/feature-flags`
  - `PATCH /api/v1/admin/config/feature-flags`

  读取接口接受任意有效管理员；保存接口使用 `require_admin_roles("config-admin")`，并写入审计：

  - action: `admin_config.update`
  - target_type: `admin_config`
  - target_id: `quota` / `rendering` / `feature_flags`
  - metadata: 保存的字段和值

- [x] **Step 8.5: 后端验证和 OpenAPI 生成**

  运行：

  ```sh
  cd apps/api
  uv run pytest tests/api/test_admin_config_routes.py tests/api/test_admin_auth_routes.py tests/api/test_openapi_contract.py -v
  uv run ruff check app/domains/admin app/core/security.py tests/api/test_admin_config_routes.py tests/api/test_openapi_contract.py
  AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-task8-config-center.db uv run alembic upgrade head
  uv run python scripts/export_openapi.py
  cd ../..
  npm --workspace packages/api-client run generate
  npm --workspace packages/api-client run typecheck
  npm run check:openapi-drift
  ```

- [x] **Step 8.6: 管理端 API client 与路由**

  在 `apps/admin-web/src/api/client.ts` 新增：

  - `getAdminQuotaConfig()` / `updateAdminQuotaConfig(...)`
  - `getAdminRenderingConfig()` / `updateAdminRenderingConfig(...)`
  - `getAdminFeatureFlagsConfig()` / `updateAdminFeatureFlagsConfig(...)`

  更新 `apps/admin-web/src/router.ts`：

  - `/config/quota`
  - `/config/rendering`
  - `/config/feature-flags`

  更新 `apps/admin-web/src/app.vue`：

  - 侧栏增加「配置中心」
  - 当前路径 `/config/*` 时高亮配置入口
  - 增加配置页标题和副标题。

- [x] **Step 8.7: 新增三类配置页**

  创建：

  - `apps/admin-web/src/views/config/quota.vue`
  - `apps/admin-web/src/views/config/rendering.vue`
  - `apps/admin-web/src/views/config/feature-flags.vue`

  每个页面包含：

  - 当前配置读取 loading/error 状态。
  - 表单控件。
  - 保存前 `ElMessageBox.confirm(...)` 二次确认。
  - 保存成功 `ElMessage.success(...)`。

- [x] **Step 8.8: 管理端 UI 契约与验证**

  更新 `apps/admin-web/scripts/validate-ui-contract.mjs`，增加配置中心入口、三类配置页和二次确认关键片段。

  运行：

  ```sh
  cd apps/admin-web
  npm run validate:ui
  npm run typecheck
  npm run lint
  npm run build
  ```

- [x] **Step 8.9: 浏览器验收**

  在本地后端和管理端 dev server 可用时验收：

  - `/config/quota` 可读取默认额度配置。
  - `/config/rendering` 可读取渲染策略配置。
  - `/config/feature-flags` 可读取运营开关配置。
  - 保存动作出现二次确认。
  - 保存成功后页面显示最新配置，后端审计表存在 `admin_config.update` 事件。

- [x] **Step 8.10: 提交任务改动**

  提交信息建议：

  ```sh
  git commit -m "Add admin configuration center"
  ```

## 4. 验证方式

- `cd apps/api && uv run pytest tests/api/test_admin_config_routes.py tests/api/test_admin_auth_routes.py tests/api/test_openapi_contract.py -v`
- `cd apps/api && uv run ruff check app/domains/admin app/core/security.py tests/api/test_admin_config_routes.py tests/api/test_openapi_contract.py`
- `cd apps/api && AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-task8-config-center.db uv run alembic upgrade head`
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

- 后续 Task 9 可以从配置中心读取外部供应商模式、AI 模型和酷家乐配置。
- 后续可以让小程序渲染链路读取 `feature_flags`，本任务先完成管理端可配置和可审计闭环。
- 新增数据库表和 migration，部署环境需要执行 Alembic upgrade。
- 保存接口需要 `config-admin` 或 `super-admin` 权限；普通只读管理员只能查看配置。
