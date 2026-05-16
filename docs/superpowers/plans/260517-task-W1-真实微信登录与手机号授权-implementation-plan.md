# 任务 W1: 真实微信登录与手机号授权实施计划

状态: 已完成

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将当前微信端 mock 登录和手动手机号绑定升级为真实微信登录 code 换系统 session、真实手机号授权绑定，并保留本地 mock 降级路径。

**Architecture:** 后端新增微信集成边界，测试中使用可注入 mock client，不访问真实微信网络。FastAPI schema 和路由是 API 契约源，OpenAPI 导出后生成 `packages/api-client` 类型。小程序通过 `wx.login` 和手机号授权按钮拿到 code，再调用后端接口；mock 模式继续走现有接口，方便本地开发。

**Tech Stack:** FastAPI、Pydantic v2、SQLAlchemy、pytest、OpenAPI、微信原生小程序 TypeScript、`wx.login`、手机号授权按钮、`wx.request`。

---

## 涉及文件或模块

- 修改: `apps/api/app/core/config.py`
- 修改: `.env.example`
- 修改: `apps/api/app/domains/users/schemas.py`
- 修改: `apps/api/app/domains/users/router.py`
- 修改: `apps/api/app/domains/users/service.py`
- 新增: `apps/api/app/integrations/wechat/__init__.py`
- 新增: `apps/api/app/integrations/wechat/client.py`
- 新增: `apps/api/tests/api/test_wechat_auth_routes.py`
- 修改: `packages/api-client/openapi.json`
- 生成: `packages/api-client/src/generated/schema.d.ts`
- 修改: `apps/wechat-miniapp/miniprogram/services/api.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/login/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/login/index.wxml`
- 修改: `apps/wechat-miniapp/miniprogram/pages/phone-bind/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/phone-bind/index.wxml`
- 修改: `apps/wechat-miniapp/miniprogram/pages/phone-bind/index.wxss`
- 修改: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`
- 修改: `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md`
- 修改: `docs/project-progress.md`

## 上下游影响

- 上游依赖: 微信小程序提供的登录 code 和手机号授权 code；后端通过微信集成边界换取 openid 与手机号。
- 下游影响: 小程序登录页、手机号绑定页、后续所有需要 session 的业务页。
- API 契约影响: 新增 `POST /api/v1/auth/wechat-login` 和 `POST /api/v1/users/me/phone/wechat`；保留现有 mock 接口。
- 数据库影响: 不新增表，不新增 migration；继续复用 `users.openid` 和 `users.phone`。
- 安全影响: 不提交真实 AppID、AppSecret 或手机号样例明文；手机号只通过微信 code 交换或本地 mock 模式手动输入。

## 开发步骤

- [x] **步骤 1: 建立 W1 分支和基线验证**

  从 `main` 创建本地分支:

  ```sh
  git switch -c codex/w1-wechat-auth
  ```

  运行现有基线验证:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_user_quota_routes.py -v
  cd ../..
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

  预期: 当前基线通过。

- [x] **步骤 2: 编写失败的后端契约测试**

  新增 `apps/api/tests/api/test_wechat_auth_routes.py`，覆盖以下行为:

  - `POST /api/v1/auth/wechat-login` 接收 `{"code": "login-code-001"}` 返回 `user_id` 和 `session_token`，且 `session_token` 使用 `wechat-session:` 前缀。
  - 同一个 code 映射到同一个 openid 时，多次调用复用同一个用户。
  - 微信登录 code 交换失败时返回 `400`，响应 `detail` 为 `微信登录失败`。
  - `POST /api/v1/users/me/phone/wechat` 需要 `X-Mock-User-Id`，接收 `{"code": "phone-code-001"}` 后绑定手机号。
  - 手机号 code 交换失败时返回 `400`，响应 `detail` 为 `手机号授权失败`。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_wechat_auth_routes.py -v
  ```

  预期: 失败，原因是微信登录和手机号授权路由不存在。

- [x] **步骤 3: 实现微信集成 client 边界**

  新增 `apps/api/app/integrations/wechat/client.py`:

  - `WechatLoginIdentity(openid: str, unionid: str | None = None)`
  - `WechatPhoneIdentity(phone: str)`
  - `WechatClientError`
  - `WechatClient.exchange_login_code(code: str)`
  - `WechatClient.exchange_phone_code(code: str)`
  - `MockWechatClient`，测试和本地 mock 模式可通过固定 code 返回固定身份。

  `apps/api/app/core/config.py` 新增:

  - `wechat_app_id: str | None = None`
  - `wechat_app_secret: str | None = None`
  - `wechat_mock_mode: bool = True`

- [x] **步骤 4: 扩展用户 schema 和 service**

  `apps/api/app/domains/users/schemas.py` 新增:

  - `WechatLoginRequest(code: str)`
  - `WechatPhoneBindRequest(code: str)`

  `AuthSession` 新增:

  - `phone_bound: bool = False`

  `UserService` 新增:

  - `wechat_login(openid: str) -> AuthSession`
  - `bind_wechat_phone(user_id: str, phone: str) -> CurrentUser`

  现有 `mock_wechat_login` 继续返回兼容的 `AuthSession`，并正确设置 `phone_bound`。

- [x] **步骤 5: 添加微信登录和手机号授权路由**

  `apps/api/app/domains/users/router.py` 新增:

  - `POST /api/v1/auth/wechat-login`
  - `POST /api/v1/users/me/phone/wechat`

  路由通过依赖注入获取微信 client。测试中覆盖依赖替换，真实网络调用不进入测试。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_wechat_auth_routes.py -v
  uv run pytest tests/api/test_user_quota_routes.py -v
  ```

  预期: 通过。

- [x] **步骤 6: 导出 OpenAPI 并生成 API client**

  执行:

  ```sh
  cd apps/api
  uv run python scripts/export_openapi.py
  cd ../../packages/api-client
  npm run generate
  npm run typecheck
  ```

  预期:

  - `packages/api-client/openapi.json` 包含 `/api/v1/auth/wechat-login` 和 `/api/v1/users/me/phone/wechat`。
  - `packages/api-client/src/generated/schema.d.ts` 包含 `WechatLoginRequest` 和 `WechatPhoneBindRequest`。

- [x] **步骤 7: 扩展小程序 API service**

  `apps/wechat-miniapp/miniprogram/services/api.ts` 新增:

  - `wechatLogin(code: string): Promise<AuthSession>`
  - `bindWechatPhone(code: string): Promise<BindPhoneResponse>`
  - `WECHAT_AUTH_MODE: "mock" | "real"` 本地常量，W2 会再迁移到统一 `config/env.ts`。

  保留:

  - `mockWechatLogin`
  - `bindPhone`

- [x] **步骤 8: 改造登录页**

  `apps/wechat-miniapp/miniprogram/pages/login/index.ts`:

  - mock 模式继续调用 `mockWechatLogin()`。
  - real 模式调用 `wx.login`，拿到 `code` 后调用 `wechatLogin(code)`。
  - 登录成功后若 `session.phone_bound` 为 `true`，进入 `/pages/plan-search/index`；否则进入 `/pages/phone-bind/index`。
  - `wx.login` 失败时展示 `微信登录失败，请稍后重试`。

  `index.wxml`:

  - 按当前高保真设计保留“微信快捷登录”按钮。
  - 不展示 openid、session、接口路径或技术状态。

- [x] **步骤 9: 改造手机号绑定页**

  `apps/wechat-miniapp/miniprogram/pages/phone-bind/index.wxml`:

  - real 模式展示 `open-type="getPhoneNumber"` 的手机号授权按钮。
  - mock 模式展示手动手机号输入框。

  `index.ts`:

  - `handleGetPhoneNumber` 读取 `event.detail.code`，调用 `bindWechatPhone(code)`。
  - 用户拒绝授权时展示 `需要授权手机号后继续`。
  - mock 模式继续使用 `handleSubmit` 手动绑定手机号。

- [x] **步骤 10: 更新小程序 UI 契约验证**

  `apps/wechat-miniapp/scripts/validate-ui-contract.mjs` 增加检查:

  - 登录页包含 `微信快捷登录`。
  - 手机号绑定页包含手机号授权入口。
  - C 端页面不出现 `openid`、`session_token`、接口路径、`AppSecret`、真实密钥。
  - mock 手动手机号输入仅允许绑定页出现，并带有 mock 模式说明。

- [x] **步骤 11: 自动验证**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_wechat_auth_routes.py -v
  uv run pytest tests/api/test_user_quota_routes.py -v
  uv run ruff check app tests
  cd ../..
  npm --prefix packages/api-client run typecheck
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

- [x] **步骤 12: 更新计划和进度文档**

  验证通过后:

  - 将本计划状态改为 `已完成`。
  - 将 `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md` 中 W1 状态改为 `已完成`。
  - 在 `docs/project-progress.md` 记录 W1 完成内容和验证结果。

## 验证方式

- 后端单测: `uv run pytest tests/api/test_wechat_auth_routes.py -v`
- 后端回归: `uv run pytest tests/api/test_user_quota_routes.py -v`
- 后端 lint: `uv run ruff check app tests`
- API client: `npm --prefix packages/api-client run typecheck`
- 小程序校验: `validate:project`、`validate:ui`、`typecheck`、`lint`
- 空白检查: `git diff --check`

## 风险与约束

- 本任务不接入真实微信网络测试；真实 AppID、AppSecret 和微信后台配置需要部署环境单独提供。
- 微信手机号授权能力依赖微信开发者工具和真实小程序账号权限；本地验收以 mock 模式和代码路径检查为主，真实模式需要用户在微信开发者工具中完成。
- W2 会继续把当前临时 `WECHAT_AUTH_MODE` 迁移到统一环境配置，本任务只做最小可用边界。
