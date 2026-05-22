# 项目阶段性进度盘点

- 更新时间: 2026-05-19
- 报告性质: 阶段性盘点 / 历史归档，不作为实时任务状态源。
- 实时状态源: [AI 装修渲染平台 MVP 实施计划](superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md) 和 [后 MVP 系统优化总计划](superpowers/plans/260518-post-mvp-system-optimization-plan.md)。
- 维护规则: 本文件仅在阶段性盘点时更新；分支、提交和单任务复选框状态以计划文档和任务级实施计划为准。

以下内容保留历史盘点口径，可能滞后于实时任务状态源。

## 总体状态

当前项目中 `任务 0` 到 `任务 17` 已完成。完整完成口径按 18 / 18 个计划任务计算。

已完成内容主要包括:

- 低保真产品原型、页面字段矩阵和 MVP 范围确认。
- Monorepo 基础结构、FastAPI 健康检查、本地 Docker compose、前端 workspace package。
- 后端 API schema、OpenAPI 契约、TypeScript API client 生成流程和共享业务常量。
- SQLAlchemy 核心数据模型、Alembic 配置和初始迁移。
- 模拟酷家乐适配器、户型搜索服务、户型快照与结构快照持久化、户型 API 路由实现。
- 模拟微信登录、手机号绑定、今日额度查询和额度扣减服务。
- 三个默认风格模板、风格模板启用过滤、公开列表接口和管理端更新接口。
- 渲染任务状态机、渲染任务创建服务、初始场景创建、额度扣减串联和任务轮询接口。
- Celery worker 骨架、模拟 AI 渲染适配器、渲染流水线、成功/部分成功/失败状态汇总和模拟资产写入。
- 咨询线索提交、渲染任务归属校验、线索与用户/任务/户型快照/风格模板关联，以及管理端线索列表过滤查询。

当前已具备从用户、额度、户型、风格、worker 模拟渲染到咨询线索提交的后端主链路和既有前端 MVP 雏形。
小程序最终 UI 设计稿已经确认，既有小程序模拟流程已升级为高保真 C 端体验；微信开发者工具完整链路验收已完成。
Web 管理端不再补做高保真原型，后续实现直接按技术架构使用 Vue 3 + Element Plus，采用左侧导航栏 + 右侧内容区域。

## 微信端全功能计划

状态: 任务 W1、任务 W2、任务 W3、任务 W4、任务 W4.5、任务 W5、任务 W6、任务 W7 和任务 W8 已完成；任务 W8 微信端发布验证与开发者工具验收已通过自动验证和开发者工具手动验收。

任务 W1 已完成内容:

- 后端新增 `POST /api/v1/auth/wechat-login` 和 `POST /api/v1/users/me/phone/wechat`，保留本地 mock 登录与手动手机号绑定降级路径。
- 新增微信集成 client 边界、mock client、微信配置项、`.env.example` 占位和 W1 后端契约测试；测试中不访问真实微信网络。
- `AuthSession` 新增 `phone_bound`，小程序登录成功后可根据手机号绑定状态进入绑定页或户型选择页。
- 已导出 OpenAPI，并重新生成 `packages/api-client/src/generated/schema.d.ts`。
- 小程序登录页接入 `wx.login` 真实模式路径，手机号绑定页接入 `open-type="getPhoneNumber"` 真实授权路径，同时保留本地 mock 手动手机号输入。
- 小程序 UI 契约验证已覆盖微信快捷登录、手机号授权入口、mock 模式说明和 C 端敏感技术信息禁止外露。

任务 W1 验证已通过:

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

任务 W2 已完成内容:

- 已创建并执行任务级实施计划 `docs/superpowers/plans/260517-task-W2-小程序会话路由守卫与环境配置-implementation-plan.md`。
- 新增 `apps/wechat-miniapp/miniprogram/config/env.ts`，集中维护 API base URL、微信登录模式、轮询间隔和等待预算。
- 新增 `apps/wechat-miniapp/miniprogram/services/session.ts`，统一管理 session 读写、7 天本地过期、登录守卫和手机号绑定守卫。
- `services/api.ts` 已收敛为请求与业务 API 层，不再硬编码 API base URL 或微信登录模式。
- 登录页和手机号绑定页已改为读取 `env.wechatAuthMode`，真实测试模式保留为 `real`。
- 选择户型、选择风格、渲染等待、渲染结果、提交咨询页面已增加登录和手机号绑定守卫。
- 渲染等待页轮询间隔和等待预算已读取环境配置。
- `validate-project-config.mjs` 已补充环境配置、API base URL 和业务页面守卫校验。

任务 W2 验证已通过:

```sh
npm --prefix apps/wechat-miniapp run validate:project
npm --prefix apps/wechat-miniapp run validate:ui
npm --prefix apps/wechat-miniapp run typecheck
npm --prefix apps/wechat-miniapp run lint
git diff --check
```

任务 W3 已完成内容:

- 已创建并执行任务级实施计划 `docs/superpowers/plans/260517-task-W3-用户协议隐私政策与同意状态-implementation-plan.md`。
- 已新增用户协议页面和隐私政策页面，并在 `app.json` 中注册。
- 登录页已增加主动勾选同意状态，未勾选时不发起微信快捷登录并展示提示。
- 登录页协议和隐私政策入口可点击跳转到对应页面。
- `validate-ui-contract.mjs` 已覆盖协议页面注册、登录页同意状态、协议页面敏感信息禁止外露。

任务 W3 验证已通过:

```sh
npm --prefix apps/wechat-miniapp run validate:project
npm --prefix apps/wechat-miniapp run validate:ui
npm --prefix apps/wechat-miniapp run typecheck
npm --prefix apps/wechat-miniapp run lint
git diff --check
```

任务 W4 已完成内容:

- 已创建并执行任务级实施计划 `docs/superpowers/plans/260517-task-W4-用户侧任务中心与断点恢复-implementation-plan.md`。
- 后端新增 `GET /api/v1/users/me/render-jobs` 当前用户任务列表 API，支持当前用户隔离和单状态过滤。
- `RenderJob` schema 已暴露 `created_at`、`updated_at`，新增 `RenderJobListItem` 列表响应 schema。
- 已导出 OpenAPI，并重新生成 `packages/api-client/src/generated/schema.d.ts`。
- 小程序 `services/api.ts` 已新增 `listUserRenderJobs()`。
- 小程序已新增任务中心页面和任务详情页面，支持全部、进行中、已完成、失败筛选，以及继续等待、查看结果和返回任务中心。
- 渲染等待页超过等待预算后已提供继续等待、任务中心查看和提交咨询入口。
- 渲染结果页已新增查看任务中心入口。
- 已确认 W4 不启用底部 tab，但任务中心页面按未来 `任务` tab 独立入口预留。

任务 W4 验证已通过:

```sh
cd apps/api
uv run pytest tests/api/test_user_render_job_routes.py -v
uv run pytest tests/api/test_render_job_routes.py -v
uv run ruff check app tests
cd ../..
npm --prefix packages/api-client run typecheck
npm --prefix apps/wechat-miniapp run validate:project
npm --prefix apps/wechat-miniapp run validate:ui
npm --prefix apps/wechat-miniapp run typecheck
npm --prefix apps/wechat-miniapp run lint
git diff --check
```

任务 W4.5 已完成内容:

- 已创建并执行任务级实施计划 `docs/superpowers/plans/260518-task-W4.5-底部Tab导航-implementation-plan.md`。
- 已先在 `app.json` 配置原生底部 `首页 / 任务 / 我的` tab，后因原生 tabBar 不能覆盖普通流程页，改为自定义 `bottom-tab` 组件。
- 已复用 `pages/plan-search/index` 作为首页入口，复用 W4 `pages/task-list/index` 作为任务入口。
- 已新增 `pages/profile/index` 我的页面，展示账号状态、手机号状态、协议入口、隐私政策入口和退出登录。
- 已新增本地 PNG tabBar 图标资源，不引用远程地址。
- 已修复微信开发者工具不支持 tabBar SVG 图标的问题，并将项目校验扩展为只允许 `.png`、`.jpg`、`.jpeg`。
- 已将登录后、手机号绑定后、结果页、等待页、任务详情页、我的页快捷入口和咨询成功后的主入口跳转调整为 `wx.reLaunch`。
- 已补充 `validate-project-config.mjs` 和 `validate-ui-contract.mjs` 对 `bottom-tab` 组件、核心业务页挂载和 tab 文案的校验。
- 已完成修复计划 `docs/superpowers/plans/260518-task-W4.5-fix-全页面底部导航-implementation-plan.md`，自定义底部导航组件已覆盖选择户型、选择风格、等待页、结果页、咨询页、任务中心、任务详情和我的页面。

任务 W4.5 验证已通过:

```sh
npm --prefix apps/wechat-miniapp run validate:project
npm --prefix apps/wechat-miniapp run validate:ui
npm --prefix apps/wechat-miniapp run typecheck
npm --prefix apps/wechat-miniapp run lint
git diff --check
```

任务 W5 已完成内容:

- 已创建任务级实施计划 `docs/superpowers/plans/260518-task-W5-渲染等待与结果页完整状态-implementation-plan.md`，并在微信端全功能计划中关联。
- 本任务只增强小程序渲染等待页和结果页状态，不修改后端 API、数据库或生成式 API client。
- 已补齐渲染等待页状态模型，区分正在创建任务、正在解析户型、正在生成效果图、部分成功、失败、过期、轮询网络失败和等待超出预算。
- 已补齐渲染结果页状态模型，区分全部成功、部分成功、无可展示图片、图片加载失败、任务失败和任务仍在生成。
- 已新增结果图片点击预览能力，调用 `wx.previewImage` 打开可预览图片列表。
- 已新增重新选择户型、重新选择风格和重新生成入口；重新生成会创建一单新渲染任务，不调用管理端 retry 接口。
- 已扩展小程序 UI 契约，覆盖 W5 关键状态文案和操作入口。

任务 W5 验证已通过:

```sh
npm --prefix apps/wechat-miniapp run validate:project
npm --prefix apps/wechat-miniapp run validate:ui
npm --prefix apps/wechat-miniapp run typecheck
npm --prefix apps/wechat-miniapp run lint
git diff --check
```

任务 W6 已完成内容:

- 已创建任务级实施计划 `docs/superpowers/plans/260518-task-W6-咨询转化闭环与重复提交保护-implementation-plan.md`，并在微信端全功能计划中关联。
- 已新增 `SubmitConsultLeadResponse`，咨询提交响应包含 `duplicated` 标记。
- 后端已按同一 `user_id + render_job_id` 查询已有线索，重复提交返回同一条线索，不再创建多条记录。
- 已导出 OpenAPI 并重新生成 `packages/api-client/src/generated/schema.d.ts`。
- 小程序手机号绑定成功后会把手机号写入本地 session，咨询页默认读取已绑定手机号，不再默认展示固定测试手机号。
- 已新增 `pages/lead-success/index` 咨询提交成功页，展示预计联系时间、返回效果图和返回首页入口，不展示内部线索编号。
- 已扩展小程序项目配置和 UI 契约校验，覆盖咨询成功页注册、底部导航、关键文案和固定测试手机号禁止项。

任务 W6 验证已通过:

```sh
cd apps/api
uv run pytest tests/api/test_lead_routes.py -v
uv run pytest tests/api/test_openapi_contract.py -v
uv run ruff check app tests
cd ../..
npm --prefix packages/api-client run typecheck
npm --prefix apps/wechat-miniapp run validate:project
npm --prefix apps/wechat-miniapp run validate:ui
npm --prefix apps/wechat-miniapp run typecheck
npm --prefix apps/wechat-miniapp run lint
git diff --check
```

任务 W7 已完成内容:

- 已创建任务级实施计划 `docs/superpowers/plans/260518-task-W7-订阅消息与分享能力-implementation-plan.md`，并在微信端全功能计划中关联。
- 已新增后端微信订阅消息发送边界和 mock client，测试不访问真实微信网络。
- 已新增订阅消息配置项和 `.env.example` 占位，不提交真实模板 ID。
- worker 在渲染任务进入 `SUCCEEDED` 或 `PARTIAL_READY` 后会尝试发送渲染完成提醒；发送失败只记录日志，不影响渲染任务状态。
- 小程序创建渲染任务和重新生成任务后会请求渲染完成订阅授权；用户拒绝或环境未配置时不阻断主流程。
- 渲染结果页已新增微信分享入口，分享路径固定到首页，不携带内部任务 ID、用户 ID、openid、session token 或接口路径。
- 已扩展小程序项目配置和 UI 契约校验，覆盖订阅配置、授权封装、创建任务后授权调用和结果页安全分享。

任务 W7 验证已通过:

```sh
cd apps/api
uv run pytest tests/integrations/test_wechat_subscribe_message.py -v
uv run pytest tests/workers/test_mock_render_pipeline.py -v
uv run ruff check app tests
cd ../..
npm --prefix apps/wechat-miniapp run validate:project
npm --prefix apps/wechat-miniapp run validate:ui
npm --prefix apps/wechat-miniapp run typecheck
npm --prefix apps/wechat-miniapp run lint
git diff --check
```

任务 W8 当前状态:

- 已创建任务级实施计划 `docs/superpowers/plans/260518-task-W8-微信端发布验证与开发者工具验收-implementation-plan.md`，并在微信端全功能计划中关联。
- 已增强小程序项目配置校验，覆盖 `app.json` 页面注册、公开/受保护页面边界、发布检查手册存在性和敏感信息扫描。
- 已增强小程序 UI 契约校验，覆盖关键页面文案、订阅消息容错、结果页安全分享路径和 C 端敏感信息禁止外露。
- 已新增 `docs/runbooks/wechat-miniapp-release-checklist.md`，用于 Mock 模式、Real WeChat 模式、主链路、异常态、订阅、分享和隐私检查的开发者工具验收。
- 已移除小程序可见或脚本校验范围内的固定测试手机号、内部 `planId` 绑定和“任务 ID”类对客提示。
- 自动验证已通过；开发者工具手动验收已由用户确认通过（2026-05-19），W8 已标记为已完成。

任务 W8 自动验证已通过:

```sh
npm --prefix apps/wechat-miniapp run validate:project
npm --prefix apps/wechat-miniapp run validate:ui
npm --prefix apps/wechat-miniapp run typecheck
npm --prefix apps/wechat-miniapp run lint
git diff --check
```

下一步: 微信端全功能计划已收口完成，后续进入提交/PR 整理或按产品风险继续推进 O7/O8。

## 任务状态摘要

### 任务 0: 产品原型与页面字段确认

状态: 已完成。

产出:

- 小程序主流程低保真原型。
- Web 管理端低保真原型。
- 页面字段矩阵。
- C 端最终 UI 设计稿。
- 旧静态 HTML 原型已删除，避免与最终设计稿混淆。
- 产品设计文档同步更新。
- Web 管理端实施基准已明确: 不补做高保真原型，直接使用 Element Plus 左侧导航栏 + 右侧内容区域。
- 小程序落地验证已由任务 16 完成。

### 任务 16: 微信小程序高保真 UI 落地

状态: 已完成。

任务级实施计划:

- `docs/superpowers/plans/260514-task-16-微信小程序高保真UI落地-implementation-plan.md`

计划产出:

- 小程序最终 7 页流程文档同步。
- 登录首页、绑定手机号、选择户型、选择风格、AI 渲染中、渲染结果、提交咨询的高保真小程序页面。
- 删除独立确认户型页面概念，选择户型页直接进入选择风格。
- 小程序项目校验、类型检查、lint 和微信开发者工具手动验收记录。

已完成:

- 小程序原型说明和页面字段矩阵已同步为最终 7 页流程。
- 小程序全局高保真样式基建和本地室内图、风格图、户型图素材。
- 登录首页、绑定手机号、选择户型、选择风格、AI 渲染中、渲染结果、提交咨询 7 页高保真 WXML/WXSS/TS 落地。
- 新增 `validate:ui` 小程序 UI 契约验证，覆盖必需素材、关键文案和 C 端禁止外露文案。
- 自动验证已通过:
  - `npm --prefix apps/wechat-miniapp run validate:project`
  - `npm --prefix apps/wechat-miniapp run validate:ui`
  - `npm --prefix apps/wechat-miniapp run typecheck`
  - `npm --prefix apps/wechat-miniapp run lint`
  - `git diff --check`
- 微信开发者工具手动验收反馈已修复:
  - 登录页不再因本地 session 自动跳过品牌首页。
  - 登录页使用自定义全屏导航，不再显示默认“模拟登录”白色导航栏。
  - 登录按钮文字垂直居中。
  - 绑定手机号、选择户型、选择风格、AI 渲染中、渲染结果、提交咨询页面已去掉内容区重复标题。
- 微信开发者工具完整 7 页链路验收已由用户确认完成。

### 任务 17: 管理端 Element Plus 中后台实施

状态: 已完成。

任务级实施计划:

- `docs/superpowers/plans/260516-task-17-管理端ElementPlus实施-implementation-plan.md`

计划产出:

- 基于 Element Plus 的左侧导航栏 + 右侧内容区域管理端应用外壳。
- Dashboard、渲染任务、风格模板、线索管理和用户列表页面的信息密度与运营状态展示优化。
- 管理端 UI 契约验证或等价自动验证记录。
- 管理端本地页面运行检查记录。

已完成:

- 已确认 Web 管理端不补做高保真原型，直接基于现有 Vue 3 + Element Plus 架构实施。
- 已创建任务 17 独立任务级实施计划，并在主实施计划中关联。
- 已将管理端应用外壳收敛为 Element Plus 左侧导航栏 + 右侧内容区域。
- 已优化 Dashboard、渲染任务列表、渲染任务详情、风格模板、线索管理和用户列表页面。
- 已新增管理端 `validate:ui` 契约验证，覆盖核心页面入口、运营文案和敏感明文禁止项。
- 自动验证已通过:
  - `npm --prefix apps/admin-web run validate:ui`
  - `npm --prefix apps/admin-web run typecheck`
  - `npm --prefix apps/admin-web run lint`
  - `npm --prefix apps/admin-web run build`
  - `git diff --check`
- 浏览器页面验收已通过:
  - `/`
  - `/render-jobs`
  - `/render-jobs/mock-job-id`
  - `/style-templates`
  - `/leads`
  - `/users`

### 任务 1: 初始化 Monorepo 与开发工具

状态: 已完成。

产出:

- `apps/api` FastAPI package 骨架。
- `GET /healthz` 健康检查接口。
- 后端配置对象 `Settings`。
- 根 `package.json` workspace。
- 管理端和小程序 package 骨架。
- `infra/docker/docker-compose.local.yml`。
- `.env.example` 和 `README.md`。

验证:

```sh
cd apps/api
uv run pytest tests/test_health.py -v
```

结果: 通过，`1 passed`。

### 任务 2: 定义 API Schema 与生成式客户端

状态: 已完成。

产出:

- 渲染任务状态枚举。
- 核心 Pydantic schema。
- 小程序和管理端核心 API 契约路由。
- OpenAPI 导出脚本。
- `packages/api-client` 类型生成包。
- `packages/shared-contracts` 非 DTO 业务常量。
- OpenAPI 契约测试和枚举一致性测试。

验证:

```sh
cd apps/api
uv run pytest tests/test_health.py tests/domains/test_render_status.py tests/api/test_openapi_contract.py -v
uv run python scripts/export_openapi.py

cd ../../packages/api-client
npm run generate
npm run typecheck

cd ../shared-contracts
npm run typecheck
```

结果: 后端测试通过，TypeScript 生成和类型检查通过。

### 任务 3: 实现数据库模型与迁移

状态: 已完成。

产出:

- `User`
- `DailyQuotaLedger`
- `FloorPlanSnapshot`
- `StructureSnapshot`
- `StyleTemplate`
- `RenderJob`
- `RenderScene`
- `RenderAsset`
- `ConsultLead`

同时完成:

- `User.openid` 唯一约束。
- `StyleTemplate.code` 唯一约束。
- `RenderJob.status` 状态约束。
- 核心外键关系。
- Alembic 初始迁移。
- 模型 metadata 测试。

验证:

```sh
cd apps/api
uv run pytest tests/test_health.py tests/domains/test_render_status.py tests/api/test_openapi_contract.py tests/db/test_models.py -v
AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-task3-merged-upgrade.db uv run alembic upgrade head
```

结果: 后端测试通过，`9 passed`；Alembic 临时库迁移验证通过。

### 任务 4: 实现模拟酷家乐适配器与快照流程

状态: 已完成。

产出:

- `KujialeAdapter` 协议。
- 确定性的 `MockKujialeAdapter`，包含深圳阳光花园两个模拟户型。
- 模拟结构 mesh，包含 `roomInfoList`、`wallProfile`、`holeInfoList` 和 `elementMeshInfoList`。
- `FloorPlanService`，支持户型搜索、户型快照和结构快照持久化。
- `GET /api/v1/floorplans/search` 实际 mock 搜索实现。
- `POST /api/v1/floorplans/{plan_id}/snapshots` 实际快照创建实现。
- 适配器、服务和路由测试。

验证:

```sh
cd apps/api
uv run pytest tests/test_health.py tests/domains/test_render_status.py tests/api/test_openapi_contract.py tests/db/test_models.py tests/integrations/test_kujiale_mock.py tests/domains/test_floorplan_service.py tests/api/test_floorplan_routes.py -v
uv run ruff check app/domains/floorplans/router.py app/domains/floorplans/service.py app/integrations/kujiale tests/integrations/test_kujiale_mock.py tests/domains/test_floorplan_service.py tests/api/test_floorplan_routes.py
```

结果: 后端任务 4 验证集合通过，`21 passed`；任务 4 涉及文件的 Ruff 检查通过。

### 任务 5: 实现用户身份与每日额度

状态: 已完成。

产出:

- `daily_free_quota` 配置和 `.env.example` 示例。
- `UserService`，支持模拟微信登录、用户复用和手机号绑定。
- `QuotaService`，支持今日额度查询、渲染任务额度扣减、超额拒绝和同一渲染任务 ID 幂等扣减。
- `POST /api/v1/auth/mock-wechat-login` 实际 mock 登录实现。
- `POST /api/v1/users/me/phone` 实际手机号绑定实现，MVP 使用 `X-Mock-User-Id` header。
- `GET /api/v1/quotas/me/today` 今日额度查询接口。
- OpenAPI 导出结果和 `packages/api-client` 生成类型同步更新。
- 用户服务、额度服务和用户/额度路由测试。

验证:

```sh
cd apps/api
uv run pytest tests/test_health.py tests/domains/test_render_status.py tests/api/test_openapi_contract.py tests/db/test_models.py tests/integrations/test_kujiale_mock.py tests/domains/test_floorplan_service.py tests/api/test_floorplan_routes.py tests/domains/test_user_service.py tests/domains/test_quota_service.py tests/api/test_user_quota_routes.py -v
uv run ruff check app/core/config.py app/domains/users app/domains/quotas app/main.py tests/domains/test_user_service.py tests/domains/test_quota_service.py tests/api/test_user_quota_routes.py

cd ../../packages/api-client
npm run typecheck
```

结果: 后端任务 5 验证集合通过，`36 passed`；任务 5 涉及文件的 Ruff 检查通过；API client 类型检查通过。

### 任务 6: 实现风格模板

状态: 已完成。

产出:

- `DEFAULT_STYLE_TEMPLATES` 初始模板数据，包含 `modern_minimal`、`warm_wood` 和 `light_luxury`。
- `seed_default_style_templates` 幂等种子写入，保留管理端已有修改。
- `StyleTemplateService`，支持启用模板过滤、管理端字段更新和不存在模板错误。
- `GET /api/v1/style-templates` 实际公开列表接口，只返回启用模板。
- `PATCH /api/v1/admin/style-templates/{template_id}` 实际管理端更新接口，支持更新名称、描述、启用状态和 `prompt_config`。
- OpenAPI 导出结果和 `packages/api-client` 生成类型同步检查。
- 风格模板领域层和路由层测试。

验证:

```sh
cd apps/api
uv run pytest tests/domains/test_style_templates.py tests/api/test_style_template_routes.py tests/api/test_openapi_contract.py -v
uv run ruff check app/domains/styles tests/domains/test_style_templates.py tests/api/test_style_template_routes.py

cd ../../packages/api-client
npm run typecheck
```

结果: 后端任务 6 范围测试通过，`13 passed`；任务 6 涉及文件的 Ruff 检查通过；API client 类型检查通过。

### 任务 7: 实现渲染任务状态机

状态: 已完成。

产出:

- `state_machine.py`，定义渲染任务合法状态流转、终态集合和非法流转错误。
- `RenderJobService`，支持创建渲染任务、复用户型快照、创建初始场景、扣减额度、调用入队边界和轮询查询。
- `RenderJobQueue` 协议和 `NoopRenderJobQueue`，为任务 8 接入 Celery worker 预留边界。
- `POST /api/v1/render-jobs` 实际创建接口，MVP 使用 `X-Mock-User-Id` header 识别当前用户。
- `GET /api/v1/render-jobs/{job_id}` 实际轮询接口，只返回当前用户自己的任务。
- OpenAPI 导出结果和 `packages/api-client` 生成类型同步更新。
- 状态机、渲染任务服务和渲染任务 API 路由测试。

验证:

```sh
cd apps/api
uv run pytest tests/domains/test_render_state_machine.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py tests/api/test_openapi_contract.py -v
uv run ruff check app/domains/rendering tests/domains/test_render_state_machine.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py

cd ../../packages/api-client
npm run typecheck
```

结果: 后端任务 7 范围测试通过，`33 passed`；任务 7 涉及文件的 Ruff 检查通过；API client 类型检查通过。

### 任务 8: 实现 Celery Worker 与模拟 AI 渲染

状态: 已完成。

产出:

- `AiRenderAdapter` 协议、`AiRenderRequest`、`AiRenderResult` 和 `AiRenderError`。
- `MockAiRenderAdapter`，支持确定性模拟图片元数据和按 room type 配置失败。
- `RenderPipeline`，支持从 `STRUCTURE_READY` 推进到 `RENDERING`，调用模拟渲染，写入 `RenderAsset`，并汇总为 `SUCCEEDED`、`PARTIAL_READY` 或 `FAILED`。
- Celery app 配置，使用 Redis broker，并声明 `default`、`kujiale`、`render`、`ai` 和 `quality` 队列。
- `process_render_job` worker task 和 `CeleryRenderJobQueue` 入队适配器。
- worker 侧测试覆盖模拟适配器、成功流水线、部分成功流水线、全部失败流水线、Celery 队列配置和 eager task 执行。

验证:

```sh
cd apps/api
uv run pytest tests/workers/test_mock_render_pipeline.py tests/domains/test_render_state_machine.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py tests/api/test_openapi_contract.py -v
uv run ruff check app/integrations/ai_render app/domains/rendering/pipeline.py app/workers tests/workers/test_mock_render_pipeline.py

cd ../../packages/api-client
npm run typecheck
```

结果: 后端任务 8 范围测试通过，`40 passed`；任务 8 涉及文件的 Ruff 检查通过；API client 类型检查通过。

### 任务 9: 实现咨询线索提交

状态: 已完成。

产出:

- `LeadService`，支持创建咨询线索、校验渲染任务归属、管理端列表过滤和 schema 转换。
- `POST /api/v1/render-jobs/{job_id}/leads` 实际提交接口，MVP 使用 `X-Mock-User-Id` header 识别当前用户。
- `GET /api/v1/admin/leads` 实际管理端列表接口，支持 `status`、`date_from`、`date_to` 和 `style_template_id` 过滤。
- 线索持久化关联 `user_id`、`render_job_id`、`floor_plan_snapshot_id`、`style_template_id` 和联系方式字段。
- OpenAPI 导出结果和 `packages/api-client` 生成类型同步更新。
- 线索领域层和 API 路由测试。

验证:

```sh
cd apps/api
uv run pytest tests/domains/test_leads.py tests/api/test_lead_routes.py tests/api/test_openapi_contract.py -v
uv run ruff check app/domains/leads tests/domains/test_leads.py tests/api/test_lead_routes.py

cd ../../packages/api-client
npm run typecheck
```

结果: 后端任务 9 范围测试通过，`9 passed`；任务 9 涉及文件的 Ruff 检查通过；API client 类型检查通过。

## 当前环境问题

- Docker daemon 未运行，暂时无法启动 `infra/docker/docker-compose.local.yml` 中的 PostgreSQL、Redis 和 MinIO。
- 本机 `localhost:5432` 存在 PostgreSQL 服务，但 `ai_interior` 用户凭据与 `.env.example` 不匹配。
- 因上述原因，任务 3 的 Alembic autogenerate 和 upgrade 使用临时 SQLite 数据库完成验证。

## 下一步

微信端全功能阶段 `任务 W8: 微信端发布验证与开发者工具验收` 已完成。自动验证已通过，开发者工具手动验收已由用户确认通过（2026-05-19）。
