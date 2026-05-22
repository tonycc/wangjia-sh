# 任务 O2 额度扣减并发安全 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 保证同一用户并发创建渲染任务时不会突破每日免费额度，并保留同一 `render_job_id` 的扣减幂等。

**Architecture:** 在 PostgreSQL 上通过锁定 `users` 行串行化同一用户的额度扣减检查，避免两个不同 `render_job_id` 同时看到剩余额度。数据库层为 `daily_quota_ledger(user_id, quota_date, render_job_id)` 增加唯一约束，捕获同一渲染任务重复扣减的竞态并转为幂等返回。

**Tech Stack:** SQLAlchemy 2.x、Alembic、pytest、SQLite 测试数据库、PostgreSQL SQL 编译断言。

**状态:** 已完成

---

## 1. 文件范围

- 修改: `apps/api/app/db/models.py`
- 新增: `apps/api/app/db/migrations/versions/260518_add_daily_quota_ledger_unique_constraint.py`
- 修改: `apps/api/app/domains/quotas/service.py`
- 修改: `apps/api/tests/db/test_models.py`
- 修改: `apps/api/tests/domains/test_quota_service.py`
- 修改: `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改: `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
- 修改: `docs/superpowers/plans/260518-task-O2-额度扣减并发安全-implementation-plan.md`

## 2. 执行步骤

- [x] **步骤 1: 写唯一约束失败测试**

  修改 `apps/api/tests/db/test_models.py`，断言 `daily_quota_ledger` 存在唯一约束:

  ```python
  assert ("user_id", "quota_date", "render_job_id") in quota_unique_columns
  ```

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/db/test_models.py::test_unique_constraints_are_declared -v
  ```

  预期: 先失败，因为模型尚未声明该唯一约束。

  结果: 已完成。红测确认失败，`quota_unique_columns` 中缺少 `("user_id", "quota_date", "render_job_id")`。

- [x] **步骤 2: 写行锁 SQL 失败测试**

  修改 `apps/api/tests/domains/test_quota_service.py`，新增测试编译额度锁查询的 PostgreSQL SQL，断言包含 `FOR UPDATE`。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/domains/test_quota_service.py::test_user_quota_lock_statement_uses_for_update_for_postgresql -v
  ```

  预期: 先失败，因为锁查询构造函数尚不存在。

  结果: 已完成。红测确认失败，`quota_service_module.build_user_quota_lock_statement` 尚不存在。

- [x] **步骤 3: 写唯一冲突幂等失败测试**

  修改 `apps/api/tests/domains/test_quota_service.py`，模拟扣减提交前另一事务已插入相同 `render_job_id` 的 ledger，断言服务捕获唯一冲突后返回幂等摘要，并且 ledger 仍只有一条。

  运行:

  ```sh
  cd apps/api
  uv run pytest tests/domains/test_quota_service.py::test_deduct_for_render_job_handles_unique_conflict_as_idempotent -v
  ```

  预期: 先失败，因为当前没有唯一约束，也没有 `IntegrityError` 幂等处理。

  结果: 已完成。红测确认失败，竞态注入后当前实现会产生两条 ledger，`summary.used` 为 `2`。

- [x] **步骤 4: 实现模型唯一约束与 Alembic migration**

  在 `DailyQuotaLedger.__table_args__` 增加:

  ```python
  UniqueConstraint(
      "user_id",
      "quota_date",
      "render_job_id",
      name="uq_daily_quota_ledger_user_date_render_job",
  )
  ```

  新增 migration，`upgrade()` 创建约束，`downgrade()` 删除约束。SQLite 批处理模式下使用 `batch_alter_table`。

  结果: 已完成。模型已声明唯一约束，并新增 `260518_add_daily_quota_ledger_unique_constraint.py` migration。

- [x] **步骤 5: 实现行锁和唯一冲突处理**

  在 `QuotaService.deduct_for_render_job()` 中:

  - 使用 `SELECT users ... FOR UPDATE` 锁定当前用户行。
  - 在锁内检查同一 `render_job_id` 是否已有扣减。
  - 在锁内检查今日剩余额度。
  - 插入 ledger 并提交。
  - 捕获 `IntegrityError`，回滚后重新查询相同 `render_job_id` 扣减；如果存在则返回当前摘要，否则重新抛出。

  结果: 已完成。三条红测已翻绿，确认唯一约束、PostgreSQL `FOR UPDATE` SQL 和唯一冲突幂等处理生效。

- [x] **步骤 6: 运行任务范围验证**

  执行:

  ```sh
  cd apps/api
  uv run pytest tests/db/test_models.py tests/domains/test_quota_service.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py -v
  uv run ruff check app/db/models.py app/domains/quotas/service.py tests/db/test_models.py tests/domains/test_quota_service.py
  AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-o2-quota-upgrade.db uv run alembic upgrade head
  git diff --check
  ```

  验证结果（2026-05-18）:

  - `uv run pytest tests/db/test_models.py tests/domains/test_quota_service.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py -v`: 通过，`27 passed`。
  - `uv run ruff check app/db/models.py app/domains/quotas/service.py tests/db/test_models.py tests/domains/test_quota_service.py`: 通过。
  - `AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-o2-quota-upgrade.db uv run alembic upgrade head`: 通过，SQLite 测试库升级到 `260518_quota_unique`。
  - `git diff --check`: 通过。

- [x] **步骤 7: 更新计划状态**

  验证通过后更新:

  - `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
  - `docs/superpowers/plans/260518-post-mvp-system-optimization-plan.md`
  - `docs/superpowers/plans/260518-task-O2-额度扣减并发安全-implementation-plan.md`

  将 O2 标记为 `已完成`，并将 O3 标记为 `未开始（下一项）`。

  更新结果（2026-05-18）:

  - 主实施计划已记录 O2 完成状态和 O3 下一项状态。
  - 后 MVP 系统优化总计划已记录 O2 完成状态和验证结果。
  - 本任务级计划已记录所有步骤完成和验证结果。
