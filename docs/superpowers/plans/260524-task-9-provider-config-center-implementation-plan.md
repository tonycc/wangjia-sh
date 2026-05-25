# Task 9 外部接入配置中心实施计划

**任务编号:** Task 9

**任务名称:** 外部接入配置中心

**状态:** 已完成

## 1. 目标

在配置中心中补齐 AI 供应商和酷家乐接入配置，支持酷家乐临时样本 / real 模式切换、密钥状态查看、密钥重置和测试连接；任何接口和页面都不得回显密钥明文。

## 2. 涉及文件或模块

- Modify: `apps/api/app/domains/admin/config_schemas.py`
- Modify: `apps/api/app/domains/admin/config_service.py`
- Modify: `apps/api/app/domains/admin/router.py`
- Create: `apps/api/tests/api/test_admin_provider_config_routes.py`
- Modify: `apps/api/tests/api/test_openapi_contract.py`
- Modify: `apps/admin-web/src/api/client.ts`
- Modify: `apps/admin-web/src/router.ts`
- Modify: `apps/admin-web/src/app.vue`
- Create: `apps/admin-web/src/views/config/ai-providers.vue`
- Create: `apps/admin-web/src/views/config/kujiale.vue`
- Modify: `apps/admin-web/scripts/validate-ui-contract.mjs`
- Generate: `packages/api-client/openapi.json`
- Generate: `packages/api-client/src/generated/schema.d.ts`
- Modify: `docs/superpowers/plans/260523-task-web-admin-overall-implementation-plan.md`
- Modify: `docs/superpowers/plans/260524-task-9-provider-config-center-implementation-plan.md`

## 3. 开发步骤

- [x] **Step 9.1: 写外部接入配置 API 失败测试**

  创建 `apps/api/tests/api/test_admin_provider_config_routes.py`，覆盖：

  - `GET /api/v1/admin/config/ai-providers` 返回 AI 渲染模式、base URL、模型、图片参数和 `api_key_configured`，不返回密钥明文。
  - `PATCH /api/v1/admin/config/ai-providers` 可切换 `ai_renderer_mode`、更新 base URL/model/size/quality/output_format/timeout，并可通过 `api_key` 重置密钥状态。
  - `POST /api/v1/admin/config/ai-providers/test` 在 openai 模式未配置密钥时返回失败结果，配置完整后按真实供应商路径测试。
  - `GET/PATCH/POST /api/v1/admin/config/kujiale` 支持酷家乐 mode、app key 状态、app secret 重置和测试连接结果。
  - read-only 管理员不能 PATCH；config-admin 可以 PATCH；PATCH 和 test 写审计，审计 metadata 不包含密钥明文。

- [x] **Step 9.2: 扩展配置 schema**

  在 `apps/api/app/domains/admin/config_schemas.py` 新增：

  - `AdminAiProviderConfig`
  - `UpdateAdminAiProviderConfigRequest`
  - `AdminKujialeConfig`
  - `UpdateAdminKujialeConfigRequest`
  - `ProviderConnectionTestResult`

  约束：

  - 响应只包含 `api_key_configured`、`app_secret_configured` 等状态字段。
  - request 可以带新密钥，response 和审计 metadata 不包含密钥明文。

- [x] **Step 9.3: 扩展配置 service**

  在 `apps/api/app/domains/admin/config_service.py` 新增 key：

  - `ai_providers`
  - `kujiale`

  新增：

  - `get_ai_provider_config()` / `update_ai_provider_config(...)` / `test_ai_provider_connection()`
  - `get_kujiale_config()` / `update_kujiale_config(...)` / `test_kujiale_connection()`

  测试连接第一阶段只做本地可验证状态：

  - 酷家乐临时样本模式返回成功。
  - real/openai 模式必须检查必要密钥状态，否则返回失败结果。
  - 不在测试中访问真实供应商网络。

- [x] **Step 9.4: 接入 API、权限和审计**

  在 `apps/api/app/domains/admin/router.py` 增加：

  - `GET/PATCH/POST /api/v1/admin/config/ai-providers[/test]`
  - `GET/PATCH/POST /api/v1/admin/config/kujiale[/test]`

  GET 任意有效管理员可访问；PATCH/POST test 需要 `config-admin` 或 `super-admin`。

  审计：

  - 配置保存 action: `provider_config.update`
  - 测试连接 action: `provider_config.test`
  - target_id: `ai_providers` 或 `kujiale`
  - metadata 必须只包含模式、字段名、密钥状态和测试结果，不包含密钥值。

- [x] **Step 9.5: 后端验证和 OpenAPI 生成**

  运行：

  ```sh
  cd apps/api
  uv run pytest tests/api/test_admin_provider_config_routes.py tests/api/test_admin_config_routes.py tests/api/test_openapi_contract.py -v
  uv run ruff check app/domains/admin tests/api/test_admin_provider_config_routes.py tests/api/test_openapi_contract.py
  uv run python scripts/export_openapi.py
  cd ../..
  npm --workspace packages/api-client run generate
  npm --workspace packages/api-client run typecheck
  npm run check:openapi-drift
  ```

- [x] **Step 9.6: 管理端 client、路由和侧栏**

  在 `apps/admin-web/src/api/client.ts` 新增 AI 与酷家乐配置读取、保存和测试连接方法。

  更新：

  - `/config/ai-providers`
  - `/config/kujiale`
  - 侧栏「配置中心」仍高亮 `/config/*`。

- [x] **Step 9.7: 新增外部接入配置页**

  创建：

  - `apps/admin-web/src/views/config/ai-providers.vue`
  - `apps/admin-web/src/views/config/kujiale.vue`

  页面必须包含：

  - 密钥状态，不展示密钥明文。
  - 酷家乐临时样本 / real 模式切换。
  - 密钥重置输入框。
  - 保存二次确认。
  - 测试连接按钮和结果展示。

- [x] **Step 9.8: 管理端 UI 验证**

  更新 `apps/admin-web/scripts/validate-ui-contract.mjs`，检查：

  - `AI 供应商`
  - `酷家乐接入`
  - `密钥状态`
  - `测试连接`
  - `二次确认`
  - 不包含密钥明文示例。

  运行：

  ```sh
  cd apps/admin-web
  npm run validate:ui
  npm run typecheck
  npm run lint
  npm run build
  ```

- [x] **Step 9.9: 浏览器验收**

  在本地服务可用时验收：

  - `/config/ai-providers` 和 `/config/kujiale` 可打开。
  - 页面不显示任何密钥明文。
  - 测试连接按钮展示临时样本成功或未配置密钥失败。
  - 通过 API 保存配置后，审计 metadata 不包含密钥明文。

- [x] **Step 9.10: 提交任务改动**

  提交信息建议：

  ```sh
  git commit -m "Add provider configuration management"
  ```

## 4. 验证方式

- `cd apps/api && uv run pytest tests/api/test_admin_provider_config_routes.py tests/api/test_admin_config_routes.py tests/api/test_openapi_contract.py -v`
- `cd apps/api && uv run ruff check app/domains/admin tests/api/test_admin_provider_config_routes.py tests/api/test_openapi_contract.py`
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

- 本任务只提供配置管理和测试连接状态，不把真实供应商调用链切到数据库配置读取。
- 后续可让 worker、酷家乐 adapter 构建逻辑优先读取 `AdminConfig`。
- 密钥当前存入本地配置表，后续生产环境应迁移到专用 Secret Manager 或 KMS。
