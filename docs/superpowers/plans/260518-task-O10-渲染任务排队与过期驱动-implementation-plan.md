# 任务 O10 渲染任务排队与过期驱动 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:test-driven-development and superpowers:verification-before-completion. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 增加显式 `QUEUED` 状态和过期驱动，让前端能区分“已派发等待 worker”和“正在渲染”，并让长时间未完成任务自动进入 `EXPIRED`。

**Architecture:** 在 `RenderJobStatus`、状态机和 DB check constraint 中加入 `QUEUED`。创建任务完成结构解析并入队后落库为 `QUEUED`，worker 从 `QUEUED` 推进到 `RENDERING`。新增领域方法 `expire_stale_jobs()` 和 Celery beat 任务 `expire_stale_render_jobs`，按 `updated_at` 超时阈值把 active 状态任务推进到 `EXPIRED`。本任务涉及 OpenAPI enum 变更，必须重新导出 OpenAPI、生成 API client，并补齐管理端和小程序枚举映射。

**Tech Stack:** FastAPI、Pydantic v2、SQLAlchemy、Alembic、Celery beat、pytest、Ruff、OpenAPI、Vue 3、微信原生小程序 TypeScript。

**状态:** 已完成

---

## 1. 文件范围

- 修改: `apps/api/app/core/config.py`
- 修改: `apps/api/app/db/models.py`
- 新增: `apps/api/app/db/migrations/versions/260518_add_render_job_queued_status.py`
- 修改: `apps/api/app/domains/rendering/schemas.py`
- 修改: `apps/api/app/domains/rendering/state_machine.py`
- 修改: `apps/api/app/domains/rendering/service.py`
- 修改: `apps/api/app/domains/rendering/pipeline.py`
- 修改: `apps/api/app/workers/celery_app.py`
- 修改: `apps/api/app/workers/tasks.py`
- 修改: `apps/api/tests/domains/test_render_status.py`
- 修改: `apps/api/tests/domains/test_render_state_machine.py`
- 修改: `apps/api/tests/domains/test_render_job_creation.py`
- 修改: `apps/api/tests/api/test_render_job_routes.py`
- 修改: `apps/api/tests/api/test_user_render_job_routes.py`
- 修改: `apps/api/tests/workers/test_mock_render_pipeline.py`
- 生成: `packages/api-client/openapi.json`
- 生成: `packages/api-client/src/generated/schema.d.ts`
- 修改: `apps/wechat-miniapp/miniprogram/models/render.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-wait/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/task-list/index.ts`
- 修改: `apps/admin-web/src/views/dashboard/index.vue`
- 修改: `apps/admin-web/src/views/render-jobs/index.vue`
- 修改: `apps/admin-web/src/views/render-jobs/detail.vue`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
- 修改: `docs/superpowers/plans/260518-task-O10-渲染任务排队与过期驱动-implementation-plan.md`

## 2. 执行步骤

- [x] **步骤 1: 写 `QUEUED` 状态红测**

  修改状态相关测试，断言:

  - `RenderJobStatus` 顺序包含 `QUEUED`，位于 `STRUCTURE_READY` 和 `RENDERING` 之间。
  - 状态机允许 `STRUCTURE_READY -> QUEUED -> RENDERING`。
  - active 状态包含 `QUEUED`，允许 `QUEUED -> EXPIRED`。
  - 创建渲染任务后返回 `QUEUED`。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/domains/test_render_status.py tests/domains/test_render_state_machine.py tests/domains/test_render_job_creation.py::test_create_render_job_persists_job_scenes_quota_and_queue -v
  ```

  预期: 先失败，因为 `QUEUED` 尚不存在，创建任务仍返回 `STRUCTURE_READY`。

  结果: 已完成。红测确认失败，`RenderJobStatus.QUEUED` 尚不存在。

- [x] **步骤 2: 写过期驱动红测**

  修改或新增领域和 worker 测试，断言:

  - `RenderJobService.expire_stale_jobs(now=..., expire_after_minutes=30)` 会把超过阈值的 `QUEUED` 和 `RENDERING` 任务设为 `EXPIRED`。
  - 终态任务不会被改写。
  - `expire_stale_render_jobs` Celery task 调用服务并返回过期数量。
  - Celery app 配置 beat schedule，定期调用 `expire_stale_render_jobs`。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/domains/test_render_job_creation.py::test_expire_stale_jobs_marks_active_jobs_expired tests/workers/test_mock_render_pipeline.py::test_expire_stale_render_jobs_task_expires_active_jobs tests/workers/test_mock_render_pipeline.py::test_celery_app_declares_expiry_beat_schedule -v
  ```

  预期: 先失败，因为过期服务和 beat task 尚不存在。

  结果: 已完成。红测确认失败，`RenderJobService.expire_stale_jobs`、`worker_tasks.expire_stale_render_jobs` 和 Celery beat schedule 均尚不存在。

- [x] **步骤 3: 实现后端状态机、服务和 migration**

  - `RenderJobStatus` 增加 `QUEUED`。
  - DB check constraint 增加 `QUEUED`，新增 Alembic migration。
  - `RenderJobService._creation_ready_status()` 返回 `QUEUED`，并验证主线流转。
  - `RenderPipeline._advance_to_rendering()` 支持从 `QUEUED` 进入 `RENDERING`。
  - `RenderJobService.expire_stale_jobs()` 按 `updated_at <= cutoff` 将 active job 转为 `EXPIRED`。
  - `Settings` 增加 `render_job_expire_after_minutes` 和 `render_job_expiry_check_interval_seconds`。
  - `workers.tasks.expire_stale_render_jobs` 调用服务方法。
  - `workers.celery_app` 增加 beat schedule。

  结果: 已完成。`QUEUED` 状态、状态机、DB 约束 migration、创建任务状态、pipeline 推进、过期服务和 Celery beat task 已实现；目标红测已通过。

- [x] **步骤 4: 导出 OpenAPI、生成 API client 并修前端枚举映射**

  执行:

  ```sh
  cd apps/api
  uv run python scripts/export_openapi.py
  cd ../../packages/api-client
  npm run generate
  ```

  然后补齐:

  - 小程序 `RENDER_JOB_STATUS_TEXT`、等待态集合、等待页进度和阶段计算。
  - 小程序任务中心 running 状态。
  - 管理端状态筛选和状态文案。

  结果: 已完成。OpenAPI 已导出，API client 已生成，小程序和管理端均已补齐 `QUEUED` 状态文案、等待态和筛选映射。

- [x] **步骤 5: 运行任务范围验证**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/domains/test_render_status.py tests/domains/test_render_state_machine.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py tests/api/test_user_render_job_routes.py tests/workers/test_mock_render_pipeline.py tests/api/test_openapi_contract.py -v
  uv run ruff check app/core/config.py app/db/models.py app/domains/rendering app/workers tests/domains/test_render_status.py tests/domains/test_render_state_machine.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py tests/api/test_user_render_job_routes.py tests/workers/test_mock_render_pipeline.py
  AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-o10-queued-expiry-upgrade.db uv run alembic upgrade head
  cd ../..
  npm --prefix packages/api-client run typecheck
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  npm --prefix apps/admin-web run typecheck
  npm --prefix apps/admin-web run lint
  git diff --check
  ```

  验证结果（2026-05-18）:

  - `uv run pytest tests/domains/test_render_status.py tests/domains/test_render_state_machine.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py tests/api/test_user_render_job_routes.py tests/workers/test_mock_render_pipeline.py tests/api/test_openapi_contract.py -v`: 通过，`59 passed`。
  - `uv run ruff check app/core/config.py app/db/models.py app/domains/rendering app/workers tests/domains/test_render_status.py tests/domains/test_render_state_machine.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py tests/api/test_user_render_job_routes.py tests/workers/test_mock_render_pipeline.py`: 通过。
  - `AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-o10-queued-expiry-upgrade.db uv run alembic upgrade head`: 通过。
  - `npm --prefix packages/api-client run typecheck`: 通过。
  - `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
  - `npm --prefix apps/wechat-miniapp run lint`: 通过。
  - `npm --prefix apps/admin-web run typecheck`: 通过。
  - `npm --prefix apps/admin-web run lint`: 通过。
  - `git diff --check`: 通过。

- [x] **步骤 6: 更新计划状态**

  验证通过后更新:

  - `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
  - `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
  - `docs/superpowers/plans/260518-task-O10-渲染任务排队与过期驱动-implementation-plan.md`

  将 O10 标记为 `已完成`，并将 O11 标记为 `未开始（下一项）`。

  更新结果（2026-05-19）:

  - 主实施计划已记录 O10 完成状态和 O11 下一项状态。
  - 后 MVP 系统优化总计划已记录 O10 完成状态和验证结果。
  - 本任务级计划已记录所有步骤完成和验证结果。
