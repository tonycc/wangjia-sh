# 任务 10 微信小程序模拟流程实施计划

> **给 agentic workers 的要求:** 必需子技能: 使用 `superpowers:executing-plans` 按步骤执行本计划。所有步骤使用复选框（`- [ ]`）语法追踪进度。

**目标:** 构建微信原生小程序 TypeScript 模拟主流程，让用户可以模拟登录、绑定手机号、搜索户型、选择风格、创建并轮询渲染任务、查看结果并提交咨询线索。

**架构:** 小程序直接通过本地 `services/api.ts` 使用 `wx.request` 调用 FastAPI MVP 接口，接口 DTO 类型只从 `packages/api-client/src/generated/schema.d.ts` 以 type-only import 引用。页面按主流程拆成独立目录，跨页面状态只保存必要的 session、已选户型和最新渲染任务。

**技术栈:** 微信原生小程序、TypeScript、WXML、WXSS、`miniprogram-api-typings`、FastAPI MVP API。

---

## 影响范围

- 新增: `apps/wechat-miniapp/tsconfig.json`
- 新增: `apps/wechat-miniapp/eslint.config.mjs`
- 新增: `apps/wechat-miniapp/project.config.json`
- 新增: `apps/wechat-miniapp/miniprogram/app.ts`
- 新增: `apps/wechat-miniapp/miniprogram/app.json`
- 新增: `apps/wechat-miniapp/miniprogram/app.wxss`
- 新增: `apps/wechat-miniapp/miniprogram/services/api.ts`
- 新增: `apps/wechat-miniapp/miniprogram/models/render.ts`
- 新增: `apps/wechat-miniapp/miniprogram/pages/login/*`
- 新增: `apps/wechat-miniapp/miniprogram/pages/phone-bind/*`
- 新增: `apps/wechat-miniapp/miniprogram/pages/plan-search/*`
- 新增: `apps/wechat-miniapp/miniprogram/pages/style-select/*`
- 新增: `apps/wechat-miniapp/miniprogram/pages/render-wait/*`
- 新增: `apps/wechat-miniapp/miniprogram/pages/render-result/*`
- 新增: `apps/wechat-miniapp/miniprogram/pages/lead-submit/*`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`

## 上下游影响

- 上游依赖任务 4、5、6、7、8、9 已完成的后端接口与状态机。
- 不修改后端 API 契约，不手工修改 `packages/api-client/src/generated/*`。
- 下游任务 11 管理端可以复用同一批后端接口和状态展示语义。

## 执行步骤

- [x] **步骤 1: 建立小程序工程壳和验证基线**

创建 `tsconfig.json`、`eslint.config.mjs`、`project.config.json`、`miniprogram/app.*`，配置页面路径和 TypeScript 类型检查。首次运行 `npm --workspace apps/wechat-miniapp run typecheck` 因前端依赖未安装失败；执行 `npm install` 后，`typecheck` 和 `lint` 均已形成可执行基线。

- [x] **步骤 2: 构建 API service wrapper**

创建 `apps/wechat-miniapp/miniprogram/services/api.ts`，实现 FastAPI base URL、session 存取、`X-Mock-User-Id` 请求头、错误处理，以及以下接口函数:

- `mockWechatLogin`
- `bindPhone`
- `getTodayQuota`
- `searchFloorplans`
- `listStyleTemplates`
- `createRenderJob`
- `getRenderJob`
- `submitConsultLead`

- [x] **步骤 3: 构建渲染领域模型辅助**

创建 `apps/wechat-miniapp/miniprogram/models/render.ts`，只引用 OpenAPI 生成类型并导出页面需要的类型别名、状态文案、终态判断和结果图统计方法。

- [x] **步骤 4: 实现登录和手机号绑定页面**

创建 `pages/login/*` 和 `pages/phone-bind/*`。登录页使用固定模拟 openid 调用登录接口并保存 session；手机号绑定页手动输入手机号，成功后进入户型搜索页。

- [x] **步骤 5: 实现户型搜索与风格选择页面**

创建 `pages/plan-search/*` 和 `pages/style-select/*`。户型搜索页调用 `GET /api/v1/floorplans/search` 展示模拟户型卡片；风格选择页调用 `GET /api/v1/style-templates` 展示启用模板并创建渲染任务。

- [x] **步骤 6: 实现等待、结果和线索页面**

创建 `pages/render-wait/*`、`pages/render-result/*` 和 `pages/lead-submit/*`。等待页每 3 秒轮询渲染任务直到 `PARTIAL_READY`、`SUCCEEDED`、`FAILED` 或 `EXPIRED`；结果页展示 render assets；线索页调用 `POST /api/v1/render-jobs/{job_id}/leads` 提交手机号、联系人、城市和备注。

- [x] **步骤 7: 执行验证并更新主计划状态**

运行:

```sh
npm --workspace apps/wechat-miniapp run typecheck
npm --workspace apps/wechat-miniapp run lint
```

验证通过后，将主实施计划任务 10 状态改为 `已完成`，勾选主任务步骤 1-6，并同步勾选本任务级计划已完成步骤。已执行 `npm --workspace apps/wechat-miniapp run typecheck`、`npm --workspace apps/wechat-miniapp run lint` 和 `git diff --check`，结果均返回 0。
