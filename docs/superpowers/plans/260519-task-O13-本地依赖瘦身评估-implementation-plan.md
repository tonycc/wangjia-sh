# 任务 O13 本地依赖瘦身评估 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:test-driven-development and superpowers:verification-before-completion. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让本地最小 demo 尽量少依赖可选服务，同时保留真实 worker 所需的 Celery/Redis 能力。

**Architecture:** 新增轻量本地启动模式作为默认路径，使用 SQLite、local storage 和 inline mock 渲染队列，不启动 Docker、Redis、Celery worker 或 MinIO；保留 `--full` 模式启动 PostgreSQL、Redis、Celery worker，必要时通过 `--with-minio` 启动 MinIO。API 的渲染队列适配器继续由 `render_job_queue_backend` 配置选择，新增 `inline` 选项用于本地 demo 同步推进 mock 渲染。

**Tech Stack:** FastAPI dependency、Pydantic settings、SQLAlchemy、Celery worker 适配器边界、Bash 启动脚本、Docker Compose profiles、pytest、Ruff、Markdown。

**状态:** 已完成

---

## 1. 文件范围

- 修改: `apps/api/app/core/config.py`
- 修改: `apps/api/app/domains/rendering/router.py`
- 修改: `apps/api/app/workers/tasks.py`
- 修改: `apps/api/tests/api/test_render_job_routes.py`
- 修改: `scripts/start-local.sh`
- 修改: `infra/docker/docker-compose.local.yml`
- 修改: `.env.example`
- 修改: `package.json`
- 修改: `docs/runbooks/local-development.md`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
- 修改: `docs/superpowers/plans/260519-task-O13-本地依赖瘦身评估-implementation-plan.md`

## 2. 执行步骤

- [x] **步骤 1: 写轻量队列红测**

  新增测试覆盖:

  - `Settings(render_job_queue_backend="inline")` 可被接受。
  - API 创建渲染任务在 `inline` 队列下会直接推进 mock pipeline，返回 `SUCCEEDED` 和渲染资产。

  预期: 先失败，因为当前配置只支持 `noop` / `celery`。

  结果: 已完成。红测确认失败，`Settings(render_job_queue_backend="inline")` 触发 literal 校验错误。

- [x] **步骤 2: 实现 inline 渲染队列**

  - `render_job_queue_backend` 增加 `inline`。
  - 新增 `InlineRenderJobQueue`，复用 worker pipeline 构建逻辑，但不通过 Redis/Celery 投递。
  - `build_render_job_queue()` 按配置返回 `NoopRenderJobQueue`、`CeleryRenderJobQueue` 或 `InlineRenderJobQueue`。

  结果: 已完成。`inline` 队列已接入配置和路由装配，目标测试已从红转绿。

- [x] **步骤 3: 改造本地启动脚本和依赖配置**

  - `scripts/start-local.sh` 默认使用轻量模式: SQLite + local storage + inline queue + API + 管理端。
  - 增加 `--full` 模式: PostgreSQL + Redis + Celery worker + API + 管理端。
  - 增加 `--with-minio` 选项，让 MinIO 只在需要兼容 S3 本地调试时启动。
  - `infra/docker/docker-compose.local.yml` 将 MinIO 放入可选 profile。
  - `.env.example` 和 `package.json` 体现默认轻量模式与完整模式入口。

  结果: 已完成。`scripts/start-local.sh --check`、`--full --check`、`--full --with-minio --check` 已通过。

- [x] **步骤 4: 更新本地 runbook 和计划状态**

  - `docs/runbooks/local-development.md` 更新轻量模式、完整模式、MinIO 可选说明。
  - 主实施计划和后 MVP 优化总计划记录 O13 完成内容。

  结果: 已完成。本地 runbook、主实施计划和后 MVP 优化总计划均已同步轻量/完整模式口径。

- [x] **步骤 5: 运行验证**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_render_job_routes.py tests/workers/test_mock_render_pipeline.py -v
  uv run ruff check app/core/config.py app/domains/rendering/router.py app/workers/tasks.py tests/api/test_render_job_routes.py tests/workers/test_mock_render_pipeline.py
  cd ../..
  scripts/start-local.sh --check
  scripts/start-local.sh --full --check
  scripts/start-local.sh --full --with-minio --check
  git diff --check
  ```

  结果: 已完成。后端回归、Ruff、脚本语法检查、轻量/完整/完整加 MinIO check 和 `git diff --check` 均已通过。

- [x] **步骤 6: 收尾状态同步**

  验证通过后:

  - 将本任务状态标记为 `已完成`。
  - 在主实施计划和后 MVP 优化总计划写入验证结果。
  - 如存在未验证的 Docker daemon 启动项，明确记录只完成了静态脚本检查。

  结果: 已完成。O13 状态已同步为 `已完成`；本任务未启动长期本地服务或 Docker daemon，只完成脚本静态检查。

## 3. 验证结果

验证时间: 2026-05-19

- `uv run pytest tests/api/test_render_job_routes.py tests/workers/test_mock_render_pipeline.py -v`: 通过，`24 passed`。
- `uv run ruff check app/core/config.py app/domains/rendering/router.py app/domains/rendering/service.py app/workers/tasks.py tests/api/test_render_job_routes.py tests/workers/test_mock_render_pipeline.py`: 通过。
- `bash -n scripts/start-local.sh`: 通过。
- `scripts/start-local.sh --check`: 通过。
- `scripts/start-local.sh --full --check`: 通过。
- `scripts/start-local.sh --full --with-minio --check`: 通过。
- `git diff --check`: 通过。
