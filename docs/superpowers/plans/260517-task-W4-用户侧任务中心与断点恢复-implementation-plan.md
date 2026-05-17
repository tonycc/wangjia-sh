# 任务 W4: 用户侧任务中心与断点恢复实施计划

状态: 已完成

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 新增用户侧渲染任务中心和任务详情页，让用户离开等待页后仍可查看历史任务、恢复等待或进入结果页。

**Architecture:** 后端在现有渲染任务领域新增当前用户任务列表 API，不新增数据库表，复用 `render_jobs`、`render_scenes`、`floor_plan_snapshots`、`style_templates` 关系。API 契约仍以后端 Pydantic schema 和 FastAPI 路由为源，导出 OpenAPI 后生成 `packages/api-client` 类型，小程序通过 `services/api.ts` 消费生成类型。小程序新增 `task-list` 和 `task-detail` 页面，并将等待页超时后的“稍后查看”导向任务中心；底部 tab 导航不在 W4 启用，作为 W4.5 单独实施。

**Tech Stack:** FastAPI、Pydantic v2、SQLAlchemy、pytest、OpenAPI、微信原生小程序 TypeScript/WXML/WXSS、现有 `wx.request` API 适配层。

---

## 涉及文件或模块

- 修改: `apps/api/app/domains/rendering/schemas.py`
- 修改: `apps/api/app/domains/rendering/router.py`
- 修改: `apps/api/app/domains/rendering/service.py`
- 新增: `apps/api/tests/api/test_user_render_job_routes.py`
- 生成: `packages/api-client/openapi.json`
- 生成: `packages/api-client/src/generated/schema.d.ts`
- 修改: `apps/wechat-miniapp/miniprogram/app.json`
- 新增: `apps/wechat-miniapp/miniprogram/pages/task-list/index.json`
- 新增: `apps/wechat-miniapp/miniprogram/pages/task-list/index.ts`
- 新增: `apps/wechat-miniapp/miniprogram/pages/task-list/index.wxml`
- 新增: `apps/wechat-miniapp/miniprogram/pages/task-list/index.wxss`
- 新增: `apps/wechat-miniapp/miniprogram/pages/task-detail/index.json`
- 新增: `apps/wechat-miniapp/miniprogram/pages/task-detail/index.ts`
- 新增: `apps/wechat-miniapp/miniprogram/pages/task-detail/index.wxml`
- 新增: `apps/wechat-miniapp/miniprogram/pages/task-detail/index.wxss`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-wait/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-wait/index.wxml`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-wait/index.wxss`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/services/api.ts`
- 修改: `apps/wechat-miniapp/scripts/validate-project-config.mjs`
- 修改: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`
- 修改: `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md`
- 修改: `docs/project-progress.md`

## 上下游影响

- 上游依赖: W2 的 session/路由守卫、现有 `GET /api/v1/render-jobs/{job_id}` 详情 API 和本地最新任务缓存。
- 下游影响: W5 等待页与结果页完整状态会复用任务中心入口和任务详情页。
- 下游影响: W4.5 底部 tab 导航会把 `task-list` 提升为 `任务` tab，W4 页面不能依赖等待页 query 才能正常加载。
- API 契约影响: 新增 `GET /api/v1/users/me/render-jobs`，新增列表查询参数 `status` 和列表响应 schema。
- 数据库影响: 不新增表，不新增 migration；新增 schema 字段 `created_at`、`updated_at` 来源于已有 `TimestampMixin`。
- 安全影响: 当前接口继续使用现有 `X-Mock-User-Id` 认证边界，只返回当前用户任务，不泄露其他用户任务。
- 本地真实测试影响: 保留 `apps/wechat-miniapp/project.config.json` 中真实 AppID 本地改动，不纳入提交。

## 开发步骤

- [x] **步骤 1: 建立 W4 分支并记录基线**

  当前分支应为:

  ```sh
  git branch --show-current
  ```

  预期: `codex/w4-task-center-resume`。

  运行基线验证:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_render_job_routes.py -v
  cd ../..
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

  预期: 当前基线通过；`apps/wechat-miniapp/project.config.json` 如仍为唯一未提交本地改动，不纳入 W4 提交。

- [x] **步骤 2: 编写失败的后端用户任务列表契约测试**

  新增 `apps/api/tests/api/test_user_render_job_routes.py`，覆盖:

  - `GET /api/v1/users/me/render-jobs` 未带 `X-Mock-User-Id` 返回 `401`。
  - 当前用户创建任务后，列表返回该任务，包含 `id`、`status`、`floor_plan_snapshot`、`style_template`、`completed_scene_count`、`failed_scene_count`、`failure_summary`、`created_at`、`updated_at`。
  - 两个用户各自创建任务后，用户 A 的列表不返回用户 B 的任务。
  - `status=STRUCTURE_READY` 能返回匹配任务，`status=FAILED` 不返回非失败任务。

  测试辅助函数沿用 `tests/api/test_render_job_routes.py` 的 sqlite fixture、`mock-wechat-login` 和 `POST /api/v1/render-jobs` 创建流程。状态过滤测试可直接用当前创建出的 `STRUCTURE_READY` 状态，不需要手动改数据库。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_user_render_job_routes.py -v
  ```

  预期: 失败，原因是 `/api/v1/users/me/render-jobs` 路由不存在。

- [x] **步骤 3: 扩展后端 schema**

  修改 `apps/api/app/domains/rendering/schemas.py`:

  - `RenderJob` 新增:

    ```py
    created_at: datetime | None = None
    updated_at: datetime | None = None
    ```

  - 新增 `RenderJobListItem`，字段包含:

    ```py
    id: str
    status: RenderJobStatus
    floor_plan_snapshot: FloorPlanSnapshot | None = None
    style_template: StyleTemplate | None = None
    completed_scene_count: int = 0
    failed_scene_count: int = 0
    failure_summary: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    ```

  说明: 列表项不返回 `structure_snapshot` 和完整 `scenes`，降低小程序任务中心首屏数据量；任务详情继续调用现有详情 API。

- [x] **步骤 4: 实现后端 service 列表能力**

  修改 `apps/api/app/domains/rendering/service.py`:

  - 新增 `list_user_render_jobs(user_id: str, status: RenderJobStatus | None = None) -> list[RenderJobListItem]`。
  - 查询 `RenderJob.user_id == user_id`。
  - 如传入 `status`，增加 `RenderJob.status == status.value` 条件。
  - 按 `updated_at desc`、`created_at desc` 排序。
  - 使用 `selectinload` 加载 `floor_plan_snapshot`、`style_template`、`scenes`。
  - 新增 `_to_render_job_list_item_schema(job)` 复用完成/失败场景数量统计。
  - `_to_render_job_schema(job)` 同步填充 `created_at`、`updated_at`。

- [x] **步骤 5: 新增用户任务列表路由**

  修改 `apps/api/app/domains/rendering/router.py`:

  - 导入 `RenderJobListItem` 和 `RenderJobStatus`。
  - 新增:

    ```py
    @router.get("/api/v1/users/me/render-jobs", response_model=list[RenderJobListItem])
    def list_user_render_jobs(
        service: Annotated[RenderJobService, Depends(get_render_job_service)],
        status_filter: Annotated[RenderJobStatus | None, Query(alias="status")] = None,
        mock_user_id: Annotated[str | None, Header(alias="X-Mock-User-Id")] = None,
    ) -> list[RenderJobListItem]:
    ```

  - 未带 `X-Mock-User-Id` 返回 `401`。
  - 调用 `service.list_user_render_jobs(mock_user_id, status_filter)`。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_user_render_job_routes.py -v
  uv run pytest tests/api/test_render_job_routes.py -v
  ```

  预期: 全部通过。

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

  - `packages/api-client/openapi.json` 包含 `/api/v1/users/me/render-jobs`。
  - `packages/api-client/src/generated/schema.d.ts` 包含 `RenderJobListItem`。

- [x] **步骤 7: 扩展小程序 API service**

  修改 `apps/wechat-miniapp/miniprogram/services/api.ts`:

  - 新增类型:

    ```ts
    export type RenderJobListItem = components["schemas"]["RenderJobListItem"];
    export type RenderJobStatusFilter = components["schemas"]["RenderJobStatus"];
    ```

  - 新增 `listUserRenderJobs(status?: RenderJobStatusFilter): Promise<RenderJobListItem[]>`。
  - 方法使用 `GET /api/v1/users/me/render-jobs`，`auth: true`，按需传 `query: { status }`。

- [x] **步骤 8: 更新小程序项目和 UI 契约红灯**

  修改 `apps/wechat-miniapp/scripts/validate-project-config.mjs`:

  - `protectedPages` 增加 `pages/task-list/index`、`pages/task-detail/index`。
  - 检查 `app.json` 注册 `pages/task-list/index` 和 `pages/task-detail/index`。

  修改 `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`:

  - 增加 `task-list` 关键文案: `任务中心`、`全部`、`进行中`、`查看详情`。
  - 增加 `task-detail` 关键文案: `任务详情`、`户型信息`、`场景进度`、`查看结果`、`继续等待`。
  - 增加等待页关键文案: `任务中心查看`、`继续等待`。

  运行:

  ```sh
  npm --prefix apps/wechat-miniapp run validate:project
  npm --prefix apps/wechat-miniapp run validate:ui
  ```

  预期: 失败，原因是任务中心和任务详情页面尚未创建、等待页超时入口尚未展示。

- [x] **步骤 9: 新增任务中心页面**

  新增:

  - `apps/wechat-miniapp/miniprogram/pages/task-list/index.json`
  - `apps/wechat-miniapp/miniprogram/pages/task-list/index.ts`
  - `apps/wechat-miniapp/miniprogram/pages/task-list/index.wxml`
  - `apps/wechat-miniapp/miniprogram/pages/task-list/index.wxss`

  页面行为:

  - `onLoad` 调用 `guardProtectedPage({ requirePhoneBound: true })`。
  - 页面必须能作为独立入口运行，为 W4.5 提升为 `任务` tab 预留；不得依赖等待页传参。
  - 筛选项:
    - 全部: 不传 status。
    - 进行中: 前端聚合 `CREATED`、`PLAN_RESOLVED`、`STRUCTURE_READY`、`RENDERING`，可先请求全部后本地过滤。
    - 已完成: `SUCCEEDED` 和 `PARTIAL_READY` 本地过滤。
    - 失败: `FAILED` 和 `EXPIRED` 本地过滤。
  - `loadJobs()` 调用 `listUserRenderJobs()`，并映射为 `TaskListItemView`。
  - 点击任务:
    - 终态且有结果的任务进入 `/pages/render-result/index?jobId=...`。
    - 其他任务进入 `/pages/task-detail/index?jobId=...`。
  - 空态展示 `暂无任务`。

- [x] **步骤 10: 新增任务详情页面**

  新增:

  - `apps/wechat-miniapp/miniprogram/pages/task-detail/index.json`
  - `apps/wechat-miniapp/miniprogram/pages/task-detail/index.ts`
  - `apps/wechat-miniapp/miniprogram/pages/task-detail/index.wxml`
  - `apps/wechat-miniapp/miniprogram/pages/task-detail/index.wxss`

  页面行为:

  - `onLoad` 守卫登录和手机号绑定。
  - 从 query 或 `getLatestRenderJob()` 读取 `jobId`。
  - 调用 `getRenderJob(jobId)` 获取详情。
  - 展示任务状态、户型信息、风格信息、场景进度。
  - `handleViewResult()` 跳转 `/pages/render-result/index?jobId=...`。
  - `handleContinueWait()` 跳转 `/pages/render-wait/index?jobId=...`。
  - `handleBackToTasks()` 跳转 `/pages/task-list/index`。

- [x] **步骤 11: 等待页断点恢复**

  修改 `apps/wechat-miniapp/miniprogram/pages/render-wait/index.ts`:

  - data 增加 `waitBudgetExceeded: false`。
  - 超过 `env.renderWaitBudgetMs` 时:
    - 停止轮询。
    - 设置 `waitBudgetExceeded: true`。
    - 保留 `jobId` 和最新任务缓存。
  - 新增:
    - `handleContinueWait()`：重置 `waitStartedAt`、`waitBudgetExceeded=false`，恢复轮询。
    - `handleOpenTaskCenter()`：`wx.navigateTo({ url: "/pages/task-list/index" })`。
    - `handleSubmitLead()`：跳转 `/pages/lead-submit/index?jobId=...`。

  修改 `index.wxml`:

  - `waitBudgetExceeded` 时展示操作区:
    - `继续等待`
    - `稍后到任务中心查看`
    - `提交咨询`

  修改 `index.wxss`:

  - 新增 `.resume-card` 和 `.resume-primary` 操作区样式。

- [x] **步骤 12: 注册页面并补齐结果页入口**

  修改 `apps/wechat-miniapp/miniprogram/app.json`，注册:

  - `pages/task-list/index`
  - `pages/task-detail/index`

  修改 `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts`:

  - `handleBackHome()` 保持返回户型选择。
  - 新增 `handleOpenTaskCenter()` 跳转任务中心。

  如 WXML 增加任务中心按钮，保持按钮文案为 `查看任务中心`。

- [x] **步骤 13: 自动验证**

  执行:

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

  预期: 全部通过。

- [x] **步骤 14: 更新计划和进度文档**

  验证通过后:

  - 将本计划状态改为 `已完成`。
  - 将 `docs/superpowers/plans/260517-wechat-miniapp-full-function-implementation-plan.md` 中 W4 状态改为 `已完成`，W4.5 标记为 `未开始（下一项）`，W5 保持 `未开始`。
  - 在 `docs/project-progress.md` 记录 W4 完成内容和验证结果。

## 验证方式

- 后端新接口测试: `uv run pytest tests/api/test_user_render_job_routes.py -v`
- 后端渲染任务回归: `uv run pytest tests/api/test_render_job_routes.py -v`
- 后端 lint: `uv run ruff check app tests`
- API client: `npm --prefix packages/api-client run typecheck`
- 小程序项目配置校验: `npm --prefix apps/wechat-miniapp run validate:project`
- 小程序 UI 契约校验: `npm --prefix apps/wechat-miniapp run validate:ui`
- 小程序 TypeScript: `npm --prefix apps/wechat-miniapp run typecheck`
- 小程序 lint: `npm --prefix apps/wechat-miniapp run lint`
- 空白检查: `git diff --check`

## 风险与约束

- 本任务只做当前用户任务列表和断点恢复，不做任务删除、批量管理、支付或重新生成。
- 本任务不启用底部 tab 导航；底部 tab 已纳入 W4.5，开始 W4.5 前必须另建任务级实施计划。
- 列表筛选先以后端单状态过滤和前端聚合多状态实现，避免为很小范围引入复杂查询 DSL。
- `RenderJob.created_at`、`updated_at` 是现有数据库字段暴露到 schema，不需要 migration。
- 小程序页面必须继续遵守 W2 的登录和手机号绑定守卫。
- 不提交真实 AppID、AppSecret、手机号、openid 或其他个人信息。
