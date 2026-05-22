# 任务 O1 最小鉴权 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用最小服务端 token 校验替换用户态接口的 `X-Mock-User-Id` 自报身份，并为管理端 API 增加静态 token 鉴权。

**Architecture:** 后端新增 `app.core.security`，集中处理 session token 签发、用户身份解析和 admin token 校验。用户登录接口继续返回 `AuthSession.session_token`，受保护用户接口通过 `Authorization: Bearer <session_token>` 得到当前用户 ID；管理端接口通过 `Authorization: Bearer <admin_token>` 访问。小程序和管理端只改请求层，不重写页面业务逻辑。

**Tech Stack:** FastAPI dependency、Pydantic settings、pytest、OpenAPI、微信原生小程序 TypeScript、Vue 3 管理端 fetch client。

**状态:** 已完成

---

## 1. 文件范围

- 新增: `apps/api/app/core/security.py`
- 修改: `apps/api/app/core/config.py`
- 修改: `.env.example`
- 修改: `apps/api/app/domains/users/service.py`
- 修改: `apps/api/app/domains/users/router.py`
- 修改: `apps/api/app/domains/quotas/router.py`
- 修改: `apps/api/app/domains/rendering/router.py`
- 修改: `apps/api/app/domains/leads/router.py`
- 修改: `apps/api/app/domains/styles/router.py`
- 修改: `apps/api/tests/api/test_user_quota_routes.py`
- 修改: `apps/api/tests/api/test_wechat_auth_routes.py`
- 修改: `apps/api/tests/api/test_render_job_routes.py`
- 修改: `apps/api/tests/api/test_lead_routes.py`
- 修改: `apps/api/tests/api/test_style_template_routes.py`
- 修改: `apps/api/tests/api/test_scene_retry_routes.py`
- 生成: `packages/api-client/openapi.json`
- 生成: `packages/api-client/src/generated/schema.d.ts`
- 修改: `apps/wechat-miniapp/miniprogram/services/api.ts`
- 修改: `apps/admin-web/src/api/client.ts`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
- 修改: `docs/superpowers/plans/260518-task-O1-最小鉴权-implementation-plan.md`

## 2. 执行步骤

- [x] **步骤 1: 写后端鉴权失败测试**

  在 `apps/api/tests/api/test_user_quota_routes.py` 中把受保护用户接口测试改为使用 `Authorization`，并新增伪造 `X-Mock-User-Id` 不能访问的断言。

  预期命令:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_user_quota_routes.py -v
  ```

  预期结果: 先失败，失败原因是路由仍只接受 `X-Mock-User-Id`。

- [x] **步骤 2: 写管理端鉴权失败测试**

  在 `apps/api/tests/api/test_style_template_routes.py`、`apps/api/tests/api/test_lead_routes.py` 和 `apps/api/tests/api/test_scene_retry_routes.py` 中新增无 admin token 返回 401、正确 token 可访问的测试。

  预期命令:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_style_template_routes.py tests/api/test_lead_routes.py tests/api/test_scene_retry_routes.py -v
  ```

  预期结果: 先失败，失败原因是管理端接口仍未校验 token。

  验证结果（2026-05-18）:

  - `uv run pytest tests/api/test_user_quota_routes.py tests/api/test_style_template_routes.py tests/api/test_lead_routes.py tests/api/test_scene_retry_routes.py -v`: 失败符合预期，14 个失败覆盖 Bearer token 尚未接入、伪造 `X-Mock-User-Id` 仍被接受、管理端接口尚未校验 admin token。

- [x] **步骤 3: 实现最小 security 边界**

  新增 `apps/api/app/core/security.py`:

  - `create_session_token(user_id, token_kind="mock" | "wechat")`
  - `get_current_user_id(...)`
  - `require_admin_token(...)`

  修改 `Settings` 增加:

  - `admin_api_token: str = "local-admin-token"`

  本任务使用当前已有的确定性 session token 格式，不引入 JWT 依赖。

- [x] **步骤 4: 改造后端路由依赖**

  用户态路由:

  - `/api/v1/users/me/phone`
  - `/api/v1/users/me/phone/wechat`
  - `/api/v1/quotas/me/today`
  - `/api/v1/render-jobs`
  - `/api/v1/render-jobs/{job_id}`
  - `/api/v1/users/me/render-jobs`
  - `/api/v1/render-jobs/{job_id}/leads`

  全部改为依赖 `get_current_user_id`。

  管理端路由:

  - `/api/v1/admin/render-jobs`
  - `/api/v1/admin/render-scenes/{scene_id}/retry`
  - `/api/v1/admin/leads`
  - `/api/v1/admin/style-templates/{template_id}`
  - `/api/v1/admin/users`

  全部增加 `require_admin_token` 依赖。

  验证结果（2026-05-18）:

  - `uv run pytest tests/api/test_user_quota_routes.py tests/api/test_wechat_auth_routes.py tests/api/test_render_job_routes.py tests/api/test_user_render_job_routes.py tests/api/test_lead_routes.py tests/api/test_style_template_routes.py tests/api/test_scene_retry_routes.py tests/api/test_openapi_contract.py -v`: 通过，`40 passed`。

- [x] **步骤 5: 导出 OpenAPI 并生成 API client**

  执行:

  ```sh
  cd apps/api
  uv run python scripts/export_openapi.py
  cd ../../packages/api-client
  npm run generate
  npm run typecheck
  ```

  验证结果（2026-05-18）:

  - `uv run python scripts/export_openapi.py`: 通过，已更新 `packages/api-client/openapi.json`。
  - `npm run generate`: 通过，已更新 `packages/api-client/src/generated/schema.d.ts`。
  - `npm run typecheck`: 通过。

- [x] **步骤 6: 改造小程序请求层**

  修改 `apps/wechat-miniapp/miniprogram/services/api.ts`，`auth: true` 时写入:

  ```ts
  header.Authorization = `Bearer ${requireSession().session_token}`;
  ```

  不再发送 `X-Mock-User-Id`。

- [x] **步骤 7: 改造管理端请求层**

  修改 `apps/admin-web/src/api/client.ts`，从 `VITE_ADMIN_API_TOKEN` 读取 token；存在 token 时发送:

  ```ts
  Authorization: `Bearer ${ADMIN_API_TOKEN}`;
  ```

  本地默认 token 为 `local-admin-token`。

  验证结果（2026-05-18）:

  - `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
  - `npm --prefix apps/admin-web run typecheck`: 通过。
  - `rg -n "X-Mock-User-Id" apps/wechat-miniapp apps/admin-web packages/api-client/openapi.json packages/api-client/src/generated/schema.d.ts apps/api/app`: 无结果。

- [x] **步骤 8: 运行验证**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_user_quota_routes.py tests/api/test_wechat_auth_routes.py tests/api/test_render_job_routes.py tests/api/test_lead_routes.py tests/api/test_style_template_routes.py tests/api/test_scene_retry_routes.py tests/api/test_openapi_contract.py -v
  uv run ruff check app/core app/domains/users app/domains/quotas app/domains/rendering app/domains/leads app/domains/styles tests/api/test_user_quota_routes.py tests/api/test_wechat_auth_routes.py tests/api/test_render_job_routes.py tests/api/test_lead_routes.py tests/api/test_style_template_routes.py tests/api/test_scene_retry_routes.py
  cd ../..
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  npm --prefix apps/admin-web run typecheck
  npm --prefix apps/admin-web run lint
  git diff --check
  ```

  验证结果（2026-05-18）:

  - `uv run pytest tests/api/test_user_quota_routes.py tests/api/test_wechat_auth_routes.py tests/api/test_render_job_routes.py tests/api/test_user_render_job_routes.py tests/api/test_lead_routes.py tests/api/test_style_template_routes.py tests/api/test_scene_retry_routes.py tests/api/test_openapi_contract.py -v`: 通过，`40 passed`。
  - `uv run ruff check app/core app/domains/users app/domains/quotas app/domains/rendering app/domains/leads app/domains/styles tests/api/test_user_quota_routes.py tests/api/test_wechat_auth_routes.py tests/api/test_render_job_routes.py tests/api/test_user_render_job_routes.py tests/api/test_lead_routes.py tests/api/test_style_template_routes.py tests/api/test_scene_retry_routes.py`: 通过。
  - `npm --prefix packages/api-client run typecheck`: 通过。
  - `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
  - `npm --prefix apps/wechat-miniapp run lint`: 通过。
  - `npm --prefix apps/admin-web run typecheck`: 通过。
  - `npm --prefix apps/admin-web run lint`: 通过。
  - `git diff --check`: 通过。

- [x] **步骤 9: 更新计划状态**

  验证通过后更新:

  - `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
  - `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
  - `docs/superpowers/plans/260518-task-O1-最小鉴权-implementation-plan.md`

  将 O1 标记为 `已完成`，并将 O2 标记为 `未开始（下一项）`。

  更新结果（2026-05-18）:

  - 主实施计划已记录 O1 完成状态和 O2 下一项状态。
  - 后 MVP 系统优化总计划已记录 O1 完成状态和验证结果。
  - 本任务级计划已记录所有步骤完成和验证结果。
