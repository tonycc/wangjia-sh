# 任务 O4 创建渲染任务客户端幂等 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `POST /api/v1/render-jobs` 支持 `Idempotency-Key`，小程序网络重试或重复提交时不会重复创建任务、重复扣减额度或重复入队。

**Architecture:** 在 `render_jobs` 表新增可空 `idempotency_key`，并用 `(user_id, idempotency_key)` 唯一约束保证同一用户同一 key 只对应一个任务；未传 key 时保持现有行为。FastAPI 路由从 `Idempotency-Key` header 读取 key 并传给 `RenderJobService`；领域服务先查已有任务，创建竞态由唯一约束兜底。小程序创建任务时生成并复用一次创建尝试的 key，成功后清理，失败后保留以便用户重试。

**Tech Stack:** FastAPI Header dependency、SQLAlchemy、Alembic、pytest、OpenAPI、openapi-typescript、微信原生小程序 TypeScript。

**状态:** 已完成

---

## 1. 文件范围

- 修改: `apps/api/app/db/models.py`
- 新增: `apps/api/app/db/migrations/versions/260518_add_render_job_idempotency_key.py`
- 修改: `apps/api/app/domains/rendering/service.py`
- 修改: `apps/api/app/domains/rendering/router.py`
- 修改: `apps/api/tests/db/test_models.py`
- 修改: `apps/api/tests/domains/test_render_job_creation.py`
- 修改: `apps/api/tests/api/test_render_job_routes.py`
- 生成: `packages/api-client/openapi.json`
- 生成: `packages/api-client/src/generated/schema.d.ts`
- 修改: `packages/api-client/src/client.ts`
- 修改: `apps/wechat-miniapp/miniprogram/services/api.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/style-select/index.ts`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/index.ts`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
- 修改: `docs/superpowers/plans/260518-task-O4-创建渲染任务客户端幂等-implementation-plan.md`

## 2. 执行步骤

- [x] **步骤 1: 写模型唯一约束红测**

  修改 `apps/api/tests/db/test_models.py`，断言 `render_jobs` 存在:

  ```python
  assert ("user_id", "idempotency_key") in render_job_unique_columns
  ```

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/db/test_models.py::test_unique_constraints_are_declared -v
  ```

  预期: 先失败，因为模型尚未声明 `idempotency_key` 和唯一约束。

  结果: 已完成。红测确认失败，`render_job_unique_columns` 为空，缺少 `("user_id", "idempotency_key")`。

- [x] **步骤 2: 写领域服务幂等红测**

  修改 `apps/api/tests/domains/test_render_job_creation.py`，新增测试:

  ```python
  def test_create_render_job_reuses_existing_job_for_same_idempotency_key(
      db_session: Session,
      user: db_models.User,
  ) -> None:
      service, queue = build_service(db_session)

      first = service.create_render_job(
          user.id,
          create_request(),
          idempotency_key="create-job-key-001",
      )
      second = service.create_render_job(
          user.id,
          create_request(),
          idempotency_key="create-job-key-001",
      )
      render_job_count = db_session.scalar(select(func.count()).select_from(db_models.RenderJob))
      ledger_count = db_session.scalar(
          select(func.count()).select_from(db_models.DailyQuotaLedger)
      )

      assert second.id == first.id
      assert render_job_count == 1
      assert ledger_count == 1
      assert queue.enqueued_job_ids == [first.id]
  ```

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/domains/test_render_job_creation.py::test_create_render_job_reuses_existing_job_for_same_idempotency_key -v
  ```

  预期: 先失败，因为 `create_render_job()` 尚不接受 `idempotency_key` 参数。

  结果: 已完成。红测确认失败，`RenderJobService.create_render_job()` 不接受 `idempotency_key` 参数。

- [x] **步骤 3: 写 API header 幂等红测**

  修改 `apps/api/tests/api/test_render_job_routes.py`，新增测试:

  ```python
  def test_create_render_job_route_is_idempotent_with_idempotency_key(
      client: TestClient,
  ) -> None:
      session = login(client)
      headers = {
          **user_auth_headers(session),
          "Idempotency-Key": "miniapp-create-job-001",
      }

      first_response = client.post(
          "/api/v1/render-jobs",
          headers=headers,
          json={
              "plan_id": "kjl-sz-sunshine-a2",
              "style_template_id": "style-modern-minimal",
          },
      )
      second_response = client.post(
          "/api/v1/render-jobs",
          headers=headers,
          json={
              "plan_id": "kjl-sz-sunshine-a2",
              "style_template_id": "style-modern-minimal",
          },
      )
      quota_response = client.get("/api/v1/quotas/me/today", headers=user_auth_headers(session))

      assert first_response.status_code == 201
      assert second_response.status_code == 201
      assert second_response.json()["id"] == first_response.json()["id"]
      assert quota_response.json()["used"] == 1
  ```

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_render_job_routes.py::test_create_render_job_route_is_idempotent_with_idempotency_key -v
  ```

  预期: 先失败，因为路由尚未读取 `Idempotency-Key`。

  结果: 已完成。红测确认失败，同一 `Idempotency-Key` 第二次请求仍返回 `409`。

- [x] **步骤 4: 实现数据库字段、唯一约束和 migration**

  在 `RenderJob` 增加:

  ```python
  idempotency_key: Mapped[str | None] = mapped_column(String(128))
  UniqueConstraint("user_id", "idempotency_key", name="uq_render_jobs_user_idempotency_key")
  ```

  新增 migration，`upgrade()` 添加可空列并创建唯一约束，`downgrade()` 删除约束和列。SQLite 使用 `batch_alter_table`。

  结果: 已完成。`RenderJob` 已新增 `idempotency_key` 和唯一约束，并新增 `260518_add_render_job_idempotency_key.py` migration。

- [x] **步骤 5: 实现服务和 API header 幂等**

  修改 `RenderJobService.create_render_job()` 签名:

  ```python
  def create_render_job(
      self,
      user_id: str,
      request: CreateRenderJobRequest,
      idempotency_key: str | None = None,
  ) -> RenderJob:
  ```

  当 key 存在时先查询已有任务；创建新任务时写入 `idempotency_key`；捕获唯一冲突后回滚并返回已有任务。修改路由从 `Idempotency-Key` header 读取 key 并传入服务。

  结果: 已完成。三条目标红测已翻绿，同一 `Idempotency-Key` 重复请求会返回同一任务，并保持额度只扣一次。

- [x] **步骤 6: 更新 API client 与小程序**

  执行 OpenAPI 导出和生成:

  ```sh
  cd apps/api
  uv run python scripts/export_openapi.py
  cd ../../packages/api-client
  npm run generate
  ```

  修改 `packages/api-client/src/client.ts`，`createRenderJob(body, options?)` 支持传入 `idempotencyKey` 并写入 `Idempotency-Key` header。

  修改小程序:

  - `apps/wechat-miniapp/miniprogram/services/api.ts` 支持 `headers` 和 `createRenderJob(body, options?)`。
  - `style-select/index.ts` 和 `render-result/index.ts` 为当前创建尝试生成并复用 idempotency key，成功后清理。

  结果: 已完成。OpenAPI 已重新导出，API client 已重新生成；小程序创建任务和重新生成任务会传递页面级幂等键。

- [x] **步骤 7: 运行任务范围验证**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/db/test_models.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py tests/api/test_openapi_contract.py -v
  uv run ruff check app/db/models.py app/domains/rendering/service.py app/domains/rendering/router.py tests/db/test_models.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py
  AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-o4-idempotency-upgrade.db uv run alembic upgrade head
  cd ../..
  npm --prefix packages/api-client run typecheck
  npm --prefix apps/wechat-miniapp run typecheck
  npm --prefix apps/wechat-miniapp run lint
  git diff --check
  ```

  验证结果（2026-05-18）:

  - `uv run pytest tests/db/test_models.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py tests/api/test_openapi_contract.py -v`: 通过，`24 passed`。
  - `uv run ruff check app/db/models.py app/domains/rendering/service.py app/domains/rendering/router.py tests/db/test_models.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py`: 通过。
  - `AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-o4-idempotency-upgrade.db uv run alembic upgrade head`: 通过。
  - `npm --prefix packages/api-client run typecheck`: 通过。
  - `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
  - `npm --prefix apps/wechat-miniapp run lint`: 通过。
  - `git diff --check`: 通过。

- [x] **步骤 8: 更新计划状态**

  验证通过后更新:

  - `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
  - `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
  - `docs/superpowers/plans/260518-task-O4-创建渲染任务客户端幂等-implementation-plan.md`

  将 O4 标记为 `已完成`，并将 O5 标记为 `未开始（下一项）`。

  更新结果（2026-05-18）:

  - 主实施计划已记录 O4 完成状态和 O5 下一项状态。
  - 后 MVP 系统优化总计划已记录 O4 完成状态和验证结果。
  - 本任务级计划已记录所有步骤完成和验证结果。
