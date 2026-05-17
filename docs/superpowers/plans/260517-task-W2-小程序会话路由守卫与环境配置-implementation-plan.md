# 任务 W2: 小程序会话、路由守卫与环境配置实施计划

状态: 已完成

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将小程序 API 地址、微信登录模式、轮询参数集中到环境配置，并补齐 session 服务、过期处理和业务页面路由守卫。

**Architecture:** 小程序新增 `config/env.ts` 作为当前阶段的前端环境入口，`services/session.ts` 统一管理登录态、手机号绑定态和页面守卫。`services/api.ts` 只负责 HTTP 请求和业务 API 方法，不再硬编码 API base URL 或直接维护 session 存储细节。页面入口通过 session helper 做最小守卫，不改变现有 UI 和业务流程。

**Tech Stack:** 微信原生小程序 TypeScript、WXML、WXSS、`wx.request`、本地 storage、现有 OpenAPI 生成类型、Node 校验脚本。

---

## 涉及文件或模块

- 新增: `apps/wechat-miniapp/miniprogram/config/env.ts`
- 新增: `apps/wechat-miniapp/miniprogram/services/session.ts`
- 修改: `apps/wechat-miniapp/miniprogram/services/api.ts`
- 修改: `apps/wechat-miniapp/miniprogram/app.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/login/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/phone-bind/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/plan-search/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/style-select/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-wait/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/lead-submit/index.ts`
- 修改: `apps/wechat-miniapp/scripts/validate-project-config.mjs`
- 修改: `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md`
- 修改: `docs/project-progress.md`

## 上下游影响

- 上游依赖: W1 已完成的 `AuthSession.phone_bound`、真实微信登录和手机号授权接口。
- 下游影响: 所有需要登录态的业务页面，后续 W3 协议页和 W4 任务中心会复用 session 服务。
- API 契约影响: 不新增后端接口，不修改 OpenAPI，不生成 API client。
- 数据库影响: 无数据库 schema 变更，无 migration。
- 本地真实测试影响: 当前工作区已将小程序 `WECHAT_AUTH_MODE` 临时改为 `real` 并配置真实 AppID；W2 会将该模式迁移到 `config/env.ts`，不回退真实测试配置。
- 安全影响: 不写入 AppSecret、订阅消息模板 ID 或其他真实密钥；`apps/api/.env` 仍保持 git ignore。

## 开发步骤

- [x] **步骤 1: 建立 W2 分支并记录基线**

  当前分支应为:

  ```sh
  git branch --show-current
  ```

  预期: `codex/w2-miniapp-session-env`。

  运行基线验证:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

  预期: 当前真实测试改动不阻断基线验证。如 `project.config.json` 因微信开发者工具追加 `libVersion` 缺少末尾换行导致 `git diff --check` 失败，先只补末尾换行，不回退 AppID。

- [x] **步骤 2: 先更新项目校验，制造 W2 预期失败**

  修改 `apps/wechat-miniapp/scripts/validate-project-config.mjs`，新增检查:

  - `miniprogram/config/env.ts` 必须存在。
  - `env.ts` 必须包含 `apiBaseUrl`、`wechatAuthMode`、`pollingIntervalMs`、`renderWaitBudgetMs`。
  - `miniprogram/services/api.ts` 不得再直接出现 `http://127.0.0.1:8000`。
  - `plan-search`、`style-select`、`render-wait`、`render-result`、`lead-submit` 页面脚本必须调用 `requirePhoneBound` 或 `guardProtectedPage`。

  运行:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  ```

  预期: 失败，原因是 `config/env.ts` 和页面守卫尚未实现。

- [x] **步骤 3: 新增环境配置**

  新增 `apps/wechat-miniapp/miniprogram/config/env.ts`:

  ```ts
  export type WechatAuthMode = "mock" | "real";

  export const env = {
    apiBaseUrl: "http://127.0.0.1:8000",
    pollingIntervalMs: 3000,
    renderWaitBudgetMs: 120000,
    wechatAuthMode: "real" as WechatAuthMode,
  } as const;
  ```

  说明: `wechatAuthMode` 先保留当前真实测试值 `real`；如需回到本地 mock，只改此处为 `mock`。

- [x] **步骤 4: 新增 session 服务**

  新增 `apps/wechat-miniapp/miniprogram/services/session.ts`，集中提供:

  - `getSession()`
  - `saveSession(session)`
  - `clearSession()`
  - `isSessionExpired(session)`
  - `requireLogin()`
  - `requirePhoneBound()`
  - `guardProtectedPage()`

  设计约束:

  - 继续兼容 W1 已存储的原始 `AuthSession`。
  - 新保存 session 时附带本地 `saved_at` 时间戳。
  - session 超过 7 天按过期处理，并清理本地 session。
  - `requireLogin()` 缺失或过期时跳转 `/pages/login/index`。
  - `requirePhoneBound()` 未绑定手机号时跳转 `/pages/phone-bind/index`。

- [x] **步骤 5: 收敛 API service**

  修改 `apps/wechat-miniapp/miniprogram/services/api.ts`:

  - 从 `config/env.ts` 读取 `env.apiBaseUrl`。
  - 移除 `API_BASE_URL` 和 `WECHAT_AUTH_MODE` 常量。
  - 从 `services/session.ts` 导入并复用 `getSession`、`saveSession`、`clearSession`、`requireLogin`。
  - 保留 `mockWechatLogin`、`wechatLogin`、`bindPhone`、`bindWechatPhone` 等业务 API 方法。
  - `requireSession()` 报错文案从 `请先完成模拟登录` 改为 `请先登录`。

- [x] **步骤 6: 调整登录页和手机号绑定页**

  修改 `apps/wechat-miniapp/miniprogram/pages/login/index.ts`:

  - 从 `config/env.ts` 导入 `env`。
  - 使用 `env.wechatAuthMode === "real"` 判断真实微信登录。
  - 登录成功仍按 `session.phone_bound` 跳转。

  修改 `apps/wechat-miniapp/miniprogram/pages/phone-bind/index.ts`:

  - 从 `config/env.ts` 导入 `env`。
  - `isRealAuthMode` 使用 `env.wechatAuthMode === "real"`。
  - `onLoad` 使用 `requireLogin()`，登录缺失时跳回登录页。

- [x] **步骤 7: 给业务页面增加受保护路由守卫**

  在以下页面 `onLoad` 开头调用 `requirePhoneBound()` 或 `guardProtectedPage({ requirePhoneBound: true })`，返回 `false` 时立即停止后续数据请求:

  - `apps/wechat-miniapp/miniprogram/pages/plan-search/index.ts`
  - `apps/wechat-miniapp/miniprogram/pages/style-select/index.ts`
  - `apps/wechat-miniapp/miniprogram/pages/render-wait/index.ts`
  - `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts`
  - `apps/wechat-miniapp/miniprogram/pages/lead-submit/index.ts`

  保持现有页面参数、缓存读取和跳转路径不变。

- [x] **步骤 8: 使用环境配置更新 app 和等待页**

  修改 `apps/wechat-miniapp/miniprogram/app.ts`:

  - 从 `config/env.ts` 导入 `env`。
  - `globalData.apiBaseUrl` 使用 `env.apiBaseUrl`。

  修改 `apps/wechat-miniapp/miniprogram/pages/render-wait/index.ts`:

  - 轮询间隔使用 `env.pollingIntervalMs`。
  - 增加 `renderWaitBudgetMs` 超时判断的最小实现: 超过预算后停止轮询并展示 `渲染等待时间较长，请稍后刷新查看结果`，不自动清理任务缓存。

- [x] **步骤 9: 自动验证**

  执行:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

  预期: 全部通过。

- [x] **步骤 10: 更新计划和进度文档**

  验证通过后:

  - 将本计划状态改为 `已完成`。
  - 将 `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md` 中 W2 状态改为 `已完成`，W3 标记为 `未开始（下一项）`。
  - 在 `docs/project-progress.md` 记录 W2 完成内容、验证结果和真实测试配置迁移说明。

## 验证方式

- 小程序项目配置校验: `npm --prefix apps/wechat-miniapp run validate:project`
- 小程序 UI 契约校验: `npm --prefix apps/wechat-miniapp run validate:ui`
- 小程序 TypeScript: `npm --prefix apps/wechat-miniapp run typecheck`
- 小程序 lint: `npm --prefix apps/wechat-miniapp run lint`
- 空白检查: `git diff --check`

## 风险与约束

- 本任务不新增后端接口，不调整数据库结构。
- 本任务不提交真实微信 AppSecret；真实微信能力仍依赖本地 `apps/api/.env` 和微信开发者工具项目配置。
- `project.config.json` 中真实 AppID 是微信开发者工具项目运行所需配置；如后续需要团队共享 mock AppID，应另开配置策略，不在本任务回退。
- session 过期策略是小程序本地保护，不等同于服务端真实 token 校验；服务端 token 校验应后续单独规划。
