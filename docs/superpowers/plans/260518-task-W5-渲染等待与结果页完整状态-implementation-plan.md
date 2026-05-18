# 任务 W5: 渲染等待与结果页完整状态实施计划

状态: 进行中

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 补齐小程序渲染等待页和结果页的完整状态表达，让用户在生成中、部分成功、失败、过期、空结果、图片加载失败和网络刷新失败时都能得到明确反馈和可执行动作。

**Architecture:** 本任务只修改微信小程序前端状态模型与页面交互，不修改后端 API、数据库或生成式 API client。等待页继续轮询现有 `GET /api/v1/render-jobs/{job_id}`，终态进入结果页；结果页基于已有 `RenderJob`、`RenderScene` 和 `RenderAsset` schema 做前端派生视图，并复用 W4.5 的 `bottom-tab` 自定义底部导航。

**Tech Stack:** 微信原生小程序 TypeScript、WXML、WXSS、现有 `services/api.ts`、现有 `models/render.ts`、现有小程序验证脚本。

---

## 涉及文件或模块

- 修改: `apps/wechat-miniapp/miniprogram/models/render.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-wait/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-wait/index.wxml`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-wait/index.wxss`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/index.wxml`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/index.wxss`
- 修改: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`
- 修改: `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md`
- 修改: `docs/project-progress.md`

## 上下游影响

- 上游依赖: W2 session/路由守卫、W4 任务中心与任务详情、W4.5 自定义底部导航、现有渲染任务详情 API。
- 下游影响: W6 咨询转化闭环会复用结果页咨询入口；W7 分享与订阅会复用结果页可预览图片列表。
- API 契约影响: 无后端 schema、OpenAPI 或 `packages/api-client` 变更。
- 数据库影响: 无数据库结构或数据迁移。
- 安全影响: 不展示任务 ID、openid、session token、接口路径或真实供应商信息。

## 开发步骤

- [ ] **步骤 1: 记录基线并确认本地敏感配置不入提交**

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

  - 当前小程序验证通过。
  - `apps/wechat-miniapp/project.config.json` 如仍为唯一未提交本地配置改动，不纳入 W5 提交。

- [ ] **步骤 2: 更新 UI 契约形成 W5 红灯**

  修改 `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`:

  - `render-wait` 关键文案增加:
    - `正在解析户型`
    - `正在生成效果图`
    - `网络波动`
    - `生成失败`
    - `任务已过期`
  - `render-result` 关键文案增加:
    - `全部空间渲染完成`
    - `生成失败`
    - `任务仍在生成`
    - `点击图片预览`
    - `重新选择户型`
    - `重新选择风格`
    - `重新生成`

  运行:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:ui
  ```

  预期: 失败，原因是等待页和结果页尚未包含 W5 状态文案与动作入口。

- [ ] **步骤 3: 扩展渲染状态模型**

  修改 `apps/wechat-miniapp/miniprogram/models/render.ts`:

  - 新增 `WAITING_RENDER_STATUSES`、`RESULT_READY_STATUSES`、`FAILED_RENDER_STATUSES`。
  - 新增 `isRenderJobInProgress(status)`，覆盖 `CREATED`、`PLAN_RESOLVED`、`STRUCTURE_READY`、`RENDERING`。
  - 新增 `isRenderJobResultReady(status)`，覆盖 `PARTIAL_READY`、`SUCCEEDED`。
  - 新增 `isRenderJobFailed(status)`，覆盖 `FAILED`、`EXPIRED`。
  - 新增 `getWaitStatusCopy(status)`，返回 `title`、`note`、`tone`，用于等待页分状态展示。
  - 新增 `getResultStatusCopy(job)`，返回 `title`、`note`、`tone`，用于结果页区分全部成功、部分成功、失败、过期、生成中和空结果。

- [ ] **步骤 4: 补齐等待页完整状态**

  修改 `apps/wechat-miniapp/miniprogram/pages/render-wait/index.ts`:

  - data 增加:
    - `waitTitle`
    - `waitNote`
    - `waitTone`
    - `networkRetryCount`
    - `terminalActionVisible`
  - `pollJob()` 成功时根据 `getWaitStatusCopy(job.status)` 更新页面状态。
  - 对 `PARTIAL_READY`、`SUCCEEDED` 继续跳转结果页。
  - 对 `FAILED`、`EXPIRED` 停止轮询，显示失败/过期状态和结果页入口，不自动丢失上下文。
  - 捕获轮询失败时展示 `网络波动`，保留刷新和任务中心入口。

  修改 `index.wxml`:

  - 用 `waitTitle`、`waitNote` 替换固定等待文案。
  - 失败/过期时展示 `查看结果`、`任务中心查看`、`重新选择户型`。
  - 网络失败时展示 `立即刷新` 和 `任务中心查看`。

  修改 `index.wxss`:

  - 增加 `wait-tone-failed`、`wait-tone-warning`、`terminal-actions` 样式。

- [ ] **步骤 5: 补齐结果页完整状态与图片预览**

  修改 `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts`:

  - data 增加:
    - `resultTitle`
    - `resultNote`
    - `resultTone`
    - `previewUrls`
    - `canSubmitLead`
    - `canRegenerate`
    - `regenerating`
  - `toResultAssets(job)` 标记每张图是否可预览；HTTP 图片和本地 fallback 图片都允许进入 `wx.previewImage`。
  - 新增 `handlePreviewImage(event)`，根据点击图片打开 `wx.previewImage`。
  - 新增 `handleChoosePlan()`，`wx.reLaunch({ url: "/pages/plan-search/index" })`。
  - 新增 `handleChooseStyle()`，把当前任务户型快照转换为本地 selected plan 后 `wx.navigateTo({ url: "/pages/style-select/index" })`。
  - 新增 `handleRegenerate()`，当当前任务有 `floor_plan_snapshot.source_plan_id` 和 `style_template.id` 时调用 `createRenderJob()` 创建新任务，保存最新任务并跳转等待页。
  - 当任务仍在生成时提供 `继续等待` 入口。

  修改 `index.wxml`:

  - 结果页状态标题使用 `resultTitle`，说明使用 `resultNote`。
  - 图片节点绑定 `handlePreviewImage`，并展示 `点击图片预览`。
  - 根据状态展示咨询、继续等待、重新选择户型、重新选择风格、重新生成。

  修改 `index.wxss`:

  - 增加成功、警告、失败状态样式。
  - 增加图片预览提示和操作区样式。

- [ ] **步骤 6: 验证 W5 实现**

  执行:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

  预期: 全部通过。

- [ ] **步骤 7: 更新计划和进度文档**

  验证通过后:

  - 将本计划状态改为 `已完成`。
  - 将 `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md` 中 W5 状态改为 `已完成`，W6 标记为 `未开始（下一项）`。
  - 在 `docs/project-progress.md` 记录 W5 完成内容和验证结果。

## 验证方式

- 小程序项目配置校验: `npm --prefix apps/wechat-miniapp run validate:project`
- 小程序 UI 契约校验: `npm --prefix apps/wechat-miniapp run validate:ui`
- 小程序 TypeScript: `npm --prefix apps/wechat-miniapp run typecheck`
- 小程序 lint: `npm --prefix apps/wechat-miniapp run lint`
- 空白检查: `git diff --check`

## 风险与约束

- 本任务不新增 API，不修改数据库，不生成 `packages/api-client`。
- 重新生成是创建新渲染任务，不调用管理端 retry 接口，不复用失败场景重试能力。
- 结果页不得展示任务 ID、接口路径、openid、session token 或供应商内部信息。
- 继续保留 W4.5 自定义 `bottom-tab`，不得恢复原生 `tabBar`。
