# 任务 W8: 微信端发布验证与开发者工具验收实施计划

状态: 阻塞（待开发者工具手动验收）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 补齐微信端发布前自动校验、发布检查手册和开发者工具验收记录，让 W1-W7 的微信端完整功能具备可复查的上线前检查闭环。

**Architecture:** 本任务不新增业务功能和 API，只增强小程序配置/UI 契约校验，并新增发布验收 runbook。自动验证负责检查页面注册、受保护路由、敏感信息和关键文案；人工验收通过 `docs/runbooks/wechat-miniapp-release-checklist.md` 记录 Mock 模式、Real WeChat 模式、订阅、分享和咨询重复提交等检查项。

**Tech Stack:** Node.js 小程序校验脚本、微信原生小程序项目配置、Markdown runbook、现有小程序 TypeScript/WXML/WXSS 验证命令。

---

## 涉及文件或模块

- 新增: `docs/runbooks/wechat-miniapp-release-checklist.md`
- 修改: `apps/wechat-miniapp/scripts/validate-project-config.mjs`
- 修改: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`
- 修改: `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md`
- 修改: `docs/project-progress.md`

## 上下游影响

- 上游依赖: W1-W7 全部微信端功能，包括真实登录、手机号授权、路由守卫、协议同意、任务中心、底部导航、完整状态、咨询闭环、订阅消息和分享。
- 下游影响: 微信端发布前、回归测试和开发者工具人工验收会引用本 runbook。
- API 契约影响: 无 HTTP API request/response 变更，不导出 OpenAPI，不生成 API client。
- 数据库影响: 无数据库结构变更，不新增 Alembic migration。
- 安全影响: 强化 C 端页面和脚本的敏感信息检查，避免 AppSecret、真实密钥、固定测试手机号、内部接口路径或身份标识出现在可见页面与分享路径中。

## 开发步骤

- [x] **步骤 1: 记录基线并确认本地敏感配置不入提交**

  运行:

  ```sh
  git status -sb
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

  预期:

  - 当前小程序校验、类型检查、lint 和空白检查通过。
  - `apps/wechat-miniapp/project.config.json` 仍为本地 AppID 配置改动，不纳入 W8 提交。

- [x] **步骤 2: 增强项目配置验证形成 W8 红灯**

  修改 `apps/wechat-miniapp/scripts/validate-project-config.mjs`:

  - 新增 `expectedPages`，完整列出当前微信端页面:
    - `pages/login/index`
    - `pages/user-agreement/index`
    - `pages/privacy-policy/index`
    - `pages/phone-bind/index`
    - `pages/plan-search/index`
    - `pages/style-select/index`
    - `pages/render-wait/index`
    - `pages/render-result/index`
    - `pages/task-list/index`
    - `pages/task-detail/index`
    - `pages/profile/index`
    - `pages/lead-submit/index`
    - `pages/lead-success/index`
  - 校验 `app.json` 页面列表与 `expectedPages` 一致，避免缺页或废弃页面入口残留。
  - 校验业务页都在 `protectedPages` 或公开页面白名单里。
  - 扫描 `project.config.json`、`app.json`、`config/env.ts`、`services/api.ts`、`services/subscribe-message.ts`，禁止 `AppSecret`、`真实密钥`、`13800000000`、`session_token`。
  - 暂时将预期 runbook 文件加入校验，检查 `docs/runbooks/wechat-miniapp-release-checklist.md` 存在。

  运行:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  ```

  预期: 失败，原因是发布检查手册尚未创建。

- [x] **步骤 3: 增强 UI 契约验证形成 W8 红灯**

  修改 `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`:

  - 增加 `lead-success`、`profile`、协议页、任务详情、订阅/分享关键文案完整检查。
  - 对所有 C 端 WXML 和核心 TS 页面扫描禁止:
    - `酷家乐`
    - `AppKey`
    - `接口状态`
    - `任务 ID`
    - `/api/`
    - `openid`
    - `session_token`
    - `AppSecret`
    - `真实密钥`
    - `13800000000`
  - 检查 `render-result/index.ts` 的 `onShareAppMessage` 返回路径固定为 `/pages/plan-search/index`。
  - 检查 `subscribe-message.ts` 对订阅拒绝或失败使用 `complete()` 容错，不阻断业务流程。

  运行:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:ui
  ```

  预期: 根据当前代码可能通过或失败；若失败，应只因为 W8 新增契约尚未满足。

- [x] **步骤 4: 编写微信端发布检查手册**

  新增 `docs/runbooks/wechat-miniapp-release-checklist.md`，使用中文编写，至少包含:

  - 适用范围与前置条件。
  - 本地 API、worker、Docker 依赖启动方式。
  - 小程序开发者工具打开路径和合法域名/本地请求设置。
  - Mock 模式验收清单。
  - Real WeChat 模式登录和手机号授权验收清单。
  - 主链路验收:
    - 登录
    - 协议确认
    - 手机号授权
    - 选择户型
    - 选择风格
    - 创建任务
    - 订阅提醒
    - 等待页
    - 任务中心恢复
    - 查看结果
    - 分享
    - 提交咨询
    - 咨询成功页
  - 异常态验收:
    - 等待超时
    - 部分成功
    - 失败
    - 空图
    - 网络刷新失败
    - 重复提交咨询
  - 隐私与敏感信息检查:
    - 不展示内部任务 ID
    - 不展示 openid/session token
    - 不展示 AppSecret/真实密钥
    - 分享路径不携带内部标识
  - 验收结论记录模板，包含日期、验收人、环境、结果和遗留问题。

- [x] **步骤 5: 执行自动验证**

  执行:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

  预期: 全部通过。

- [x] **步骤 6: 记录微信开发者工具手动验收要求**

  因开发者工具里的真实微信能力需要人工确认，本步骤不伪造验收结果:

  - 如果用户已在微信开发者工具完成 W8 手动验收并确认通过，则在本计划、主计划和 `docs/project-progress.md` 中记录“用户确认通过”及确认日期。
  - 如果当前无法人工验收，则本计划只能记录“自动验证已通过，开发者工具手动验收待用户确认”，不得把手动验收标为已完成。
  - 手动验收路径:

    ```text
    登录 -> 协议确认 -> 手机号授权 -> 选择户型 -> 选择风格 -> 创建任务 -> 订阅提醒 -> 等待页 -> 离开后从任务中心恢复 -> 查看结果 -> 分享 -> 提交咨询 -> 成功页
    ```

- [x] **步骤 7: 更新计划和进度文档**

  自动验证通过后:

  - 将本计划中已自动完成的步骤标为完成。
  - 将 `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md` 中 W8 状态更新为真实状态:
    - 手动验收未确认时: `阻塞（待开发者工具手动验收）`。
    - 手动验收已确认时: `已完成`。
  - 在 `docs/project-progress.md` 记录自动验证结果、手动验收状态和下一步建议。

## 验证方式

- 小程序项目配置校验: `npm --prefix apps/wechat-miniapp run validate:project`
- 小程序 UI 契约校验: `npm --prefix apps/wechat-miniapp run validate:ui`
- 小程序 TypeScript: `npm --prefix apps/wechat-miniapp run typecheck`
- 小程序 lint: `npm --prefix apps/wechat-miniapp run lint`
- 空白检查: `git diff --check`
- 人工验收: 按 `docs/runbooks/wechat-miniapp-release-checklist.md` 在微信开发者工具执行并由用户确认。

## 手动验收状态

- 自动验证已通过。
- 开发者工具手动验收待用户确认。
- 当前不得将 W8 标记为 `已完成`，需用户按 `docs/runbooks/wechat-miniapp-release-checklist.md` 完成验收后再更新状态。

## 风险与约束

- 不提交 `apps/wechat-miniapp/project.config.json` 中的本地真实 AppID 配置。
- 不提交 AppSecret、订阅模板真实 ID、供应商密钥、数据库密码或任何真实访问凭证。
- 不把未执行或未确认的开发者工具手动验收标记为已完成。
- 本任务不新增业务功能，不修改后端 API、数据库或生成式 API client。
