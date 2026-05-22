# 微信端全功能 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在已完成 MVP 7 页主链路和高保真 UI 的基础上，把微信小程序补齐到可上线的 C 端完整功能形态。

**Architecture:** FastAPI 继续作为唯一 API 契约源，微信生态能力通过后端适配和小程序 `wx.*` 能力协作完成。API request / response 变更必须从后端 Pydantic schema 和 FastAPI 路由开始，导出 OpenAPI 后再生成 `packages/api-client` 类型，小程序只消费生成类型和本地 `wx.request` 适配层。

**Tech Stack:** 微信原生小程序 TypeScript、WXML、WXSS、FastAPI、Pydantic v2、SQLAlchemy、OpenAPI 生成类型、微信登录/手机号授权/订阅消息/分享能力。

---

## 1. 当前基线

已完成:

- 登录首页、绑定手机号、选择户型、选择风格、AI 渲染中、渲染结果、提交咨询 7 页高保真主链路。
- 小程序 `validate:project`、`validate:ui`、`typecheck`、`lint` 验证。
- 微信开发者工具完整主链路验收。
- 管理端 Element Plus 中后台实施。

当前不足:

- 登录仍是本地模拟 openid，不是真实 `wx.login` 换系统 session。
- 手机号仍是手动输入，不是真实微信手机号授权。
- 小程序缺少完整受保护路由守卫、session 过期处理和环境化 API 配置。
- 用户协议和隐私政策只有入口文案，没有独立页面和同意状态。
- MVP 不提供用户侧任务中心，用户离开等待页后只能依赖本地最新任务缓存。
- 小程序最终需要底部 tab 导航，目前仍是主流程页面串联。
- 结果页缺少图片预览、分享、订阅通知、重复咨询保护和更完整的转化状态。
- 微信端缺少发布前专用验证清单和真实微信能力降级路径。

## 2. 全功能完成口径

本计划包含:

- 真实微信登录与系统 session。
- 真实手机号授权绑定，并保留本地开发降级入口。
- 小程序受保护路由、session 恢复和 API 环境配置。
- 用户协议、隐私政策和登录前同意状态。
- 用户侧任务中心、历史任务列表、任务详情和等待页断点恢复。
- 底部 tab 导航，将首页、任务中心和我的页面收敛为最终信息架构。
- 渲染等待、结果展示和咨询提交的失败态、超时态、部分成功态强化。
- 结果图片预览、分享入口和订阅消息授权。
- 微信端 UI 契约验证、自动验证、微信开发者工具验收和发布检查。

本计划不包含，除非另开产品/商业方案:

- 用户上传户型图。
- 自由文本风格输入。
- 支付、会员和计费。
- 3D 漫游、报价清单、商品推荐、施工图联动。

## 3. 执行规则

- 本计划是微信端全功能主计划。开始执行其中任一任务前，必须新建独立任务级实施计划，并在本文档对应任务下补充 `任务级实施计划:` 链接。
- 每次只执行一个任务，不得把多个任务合并实施。
- 涉及 API 契约变更时，必须同步检查后端 schema、路由响应模型、OpenAPI 导出、`packages/api-client` 生成结果、小程序调用代码和相关测试。
- 不得手工修改 `packages/api-client/src/generated/*`。
- 微信 AppID、AppSecret、订阅消息模板 ID 和任何真实密钥不得写入仓库；只允许写入 `.env` 或本地小程序私有配置。

## 4. 任务清单

### 任务 W1: 真实微信登录与手机号授权

状态: 已完成

任务级实施计划: [260517-task-W1-真实微信登录与手机号授权-implementation-plan.md](260517-task-W1-真实微信登录与手机号授权-implementation-plan.md)

**文件:**

- 修改: `apps/api/app/core/config.py`
- 修改: `.env.example`
- 修改: `apps/api/app/domains/users/schemas.py`
- 修改: `apps/api/app/domains/users/router.py`
- 修改: `apps/api/app/domains/users/service.py`
- 新增: `apps/api/app/integrations/wechat/__init__.py`
- 新增: `apps/api/app/integrations/wechat/client.py`
- 新增: `apps/api/tests/api/test_wechat_auth_routes.py`
- 生成: `packages/api-client/openapi.json`
- 生成: `packages/api-client/src/generated/schema.d.ts`
- 修改: `apps/wechat-miniapp/miniprogram/services/api.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/login/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/login/index.wxml`
- 修改: `apps/wechat-miniapp/miniprogram/pages/phone-bind/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/phone-bind/index.wxml`

- [x] **步骤 1: 定义后端微信登录契约测试**

  新增 `apps/api/tests/api/test_wechat_auth_routes.py`，覆盖:

  - `POST /api/v1/auth/wechat-login` 接收 `code`，返回 `AuthSession`。
  - 同一个微信 openid 多次登录复用同一个用户。
  - 微信 code 换取失败返回明确错误。
  - `POST /api/v1/users/me/phone/wechat` 接收手机号授权 code，绑定手机号并返回 `CurrentUser`。

  验证命令:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_wechat_auth_routes.py -v
  ```

  预期: 先失败，失败原因是路由或 schema 不存在。

- [x] **步骤 2: 实现微信集成边界**

  新增 `apps/api/app/integrations/wechat/client.py`，提供:

  - `WechatClient.exchange_login_code(code: str) -> WechatLoginIdentity`
  - `WechatClient.exchange_phone_code(code: str) -> WechatPhoneIdentity`
  - 本地测试可注入 mock client，不访问真实微信网络。

  `apps/api/app/core/config.py` 新增:

  - `wechat_app_id`
  - `wechat_app_secret`
  - `wechat_mock_mode`

  验证命令:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_wechat_auth_routes.py -v
  ```

- [x] **步骤 3: 添加真实微信登录和手机号绑定路由**

  在 `apps/api/app/domains/users/router.py` 新增:

  - `POST /api/v1/auth/wechat-login`
  - `POST /api/v1/users/me/phone/wechat`

  保留 `POST /api/v1/auth/mock-wechat-login` 和 `POST /api/v1/users/me/phone` 作为本地开发降级路径。

- [x] **步骤 4: 导出 OpenAPI 并生成 API client**

  执行:

  ```sh
  cd apps/api
  uv run python scripts/export_openapi.py
  cd ../../packages/api-client
  npm run generate
  npm run typecheck
  ```

  预期: `packages/api-client/src/generated/schema.d.ts` 出现微信登录和手机号授权 schema。

- [x] **步骤 5: 改造小程序登录页**

  `apps/wechat-miniapp/miniprogram/pages/login/index.ts` 使用:

  - 生产路径: `wx.login` 获取 `code`，调用 `wechatLogin(code)`。
  - 本地降级: 当配置为 mock 模式时继续调用 `mockWechatLogin()`。
  - 登录成功后根据 `phone_bound` 或当前用户手机号状态跳转绑定手机号页或选择户型页。

- [x] **步骤 6: 改造小程序手机号绑定页**

  `apps/wechat-miniapp/miniprogram/pages/phone-bind/index.wxml` 使用微信手机号授权按钮；`index.ts` 从事件中读取手机号授权 `code`，调用后端 `bindWechatPhone(code)`。

  本地开发模式继续保留手动输入手机号，并明确只在 mock 模式展示。

- [x] **步骤 7: 验证**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_wechat_auth_routes.py -v
  uv run pytest tests/api/test_user_quota_routes.py -v
  cd ../..
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  npm --prefix apps/wechat-miniapp run validate:ui
  git diff --check
  ```

### 任务 W2: 小程序会话、路由守卫与环境配置

状态: 已完成

任务级实施计划: [260517-task-W2-小程序会话路由守卫与环境配置-implementation-plan.md](260517-task-W2-小程序会话路由守卫与环境配置-implementation-plan.md)

**文件:**

- 新增: `apps/wechat-miniapp/miniprogram/config/env.ts`
- 新增: `apps/wechat-miniapp/miniprogram/services/session.ts`
- 修改: `apps/wechat-miniapp/miniprogram/services/api.ts`
- 修改: `apps/wechat-miniapp/miniprogram/app.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/*/index.ts`
- 修改: `apps/wechat-miniapp/scripts/validate-project-config.mjs`

- [x] **步骤 1: 新增环境配置**

  新增 `config/env.ts`，包含:

  - `apiBaseUrl`
  - `wechatAuthMode: "mock" | "real"`
  - `pollingIntervalMs`
  - `renderWaitBudgetMs`

  `services/api.ts` 不再硬编码 `http://127.0.0.1:8000`。

- [x] **步骤 2: 新增 session 服务**

  新增 `services/session.ts`，统一管理:

  - session 读取、保存、清理。
  - session 过期判断。
  - `requireLogin()`。
  - `requirePhoneBound()`。

- [x] **步骤 3: 增加受保护页面守卫**

  对以下页面增加入口守卫:

  - `plan-search`
  - `style-select`
  - `render-wait`
  - `render-result`
  - `lead-submit`
  - 后续新增的 `task-list`
  - 后续新增的 `task-detail`

- [x] **步骤 4: 更新项目校验**

  `validate-project-config.mjs` 检查:

  - `config/env.ts` 存在。
  - 所有业务页面在守卫清单中。
  - `services/api.ts` 不再出现硬编码 API base URL。

- [x] **步骤 5: 验证**

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

### 任务 W3: 用户协议、隐私政策与同意状态

状态: 已完成

任务级实施计划: [260517-task-W3-用户协议隐私政策与同意状态-implementation-plan.md](260517-task-W3-用户协议隐私政策与同意状态-implementation-plan.md)

**文件:**

- 新增: `apps/wechat-miniapp/miniprogram/pages/user-agreement/index.json`
- 新增: `apps/wechat-miniapp/miniprogram/pages/user-agreement/index.ts`
- 新增: `apps/wechat-miniapp/miniprogram/pages/user-agreement/index.wxml`
- 新增: `apps/wechat-miniapp/miniprogram/pages/user-agreement/index.wxss`
- 新增: `apps/wechat-miniapp/miniprogram/pages/privacy-policy/index.json`
- 新增: `apps/wechat-miniapp/miniprogram/pages/privacy-policy/index.ts`
- 新增: `apps/wechat-miniapp/miniprogram/pages/privacy-policy/index.wxml`
- 新增: `apps/wechat-miniapp/miniprogram/pages/privacy-policy/index.wxss`
- 修改: `apps/wechat-miniapp/miniprogram/app.json`
- 修改: `apps/wechat-miniapp/miniprogram/pages/login/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/login/index.wxml`
- 修改: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`

- [x] **步骤 1: 新增协议页面**

  新增用户协议和隐私政策页面，内容使用项目通用说明，不包含真实公司未确认条款、真实密钥、真实用户信息或外部供应商密钥。

- [x] **步骤 2: 登录页增加同意状态**

  登录页必须在用户勾选同意后才允许发起微信快捷登录。协议和隐私政策入口可点击跳转。

- [x] **步骤 3: 增加 UI 契约验证**

  `validate-ui-contract.mjs` 检查:

  - 登录页包含协议勾选状态。
  - `app.json` 注册协议和隐私政策页面。
  - 协议页面不包含真实密钥和真实个人信息。

- [x] **步骤 4: 验证**

  ```sh
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  ```

### 任务 W4: 用户侧任务中心与断点恢复

状态: 已完成

任务级实施计划: [260517-task-W4-用户侧任务中心与断点恢复-implementation-plan.md](260517-task-W4-用户侧任务中心与断点恢复-implementation-plan.md)

**文件:**

- 修改: `apps/api/app/domains/rendering/schemas.py`
- 修改: `apps/api/app/domains/rendering/router.py`
- 修改: `apps/api/app/domains/rendering/service.py`
- 新增: `apps/api/tests/api/test_user_render_job_routes.py`
- 生成: `packages/api-client/openapi.json`
- 生成: `packages/api-client/src/generated/schema.d.ts`
- 修改: `apps/wechat-miniapp/miniprogram/app.json`
- 新增: `apps/wechat-miniapp/miniprogram/pages/task-list/*`
- 新增: `apps/wechat-miniapp/miniprogram/pages/task-detail/*`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-wait/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/services/api.ts`

**边界说明:**

- W4 只新增可独立访问的任务中心和任务详情页，不启用底部 tab。
- 任务中心页面的结构、入口和文案需按未来 `任务` tab 首页预留，不依赖等待页 query 才能运行。
- 底部 tab 导航作为 W4.5 单独实施，避免把任务中心能力和全局导航改造混在同一次任务内。

- [x] **步骤 1: 添加用户任务列表 API 测试**

  新增测试覆盖:

  - `GET /api/v1/users/me/render-jobs` 只返回当前用户任务。
  - 支持按状态过滤。
  - 未登录返回 401。
  - 其他用户任务不可见。

- [x] **步骤 2: 实现用户任务列表 API**

  新增 `GET /api/v1/users/me/render-jobs`，响应字段包含:

  - `id`
  - `status`
  - `floor_plan_snapshot`
  - `style_template`
  - `completed_scene_count`
  - `failed_scene_count`
  - `failure_summary`
  - `created_at`
  - `updated_at`

- [x] **步骤 3: 生成 API client**

  ```sh
  cd apps/api
  uv run python scripts/export_openapi.py
  cd ../../packages/api-client
  npm run generate
  npm run typecheck
  ```

- [x] **步骤 4: 新增任务中心页面**

  新增 `task-list` 页面，支持:

  - 全部、进行中、已完成、失败筛选。
  - 任务状态、户型摘要、风格、完成数量展示。
  - 点击进入任务详情或结果页。

- [x] **步骤 5: 新增任务详情页面**

  新增 `task-detail` 页面，展示:

  - 任务状态。
  - 户型和风格摘要。
  - 场景列表。
  - 结果入口。
  - 处理中任务继续等待入口。

- [x] **步骤 6: 等待页断点恢复**

  等待页超过 `renderWaitBudgetMs` 后展示:

  - 继续等待。
  - 稍后到任务中心查看。
  - 提交咨询。

  任务仍继续在后端执行，不丢失。

- [x] **步骤 7: 验证**

  ```sh
  cd apps/api
  uv run pytest tests/api/test_user_render_job_routes.py -v
  cd ../..
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

### 任务 W4.5: 底部 Tab 导航

状态: 已完成

任务级实施计划: [260518-task-W4.5-底部Tab导航-implementation-plan.md](260518-task-W4.5-底部Tab导航-implementation-plan.md)

修复计划: [260518-task-W4.5-fix-全页面底部导航-implementation-plan.md](260518-task-W4.5-fix-全页面底部导航-implementation-plan.md)

**文件:**

- 修改: `apps/wechat-miniapp/miniprogram/app.json`
- 新增: `apps/wechat-miniapp/miniprogram/components/bottom-tab/*`
- 修改: `apps/wechat-miniapp/miniprogram/pages/plan-search/*`
- 修改: `apps/wechat-miniapp/miniprogram/pages/style-select/*`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-wait/*`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/*`
- 修改: `apps/wechat-miniapp/miniprogram/pages/task-list/*`
- 修改: `apps/wechat-miniapp/miniprogram/pages/task-detail/*`
- 修改: `apps/wechat-miniapp/miniprogram/pages/lead-submit/*`
- 新增: `apps/wechat-miniapp/miniprogram/pages/profile/*`
- 新增: `apps/wechat-miniapp/miniprogram/assets/tabbar/*`
- 修改: `apps/wechat-miniapp/scripts/validate-project-config.mjs`
- 修改: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`

**执行前置:**

- 必须先完成 W4 的用户侧任务中心与断点恢复。
- 开始 W4.5 前必须新建独立任务级实施计划，并在本任务下替换 `任务级实施计划: 未创建`。

- [x] **步骤 1: 定义底部 tab 信息架构**

  tab 结构固定为:

  - 首页: 户型搜索、风格选择和开始渲染入口。
  - 任务: W4 已完成的任务中心。
  - 我的: 登录状态、手机号绑定状态、协议隐私入口和基础账号信息。

- [x] **步骤 2: 注册底部导航组件与页面**

  最终实现为自定义 `bottom-tab` 组件，并在登录后的核心业务页面挂载。由于微信原生 `tabBar` 只显示在 tab 页，`app.json` 不再保留原生 `tabBar` 配置。tab icon 使用本地 PNG 静态资源，不引用远程地址。

- [x] **步骤 3: 调整导航方式**

  从渲染完成、咨询提交和账号相关页面返回主入口时，使用 `wx.reLaunch` 进入首页、任务或我的入口，避免页面栈残留。

- [x] **步骤 4: 补充项目和 UI 契约验证**

  `validate-project-config.mjs` 必须校验 `bottom-tab` 全局组件注册、核心业务页挂载和 PNG 图标存在；`validate-ui-contract.mjs` 必须覆盖 `首页`、`任务`、`我的` 三个导航文案和入口。

- [x] **步骤 5: 验证**

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

### 任务 W5: 渲染等待与结果页完整状态

状态: 已完成

任务级实施计划: [260518-task-W5-渲染等待与结果页完整状态-implementation-plan.md](260518-task-W5-渲染等待与结果页完整状态-implementation-plan.md)

**文件:**

- 修改: `apps/wechat-miniapp/miniprogram/pages/render-wait/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-wait/index.wxml`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-wait/index.wxss`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/index.wxml`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/index.wxss`
- 修改: `apps/wechat-miniapp/miniprogram/models/render.ts`
- 修改: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`

- [x] **步骤 1: 补齐等待页状态模型**

  等待页必须区分:

  - 正在创建任务。
  - 正在解析户型。
  - 正在生成效果图。
  - 部分成功。
  - 失败。
  - 过期。
  - 轮询网络失败。
  - 等待超出预算但任务继续执行。

- [x] **步骤 2: 补齐结果页状态模型**

  结果页必须区分:

  - 全部成功。
  - 部分成功。
  - 无可展示图片。
  - 图片加载失败。
  - 任务失败。
  - 任务仍在生成。

- [x] **步骤 3: 增加图片预览**

  点击结果图片调用 `wx.previewImage`，预览列表只包含可访问图片 URL。本地 fallback 图片仍允许预览。

- [x] **步骤 4: 增加重新选择和重新生成入口**

  结果页提供:

  - 重新选择户型。
  - 重新选择风格。
  - 对失败任务重新发起一单新任务。

  本步骤不调用管理端重试接口，避免用户重复触发同一个失败场景。

- [x] **步骤 5: 更新 UI 契约验证**

  `validate-ui-contract.mjs` 检查结果页包含部分成功、失败、预览、重新选择和咨询入口。

- [x] **步骤 6: 验证**

  ```sh
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

### 任务 W6: 咨询转化闭环与重复提交保护

状态: 已完成

任务级实施计划: [260518-task-W6-咨询转化闭环与重复提交保护-implementation-plan.md](260518-task-W6-咨询转化闭环与重复提交保护-implementation-plan.md)

**文件:**

- 修改: `apps/api/app/domains/leads/service.py`
- 修改: `apps/api/app/domains/leads/router.py`
- 修改: `apps/api/app/domains/leads/schemas.py`
- 新增或修改: `apps/api/tests/api/test_lead_routes.py`
- 修改: `apps/api/tests/api/test_openapi_contract.py`
- 生成: `packages/api-client/openapi.json`
- 生成: `packages/api-client/src/generated/schema.d.ts`
- 修改: `apps/wechat-miniapp/miniprogram/services/api.ts`
- 修改: `apps/wechat-miniapp/miniprogram/services/session.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/phone-bind/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/lead-submit/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/lead-submit/index.wxml`
- 修改: `apps/wechat-miniapp/miniprogram/pages/lead-submit/index.wxss`
- 新增: `apps/wechat-miniapp/miniprogram/pages/lead-success/*`
- 修改: `apps/wechat-miniapp/miniprogram/app.json`
- 修改: `apps/wechat-miniapp/scripts/validate-project-config.mjs`
- 修改: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`

- [x] **步骤 1: 后端增加重复线索保护测试**

  测试同一用户对同一 `render_job_id` 重复提交时返回已有线索或明确幂等结果，不重复创建多条线索。

- [x] **步骤 2: 实现线索幂等提交**

  后端按 `user_id + render_job_id` 控制重复提交。响应包含:

  - `id`
  - `status`
  - `duplicated`

- [x] **步骤 3: 生成 API client**

  执行 OpenAPI 导出和 TypeScript 生成。

- [x] **步骤 4: 小程序咨询页读取绑定手机号**

  咨询页默认使用已绑定手机号，不再默认展示固定测试手机号。允许用户修改手机号时必须重新校验格式。

- [x] **步骤 5: 新增提交成功页**

  新增 `lead-success` 页面，展示:

  - 提交成功状态。
  - 预计联系时间。
  - 返回结果页。
  - 回到首页。

- [x] **步骤 6: 验证**

  ```sh
  cd apps/api
  uv run pytest tests/api/test_lead_routes.py -v
  cd ../..
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

### 任务 W7: 订阅消息与分享能力

状态: 已完成

任务级实施计划: [260518-task-W7-订阅消息与分享能力-implementation-plan.md](260518-task-W7-订阅消息与分享能力-implementation-plan.md)

**文件:**

- 修改: `.env.example`
- 修改: `apps/api/app/core/config.py`
- 新增: `apps/api/app/integrations/wechat/subscribe_message.py`
- 修改: `apps/api/app/domains/rendering/service.py`
- 修改: `apps/api/app/workers/tasks.py`
- 新增: `apps/api/tests/integrations/test_wechat_subscribe_message.py`
- 修改: `apps/api/tests/workers/test_mock_render_pipeline.py`
- 修改: `apps/wechat-miniapp/miniprogram/config/env.ts`
- 新增: `apps/wechat-miniapp/miniprogram/services/subscribe-message.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/style-select/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/index.wxml`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/index.wxss`
- 修改: `apps/wechat-miniapp/scripts/validate-project-config.mjs`
- 修改: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`

- [x] **步骤 1: 定义订阅消息配置**

  后端配置新增:

  - `wechat_subscribe_template_render_done`
  - `wechat_subscribe_message_enabled`

  不提交真实模板 ID。

- [x] **步骤 2: 小程序发起订阅授权**

  创建渲染任务成功后，小程序调用 `wx.requestSubscribeMessage` 请求“渲染完成提醒”。用户拒绝时不阻断主流程。

- [x] **步骤 3: 后端发送渲染完成通知**

  worker 在任务进入 `SUCCEEDED` 或 `PARTIAL_READY` 后，如用户已授权且配置启用，则调用微信订阅消息发送边界。测试使用 mock client，不访问真实微信网络。

- [x] **步骤 4: 结果页分享**

  结果页实现 `onShareAppMessage`，分享内容不包含真实手机号、完整用户 ID、内部任务 ID 或敏感 URL。分享路径只带受控短 token 或安全 job ref，若后端尚未提供短 token，则仅分享小程序首页。

- [x] **步骤 5: 验证**

  ```sh
  cd apps/api
  uv run pytest tests/integrations/test_wechat_subscribe_message.py -v
  cd ../..
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

### 任务 W8: 微信端发布验证与开发者工具验收

状态: 已完成

任务级实施计划: [260518-task-W8-微信端发布验证与开发者工具验收-implementation-plan.md](260518-task-W8-微信端发布验证与开发者工具验收-implementation-plan.md)

**文件:**

- 新增: `docs/runbooks/wechat-miniapp-release-checklist.md`
- 修改: `apps/wechat-miniapp/scripts/validate-project-config.mjs`
- 修改: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`
- 修改: `apps/wechat-miniapp/miniprogram/pages/phone-bind/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/plan-search/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/plan-search/index.wxml`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-wait/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/lead-submit/index.ts`
- 修改: `docs/project-progress.md`
- 修改: `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md`

- [x] **步骤 1: 增强项目配置验证**

  `validate-project-config.mjs` 检查:

  - `app.json` 注册所有微信端页面。
  - 不存在未使用的废弃页面入口。
  - 业务页都在受保护路由清单中。
  - 不包含真实密钥、AppSecret、手机号样例明文。

- [x] **步骤 2: 增强 UI 契约验证**

  `validate-ui-contract.mjs` 检查:

  - 登录、协议、手机号授权、户型、风格、等待、结果、咨询、任务中心、任务详情、提交成功页关键文案。
  - C 端页面不暴露第三方户型库品牌、`AppKey`、接口路径、内部 `planId`、真实密钥。

- [x] **步骤 3: 编写发布检查手册**

  新增 `docs/runbooks/wechat-miniapp-release-checklist.md`，包含:

  - 本地 API 启动。
  - 小程序开发者工具打开方式。
  - Mock 模式验收。
  - Real WeChat 模式验收。
  - 主链路手动验收。
  - 任务中心断点恢复验收。
  - 订阅消息和分享验收。
  - 隐私与敏感信息检查。

- [x] **步骤 4: 执行自动验证**

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

- [x] **步骤 5: 微信开发者工具手动验收**

  验收路径:

  ```text
  登录 -> 协议确认 -> 手机号授权 -> 选择户型 -> 选择风格 -> 创建任务 -> 订阅提醒 -> 等待页 -> 离开后从任务中心恢复 -> 查看结果 -> 分享 -> 提交咨询 -> 成功页
  ```

  当前状态: 自动验证已通过，开发者工具手动验收已由用户确认通过（2026-05-19）。

  手动验收通过后，已更新本文档、项目进度报告和任务级实施计划状态。

### 任务 W9: 户型确认与空间命名 UI

状态: 已完成

任务级实施计划: [260520-task-W9-户型确认与空间命名UI-implementation-plan.md](260520-task-W9-户型确认与空间命名UI-implementation-plan.md)

设计文档: [2026-05-20-wechat-floorplan-confirm-space-naming-design.md](../specs/2026-05-20-wechat-floorplan-confirm-space-naming-design.md)

**文件:**

- 新增: `apps/wechat-miniapp/miniprogram/pages/floorplan-confirm/*`
- 修改: `apps/wechat-miniapp/miniprogram/app.json`
- 修改: `apps/wechat-miniapp/miniprogram/pages/plan-search/index.ts`
- 修改: `apps/wechat-miniapp/scripts/validate-project-config.mjs`
- 修改: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`

- [x] **步骤 1: 确认产品设计**

  已确认采用独立“确认户型”页。用户从选择户型进入该页，确认空间命名后再进入选择风格。

- [x] **步骤 2: 明确空间命名交互**

  用户选中空间后，在底部直接选择预设空间名称，不提供手工输入。

- [x] **步骤 3: 新增设计文档和任务级计划**

  已新增设计文档和任务级实施计划，并明确本任务不修改后端 API、OpenAPI、API client 或数据库。

- [x] **步骤 4: 更新校验脚本形成红灯**

  项目校验和 UI 契约校验需要覆盖新页面注册、页面守卫、底部导航和关键文案。

- [x] **步骤 5: 新增确认户型页面**

  新增 2D 户型结构、轻量 3D 结构预览、空间选择和名称选择器。

- [x] **步骤 6: 串联选择户型到确认户型再到选择风格**

  `plan-search` 下一步改为跳转确认户型页，确认页点击“确定”后进入 `style-select`。

- [x] **步骤 7: 验证并同步状态**

  执行小程序项目校验、UI 契约验证、类型检查、lint 和 `git diff --check`。验证通过后再更新 W9 状态和任务级计划状态。

验证结果（2026-05-20）:

- `npm --prefix apps/wechat-miniapp run validate:project`: 通过。
- `npm --prefix apps/wechat-miniapp run validate:ui`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `git diff --check`: 通过。

### 任务 W9.1: 空间名称弹窗交互优化

状态: 已完成

任务级实施计划: [260520-task-W9.1-空间名称弹窗交互优化-implementation-plan.md](260520-task-W9.1-空间名称弹窗交互优化-implementation-plan.md)

目标: 确认户型页默认不显示空间名称选择器，用户点击空间后才弹出名称选择窗口，并在弹窗右上角提供关闭按钮。

- [x] 更新 UI 契约形成红灯。
- [x] 调整确认户型页本地状态和弹窗关闭交互。
- [x] 执行验证并同步任务状态。

验证结果（2026-05-20）:

- `npm --prefix apps/wechat-miniapp run validate:project`: 通过。
- `npm --prefix apps/wechat-miniapp run validate:ui`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `git diff --check`: 通过。

### 任务 W9.2: 空间名称弹窗贴底

状态: 已完成

任务级实施计划: [260520-task-W9.2-空间名称弹窗贴底-implementation-plan.md](260520-task-W9.2-空间名称弹窗贴底-implementation-plan.md)

目标: 将确认户型页空间名称选择弹窗贴在页面最底端，作为覆盖底部操作区的 bottom sheet。

- [x] 更新 UI 契约形成红灯。
- [x] 调整确认户型页弹窗样式。
- [x] 执行验证并同步任务状态。

验证结果（2026-05-20）:

- `npm --prefix apps/wechat-miniapp run validate:project`: 通过。
- `npm --prefix apps/wechat-miniapp run validate:ui`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `git diff --check`: 通过。

### 任务 W9.3: 空间名称弹窗关闭图标

状态: 已完成

任务级实施计划: [260520-task-W9.3-空间名称关闭图标-implementation-plan.md](260520-task-W9.3-空间名称关闭图标-implementation-plan.md)

目标: 将确认户型页空间名称弹窗右上角关闭按钮改为更小的图标按钮，并固定在弹窗右上角。

- [x] 更新 UI 契约形成红灯。
- [x] 调整确认户型页关闭按钮结构和样式。
- [x] 执行验证并同步任务状态。

验证结果（2026-05-20）:

- `npm --prefix apps/wechat-miniapp run validate:project`: 通过。
- `npm --prefix apps/wechat-miniapp run validate:ui`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `git diff --check`: 通过。

### 任务 W9.4: 空间名称关闭胶囊样式

状态: 已完成

任务级实施计划: [260520-task-W9.4-空间名称关闭胶囊样式-implementation-plan.md](260520-task-W9.4-空间名称关闭胶囊样式-implementation-plan.md)

目标: 将确认户型页空间名称弹窗右上角关闭按钮调整为浅灰横向胶囊样式，关闭图标居中展示。

- [x] 更新 UI 契约形成红灯。
- [x] 调整确认户型页关闭按钮胶囊样式。
- [x] 执行验证并同步任务状态。

验证结果（2026-05-20）:

- `npm --prefix apps/wechat-miniapp run validate:project`: 通过。
- `npm --prefix apps/wechat-miniapp run validate:ui`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `git diff --check`: 通过。

### 任务 W9.5: 空间名称关闭胶囊缩小

状态: 已完成

任务级实施计划: [260520-task-W9.5-空间名称关闭胶囊缩小-implementation-plan.md](260520-task-W9.5-空间名称关闭胶囊缩小-implementation-plan.md)

目标: 缩小确认户型页空间名称弹窗右上角关闭胶囊，让按钮尺寸与关闭图标大小更匹配。

- [x] 更新 UI 契约形成红灯。
- [x] 调整确认户型页关闭胶囊尺寸。
- [x] 执行验证并同步任务状态。

验证结果（2026-05-20）:

- `npm --prefix apps/wechat-miniapp run validate:project`: 通过。
- `npm --prefix apps/wechat-miniapp run validate:ui`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `git diff --check`: 通过。

## 5. 总体验证清单

微信端全功能完成时必须通过:

```sh
cd apps/api
uv run pytest
uv run ruff check app tests
cd ../..
npm --prefix packages/api-client run typecheck
npm --prefix apps/wechat-miniapp run validate:project
npm --prefix apps/wechat-miniapp run validate:ui
npm --prefix apps/wechat-miniapp run typecheck
npm --prefix apps/wechat-miniapp run lint
git diff --check
```

手动验收必须覆盖:

- Mock 模式主链路。
- Real WeChat 模式登录和手机号授权。
- 渲染任务超时后任务中心恢复。
- 部分成功、失败、无图、网络失败。
- 订阅消息拒绝和允许两种路径。
- 分享路径不泄露敏感信息。
- 咨询重复提交不产生重复线索。

## 6. 后续扩展入口

以下能力需先补产品方案、API 契约和商业规则，再另建实施计划:

- 用户上传户型图。
- 自由文本风格输入。
- 支付、会员、额度购买。
- 3D 漫游。
- 报价清单。
- 商品推荐。
