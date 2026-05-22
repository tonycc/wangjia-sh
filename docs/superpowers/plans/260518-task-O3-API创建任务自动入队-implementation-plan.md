# 任务 O3 API 创建任务自动入队 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 API 创建渲染任务后可以按配置使用 `CeleryRenderJobQueue` 自动入队，使本地完整 demo 不再依赖手工触发 worker pipeline。

**Architecture:** 保持 `RenderJobService` 的 `RenderJobQueue` 适配器边界不变，只在 FastAPI 依赖装配层根据配置选择 `NoopRenderJobQueue` 或 `CeleryRenderJobQueue`。默认后端保持 `noop` 以避免单独运行 API 或测试时误连 Redis；本地一键启动脚本和 `.env.example` 明确启用 `celery`，因为该脚本会同时启动 Redis 和 worker。

**Tech Stack:** FastAPI dependency、Pydantic settings、Celery、pytest、ruff、shell 启动脚本。

**状态:** 已完成

---

## 1. 文件范围

- 修改: `apps/api/app/core/config.py`
- 修改: `.env.example`
- 修改: `apps/api/app/domains/rendering/router.py`
- 修改: `apps/api/tests/api/test_render_job_routes.py`
- 修改: `scripts/start-local.sh`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
- 修改: `docs/superpowers/plans/260518-task-O3-API创建任务自动入队-implementation-plan.md`

## 2. 执行步骤

- [x] **步骤 1: 写配置化 Celery 入队红测**

  修改 `apps/api/tests/api/test_render_job_routes.py`，新增测试:

  ```python
  def test_create_render_job_route_enqueues_celery_task_when_configured(
      monkeypatch: pytest.MonkeyPatch,
  ) -> None:
      context = build_render_job_route_context(
          settings=Settings(render_job_queue_backend="celery"),
      )
      enqueued_job_ids: list[str] = []
      monkeypatch.setattr(
          worker_tasks.process_render_job,
          "delay",
          lambda job_id: enqueued_job_ids.append(job_id),
      )

      try:
          session = login(context.client)
          payload = create_render_job(context.client, session)
      finally:
          app.dependency_overrides.clear()

      assert enqueued_job_ids == [payload["id"]]
  ```

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_render_job_routes.py::test_create_render_job_route_enqueues_celery_task_when_configured -v
  ```

  预期: 先失败，因为 `Settings` 尚无 `render_job_queue_backend`，路由也仍硬编码 `NoopRenderJobQueue`。

  结果: 已完成。红测确认失败，`Settings(render_job_queue_backend="celery")` 触发 `extra_forbidden`，说明配置项尚未接入。

- [x] **步骤 2: 实现配置项和队列工厂**

  修改 `apps/api/app/core/config.py`:

  ```python
  render_job_queue_backend: Literal["noop", "celery"] = "noop"
  ```

  修改 `apps/api/app/domains/rendering/router.py`:

  ```python
  from app.workers.tasks import CeleryRenderJobQueue

  def build_render_job_queue(settings: Settings) -> RenderJobQueue:
      if settings.render_job_queue_backend == "celery":
          return CeleryRenderJobQueue()
      return NoopRenderJobQueue()
  ```

  并在 `get_render_job_service()` 中将 `queue=NoopRenderJobQueue()` 改为 `queue=build_render_job_queue(settings)`。

  结果: 已完成。`render_job_queue_backend` 已接入，路由会在配置为 `celery` 时使用 `CeleryRenderJobQueue`。

- [x] **步骤 3: 更新本地启动配置**

  修改 `.env.example` 增加:

  ```sh
  AI_INTERIOR_RENDER_JOB_QUEUE_BACKEND=celery
  ```

  修改 `scripts/start-local.sh`，在启动 API 和执行迁移前设置:

  ```sh
  export AI_INTERIOR_RENDER_JOB_QUEUE_BACKEND="${AI_INTERIOR_RENDER_JOB_QUEUE_BACKEND:-celery}"
  ```

  这样一键启动本地 demo 时 API 会自动把新任务投递给同时启动的 Celery worker。

  结果: 已完成。`.env.example` 和 `scripts/start-local.sh` 均已启用本地 Celery 入队配置。

- [x] **步骤 4: 运行任务范围验证**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_render_job_routes.py tests/api/test_scene_retry_routes.py tests/workers/test_mock_render_pipeline.py tests/domains/test_render_job_creation.py -v
  uv run ruff check app/core/config.py app/domains/rendering/router.py tests/api/test_render_job_routes.py tests/api/test_scene_retry_routes.py tests/workers/test_mock_render_pipeline.py
  cd ../..
  git diff --check
  ```

  验证结果（2026-05-18）:

  - `uv run pytest tests/api/test_render_job_routes.py tests/api/test_scene_retry_routes.py tests/workers/test_mock_render_pipeline.py tests/domains/test_render_job_creation.py -v`: 通过，`29 passed`。
  - `uv run ruff check app/core/config.py app/domains/rendering/router.py tests/api/test_render_job_routes.py tests/api/test_scene_retry_routes.py tests/workers/test_mock_render_pipeline.py`: 通过。
  - `git diff --check`: 通过。

- [x] **步骤 5: 更新计划状态**

  验证通过后更新:

  - `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
  - `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
  - `docs/superpowers/plans/260518-task-O3-API创建任务自动入队-implementation-plan.md`

  将 O3 标记为 `已完成`，并将 O4 标记为 `未开始（下一项）`。

  更新结果（2026-05-18）:

  - 主实施计划已记录 O3 完成状态和 O4 下一项状态。
  - 后 MVP 系统优化总计划已记录 O3 完成状态和验证结果。
  - 本任务级计划已记录所有步骤完成和验证结果。
