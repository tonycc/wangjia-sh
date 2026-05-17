# 任务 W3: 用户协议、隐私政策与同意状态实施计划

状态: 已完成

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 补齐微信登录前的用户协议和隐私政策页面，并要求用户主动勾选同意后才能发起微信快捷登录。

**Architecture:** 小程序新增两个静态内容页面，通过 `app.json` 注册路由。登录页维护本地同意状态，未同意时拦截登录动作并展示提示；协议入口使用可点击文本跳转。UI 契约脚本作为本任务的红灯/绿灯验证，确保协议入口、页面注册和敏感信息禁止外露持续可检查。

**Tech Stack:** 微信原生小程序 TypeScript、WXML、WXSS、`wx.navigateTo`、本地页面状态、Node 校验脚本。

---

## 涉及文件或模块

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
- 修改: `apps/wechat-miniapp/miniprogram/pages/login/index.wxss`
- 修改: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`
- 修改: `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md`
- 修改: `docs/project-progress.md`

## 上下游影响

- 上游依赖: W1 真实微信登录入口、W2 登录页环境配置和 session 服务。
- 下游影响: 后续 W7 分享/订阅消息前的用户授权说明可以复用协议入口风格。
- API 契约影响: 无后端接口变更，不修改 OpenAPI，不生成 API client。
- 数据库影响: 无数据库 schema 变更，无 migration。
- 安全影响: 协议和隐私政策页面只写通用产品说明，不包含真实公司未确认条款、真实手机号、openid、AppSecret、供应商密钥或外部系统凭证。
- 本地真实测试影响: 保留 `config/env.ts` 中 `wechatAuthMode: "real"`；不提交 `apps/wechat-miniapp/project.config.json` 中真实 AppID 本地改动。

## 开发步骤

- [x] **步骤 1: 建立 W3 分支并记录基线**

  当前分支应为:

  ```sh
  git branch --show-current
  ```

  预期: `codex/w3-agreements-privacy`。

  运行基线验证:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

  预期: 当前基线通过；如 `project.config.json` 仍是唯一未提交本地改动，不纳入 W3 提交。

- [x] **步骤 2: 先更新 UI 契约，制造 W3 预期失败**

  修改 `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`，新增检查:

  - `miniprogram/app.json` 必须注册 `pages/user-agreement/index` 和 `pages/privacy-policy/index`。
  - 登录页 `index.wxml` 必须包含 `agree-checked`、`handleToggleAgreement`、`handleOpenAgreement`、`handleOpenPrivacyPolicy`。
  - 登录页脚本 `index.ts` 必须在 `handleLogin` 中检查 `agreed`。
  - 协议页和隐私政策页不得包含 `AppSecret`、`openid`、`session_token`、真实密钥、手机号样例 `13800000000`。

  运行:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:ui
  ```

  预期: 失败，原因是页面未注册且登录页缺少同意状态。

- [x] **步骤 3: 新增用户协议页面**

  新增 `apps/wechat-miniapp/miniprogram/pages/user-agreement/index.json`:

  ```json
  {
    "navigationBarTitleText": "用户协议"
  }
  ```

  新增 `index.ts`:

  ```ts
  Page({});
  ```

  新增 `index.wxml`，内容包含:

  - 页面标题 `用户协议`
  - 平台服务说明
  - 用户授权说明
  - AI 渲染结果说明
  - 账号与安全说明
  - 联系方式占位说明 `如需帮助，请通过小程序内咨询入口联系我们`

  新增 `index.wxss`，沿用 `#fbfaf7` 背景、深绿色标题和 28rpx 正文字号，避免营销化大 hero。

- [x] **步骤 4: 新增隐私政策页面**

  新增 `apps/wechat-miniapp/miniprogram/pages/privacy-policy/index.json`:

  ```json
  {
    "navigationBarTitleText": "隐私政策"
  }
  ```

  新增 `index.ts`:

  ```ts
  Page({});
  ```

  新增 `index.wxml`，内容包含:

  - 页面标题 `隐私政策`
  - 信息收集范围
  - 信息使用目的
  - 信息存储与保护
  - 第三方共享说明
  - 用户权利说明

  新增 `index.wxss`，与用户协议页保持同一视觉结构。

- [x] **步骤 5: 注册协议页面路由**

  修改 `apps/wechat-miniapp/miniprogram/app.json`，将两个页面加入 `pages`:

  ```json
  "pages/user-agreement/index",
  "pages/privacy-policy/index"
  ```

  放在 `pages/login/index` 之后，保持登录相关页面聚合。

- [x] **步骤 6: 登录页增加主动同意状态**

  修改 `apps/wechat-miniapp/miniprogram/pages/login/index.ts`:

  - `data` 新增 `agreed: false`。
  - 新增 `handleToggleAgreement()`，切换 `agreed`。
  - 新增 `handleOpenAgreement()`，跳转 `/pages/user-agreement/index`。
  - 新增 `handleOpenPrivacyPolicy()`，跳转 `/pages/privacy-policy/index`。
  - `handleLogin()` 开头如果未同意，设置 `errorMessage: "请先阅读并同意用户协议与隐私政策"` 并返回，不调用 `wx.login` 或 mock 登录。

- [x] **步骤 7: 登录页 WXML/WXSS 接入勾选 UI**

  修改 `apps/wechat-miniapp/miniprogram/pages/login/index.wxml`:

  - 将原 `登录即同意《用户协议》与《隐私政策》` 替换为可点击的同意行。
  - 同意行包含 `agreement-check {{agreed ? "agree-checked" : ""}}`。
  - `《用户协议》` 绑定 `handleOpenAgreement`。
  - `《隐私政策》` 绑定 `handleOpenPrivacyPolicy`。
  - 保留底部紧凑布局，不遮挡登录按钮。

  修改 `index.wxss`:

  - 新增 `.login-agreement-row`
  - 新增 `.agreement-check`
  - 新增 `.agree-checked`
  - 新增 `.agreement-link`
  - 文案字号控制在 `21rpx` 到 `23rpx`，保证小屏不溢出。

- [x] **步骤 8: 自动验证**

  执行:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

  预期: 全部通过。

- [x] **步骤 9: 更新计划和进度文档**

  验证通过后:

  - 将本计划状态改为 `已完成`。
  - 将 `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md` 中 W3 状态改为 `已完成`，W4 标记为 `未开始（下一项）`。
  - 在 `docs/project-progress.md` 记录 W3 完成内容和验证结果。

## 验证方式

- 小程序项目配置校验: `npm --prefix apps/wechat-miniapp run validate:project`
- 小程序 UI 契约校验: `npm --prefix apps/wechat-miniapp run validate:ui`
- 小程序 TypeScript: `npm --prefix apps/wechat-miniapp run typecheck`
- 小程序 lint: `npm --prefix apps/wechat-miniapp run lint`
- 空白检查: `git diff --check`

## 风险与约束

- 本任务不是正式法律文本定稿，只提供上线前基础页面和同意交互；真实商业发布前仍需业务方或法务确认文本。
- 不将同意状态写入后端，本任务只做小程序端登录前主动同意拦截；后端审计留痕如需实现，应另开任务。
- 不提交真实 AppID、AppSecret、手机号、openid 或其他个人信息。
