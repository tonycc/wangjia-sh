# 任务 12 管理端重试与人工恢复能力实施计划

> **给 agentic workers 的要求:** 必需子技能: 使用 `superpowers:executing-plans` 按步骤执行本计划。所有步骤使用复选框（`- [ ]`）语法追踪进度。

**目标:** 补齐管理端失败场景重试能力，让失败场景可以重置为待渲染、重新入队，并在管理端详情页提供只针对失败场景的重试操作。

**架构:** 后端在 `RenderJobService` 内集中处理 admin 任务列表和失败场景重试，保证状态机、重试次数、失败原因清理和队列入队保持一致。FastAPI router 只做 HTTP 状态映射；管理端详情页调用既有 API client 的 `retryRenderScene` 并刷新任务详情。

**技术栈:** FastAPI、SQLAlchemy、Pydantic、pytest、Vue 3、Element Plus、TypeScript。

---

## 影响范围

- 修改: `apps/api/app/domains/rendering/service.py`
- 修改: `apps/api/app/domains/rendering/router.py`
- 修改: `apps/api/app/domains/rendering/state_machine.py`
- 修改: `apps/admin-web/src/views/render-jobs/detail.vue`
- 新增: `apps/api/tests/domains/test_scene_retry.py`
- 新增: `apps/api/tests/api/test_scene_retry_routes.py`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`

## 上下游影响

- 上游依赖任务 7 的渲染任务状态机和任务 8 的 worker 队列抽象。
- 本任务不修改数据库结构；`render_scenes.retry_count` 已存在。
- 为了让管理端详情页能拿到任务数据，本任务同时补齐 `GET /api/v1/admin/render-jobs` 列表实现；`GET /api/v1/admin/users` 不属于本任务，继续保持当前状态。
- 重试失败场景时只重置失败场景，不删除已有成功场景 assets。

## 执行步骤

- [x] **步骤 1: 编写失败场景重试的领域测试**

新增 `apps/api/tests/domains/test_scene_retry.py`，验证:

- 失败场景被重置为 `PENDING`
- `failure_reason` 被清空
- `retry_count` 增加
- 原成功场景和 assets 保留
- 关联 job 进入 `RENDERING`
- 队列收到 job id
- 非失败场景和未知场景被拒绝

- [x] **步骤 2: 编写管理端路由测试**

新增 `apps/api/tests/api/test_scene_retry_routes.py`，验证:

- `GET /api/v1/admin/render-jobs` 返回已创建任务
- `POST /api/v1/admin/render-scenes/{scene_id}/retry` 返回 `scene_id`、`PENDING` 和递增后的 `retry_count`
- 未知场景返回 `404`
- 非失败场景返回 `409`

- [x] **步骤 3: 实现后端 service 和状态机**

在 `RenderJobService` 中新增:

- `list_admin_render_jobs`
- `retry_failed_scene`
- `RenderSceneNotFoundError`
- `RenderSceneNotRetryableError`

允许人工重试从 `FAILED` 或 `PARTIAL_READY` 回到 `RENDERING`，并在重试时调用 `queue.enqueue_render_job(job_id)`。

- [x] **步骤 4: 实现 FastAPI 管理端接口**

修改 `apps/api/app/domains/rendering/router.py`:

- `GET /api/v1/admin/render-jobs` 调用 service 列表
- `POST /api/v1/admin/render-scenes/{scene_id}/retry` 调用 service 重试
- 未知场景映射 `404`
- 非失败场景映射 `409`

- [x] **步骤 5: 调整管理端任务详情页**

修改 `apps/admin-web/src/views/render-jobs/detail.vue`，只在失败场景显示重试按钮；重试成功后提示已入队并刷新详情，失败时展示后端错误。

- [x] **步骤 6: 执行验证并更新计划状态**

运行:

```sh
uv run pytest apps/api/tests/domains/test_scene_retry.py apps/api/tests/api/test_scene_retry_routes.py
uv run pytest apps/api/tests
uv run ruff check apps/api/app apps/api/tests
npm --workspace apps/admin-web run typecheck
npm --workspace apps/admin-web run lint
npm --workspace apps/admin-web run build
git diff --check
```

验证通过后，将主实施计划任务 12 状态改为 `已完成`，勾选主任务步骤 1-3，并同步勾选本任务级计划已完成步骤。已执行本步骤列出的全部验证命令，结果均返回 0。
