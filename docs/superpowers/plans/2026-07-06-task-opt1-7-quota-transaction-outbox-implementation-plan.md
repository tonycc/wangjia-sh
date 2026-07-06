# 任务级实施计划：OPT1-7 配额同事务 + outbox 可靠投递 + 台账冲正 schema

- 日期：2026-07-06
- 状态：已完成（2026-07-06）——全量 762 tests passed + ruff 干净
- 所属计划：[AI 渲染链路优化阶段一](2026-07-04-ai-render-optimization-stage1-plan.md)
- 对应问题：优化方案 §2 问题 #7（配额扣减在 job commit 之后 + enqueue 失败留已扣额度僵尸）、方案 S8（整户计费与补偿政策）

## 现状事实（已核对代码）

- `create_render_job` 顺序是 **job commit → 扣配额（自带 commit）→ 入队**（rendering/service.py:166-176）：扣额竞态失败留下已落库未入队的 QUEUED 僵尸；入队失败留下已扣额度的僵尸，且配额无退款路径。
- `deduct_for_render_job` 自己 commit 并处理 IntegrityError 重试（quotas/service.py:32-71）；`_build_summary`/`_find_deduction_entry` 都只统计 `delta < 0`——正数冲正行会被无视。
- `DailyQuotaLedger` 唯一约束 `(user_id, quota_date, render_job_id)`（models.py:54-60）——同 job 同日插不进第二行，冲正行被挡。
- `platform_outbox` 已存在且字段齐备（status/attempt_count/next_attempt_at/locked_at/last_error/failed_at/published_at + `ix_outbox_status_next` 索引）；`OutboxService.write_event` 只 add+flush 不 commit——天然适配同事务写入。**全仓只写不发**：quantity/material 域写审计类事件（event_type=操作动作名），无任何 dispatcher。
- **PlatformBase 继承的就是 `app.db.base.Base`**（identity/base.py），同一 metadata——测试 `Base.metadata.create_all` 已建 platform_outbox，且 db/models.py:379 有 re-export，**无夹具障碍**。
- 使用惯例：quantity/material 直接 `from app.domains.outbox.service import OutboxService` 构造（无 public 间接层），rendering 照搬。
- 配额测试在 `tests/domains/test_quota_service.py`；其 race 用例直造 ledger 行依赖复合唯一约束——entry_type 加入约束且模型默认 "debit" 后该用例语义不变。
- beat 现有一个条目（expire-stale-render-jobs）；`CeleryRenderJobQueue.enqueue_render_job → process_render_job.delay`。

## 设计定案

### A. 台账 schema（migration，方案 S8 四轮口径）

- `daily_quota_ledger` 增列：`entry_type: String(16) NOT NULL server_default 'debit'`（取值 debit | reversal）、`idempotency_key: String(128) NULL` + 唯一约束、`reverses_entry_id: String(36) NULL` + 唯一约束（**一条原始扣费至多一条冲正**——防重复/超额冲正的硬约束；NULL 不参与唯一冲突，PG/sqlite 语义一致）。
- 复合唯一约束替换：`(user_id, quota_date, render_job_id)` → `(user_id, quota_date, render_job_id, entry_type)`（同日冲正不再被挡；debit 幂等语义不变）。
- 老行回填：`UPDATE ... SET idempotency_key = 'debit:' || render_job_id WHERE render_job_id IS NOT NULL`（Postgres，migration 内）。
- 汇总口径改**全量 delta**：`used = max(-sum(delta), 0)`，remaining 不变；`_find_deduction_entry` 改按 `entry_type='debit'` 过滤。冲正发生日入账（quota_date=冲正当日，delta=+1）——补的是"再来一次"的额度，不回改历史日。

### B. 同事务扣费（消僵尸窗口 1）

- `deduct_for_render_job(..., commit: bool = True)`（与 `retry_failed_scene` 的 commit 参数风格一致）：commit=False 时只 add+flush，IntegrityError 交调用方事务统一处理；debit 行写 `entry_type='debit'`、`idempotency_key=f"debit:{render_job_id}"`。
- `create_render_job` 重排为**单事务**：job add+flush → scenes add → `deduct(commit=False)`（内部 FOR UPDATE 用户行，天然串行并发创建）→ outbox 事件 write_event（flush）→ 一次 commit。竞态耗尽在 commit 前抛 `QuotaExceededError` → 全量回滚，**无 job 无扣费**。IntegrityError 统一 rollback 后走幂等返回路径（保留现有 job idempotency_key 分支）。

### C. outbox 事件 + 即时投递（消僵尸窗口 2）

- 事件：`event_type="render.job.enqueue"`、`aggregate_id=job.id`、`payload={"job_id": job.id}`、tenant_id 透传。
- commit 成功后立即尝试 `queue.enqueue_render_job(job.id)`：成功 → 事件置 `published` + `published_at` 再 commit；失败 → **log 不抛**，事件留 pending 由 dispatcher 补投。**行为变化记录**：创建接口不再因 broker 故障 500（job 已创建、额度已扣、投递由 outbox 兜底延迟送达），前端轮询语义不变。
- 范围定级：仅 `create_render_job` 走 outbox。`retry_failed_scene`/`reclaim_expired_scene_leases` 维持直接入队——无扣费风险、失败可由用户重试或下一轮 beat 触发；reclaim 入队失败的收敛留给阶段二 OPT2-5 对账任务（缺口记录在案，不在本任务扩散）。

### D. dispatcher（全仓第一个 outbox 消费者）

- `app/domains/outbox/dispatcher.py`：模块级注册表 `HANDLERS: dict[str, Callable[[dict], None]]` + `register(event_type, handler)` + `dispatch_pending(db_session, now, batch_size=50)`。
- 选取：`status='pending' AND event_type IN 注册表 AND (next_attempt_at IS NULL OR next_attempt_at <= now)`——**只消费显式注册的类型**，quantity/material 的审计事件不锁、不动、不归档（四轮白名单决策）。
- 抢占：逐条条件 UPDATE `SET locked_at=now WHERE id=:id AND (locked_at IS NULL OR locked_at < now - 300s)`，rowcount=0 跳过（beat 重叠/多 worker 安全）。
- 结果：成功 → `published` + published_at + 清 locked_at；失败 → attempt_count+1、last_error、`next_attempt_at = now + min(60 × 2^attempt, 3600)` 指数退避、清 locked_at；attempt_count ≥ 上限（settings，默认 10）→ `failed` + failed_at + log_event 告警。
- 接线（依赖方向 workers → outbox + rendering，outbox 域不 import rendering）：`workers/tasks.py` 定义薄 celery task `dispatch_outbox_events` 并在模块导入时 `register("render.job.enqueue", lambda payload: process_render_job.delay(payload["job_id"]))`；`celery_app.py` beat 增条目（间隔 settings `outbox_dispatch_interval_seconds=60`）。
- Settings 新增：`outbox_dispatch_interval_seconds=60`、`outbox_max_attempts=10`（退避基数/上限、锁超时 300s 为 dispatcher 模块常量）。
- 重复投递语义：outbox 是 at-least-once（标 published 前崩溃会重发）——重复 `process_render_job` 由 OPT1-5 的 job 锁 + 场景原子抢占吸收，**不需要 exactly-once**（注释说明）。

### E. 冲正路径（方案 S8，人工触发）

- `QuotaService.reverse_for_render_job(user_id, render_job_id) -> QuotaSummary`：
  - 守卫（S8 整户口径 + 防套利）：job 存在且属于该用户；status ∈ {FAILED, EXPIRED}（终局）；**无任何 SUCCEEDED 场景**（整户零交付）；原始 debit 行存在（跨日期按 entry_type='debit' + render_job_id 查）。
  - 写 reversal 行：`delta=+1, entry_type='reversal', quota_date=今天, reverses_entry_id=debit.id, idempotency_key=f"reversal:{job_id}", reason="render_job_reversal"`；IntegrityError（重复冲正）→ rollback 后幂等返回当前 summary。
  - **冲正与重试互斥（防套利闭环）**：`retry_failed_scene` 增加守卫——该 job 存在 reversal 行则 `RenderSceneNotRetryableError`。冲正在语义上就是"任务明确放弃"，先退款再免费重试成功的套利路径被此不变量封死；反向（先重试成功）由"无 SUCCEEDED 场景"守卫封死。
  - 触发入口定级：本任务只落 service 方法 + 单测（人工经 shell/运维操作触发，S8 已注明"归因自动化随 OPT3-2 接入，此前人工审核"）；管理端界面/API 不在本任务（无契约变化）。

## 涉及文件

- `app/db/models.py` + Alembic migration（台账三列 + 约束替换 + 回填；platform_outbox 不动）
- `app/domains/quotas/service.py`（commit 参数、全量 delta 汇总、entry_type/idempotency_key、`reverse_for_render_job`、reversal 常量）
- `app/domains/rendering/service.py`（create_render_job 单事务重排 + outbox 写入 + commit 后投递标记；retry_failed_scene 冲正互斥守卫）
- `app/domains/outbox/dispatcher.py`（新增：注册表 + dispatch_pending）
- `app/workers/tasks.py`（dispatch task + handler 注册）、`app/workers/celery_app.py`（beat 条目）、`app/core/config.py`（两个 settings）
- 测试：`tests/domains/test_quota_service.py`（汇总/flush-only/冲正矩阵）、`tests/domains/test_render_job_creation.py`（单事务原子性/outbox 行）、`tests/domains/test_scene_retry.py`（冲正后拒绝重试）、新增 `tests/domains/test_outbox_dispatcher.py`、`tests/workers/test_render_pipeline.py`（beat 声明 + 入队失败留 pending）

## 开发步骤

- [x] 1. migration + 模型：三列、约束替换、回填；race 用例确认不受影响。
- [x] 2. quotas：commit 参数、全量 delta 汇总（现有用例期望值不变——无 reversal 时口径等价）、debit 行带 entry_type/idempotency_key；新用例：含 reversal 的 summary、flush-only 不提交。
- [x] 3. create_render_job 单事务重排 + outbox 事件 + commit 后投递/标记 published；用例：配额竞态 → 无 job 行无 ledger 行；成功路径 → job+ledger+outbox 原子存在、事件 published；入队抛异常 → 不向调用方抛、事件留 pending。
- [x] 4. dispatcher + 注册 + beat：用例——未注册类型不动；pending 成功置 published；失败退避（attempt_count/next_attempt_at）；超限置 failed；locked 未超时跳过；stale 锁回收；beat schedule 声明断言。
- [x] 5. 冲正：`reverse_for_render_job` 守卫矩阵（FAILED 无成功场景 ✓；EXPIRED ✓；RENDERING/有成功场景 ✗；重复冲正幂等）；`retry_failed_scene` 冲正互斥用例。
- [x] 6. 全量 762 passed + ruff 干净。

## 验证方式

```sh
cd apps/api && uv run alembic upgrade head && uv run alembic downgrade -1 && uv run alembic upgrade head
cd apps/api && uv run pytest tests/domains/test_quota_service.py tests/domains/test_render_job_creation.py tests/domains/test_scene_retry.py tests/domains/test_outbox_dispatcher.py tests/workers/test_render_pipeline.py -q
cd apps/api && uv run pytest -q && uv run ruff check .
```

## 评审维度自检（依 2026-07-05 评审维度清单）

- 维度 1（产品与计费）：整户扣 1 维持（需求 §5.3 + 现实现语义）；冲正仅整户零交付 + 终局 + 人工触发；防套利以"冲正⇔放弃、与重试互斥"的双向不变量落地（比"等重试窗口关闭"更强且可执行）。✓
- 维度 2（数据模型）：复合约束加 entry_type 放行冲正行；`reverses_entry_id` 唯一 = 防重复冲正硬约束；老行回填 idempotency_key；汇总改全量 delta 后正数行生效。✓
- 维度 3（状态机与并发）：扣费与 job 同事务 + FOR UPDATE 串行并发创建；outbox at-least-once 的重复投递由 OPT1-5 场景抢占吸收；dispatcher locked_at 条件抢占防 beat 重叠。✓
- 维度 5（API 与前端）：无契约变化；创建接口对 broker 故障的行为变化（500 → 延迟投递）已记录。✓
- 维度 7（阶段依赖）：归因自动化留 OPT3-2（`failure_code/failure_origin` 落库后接入）；reclaim 入队失败收敛留 OPT2-5 对账；冲正互斥守卫需 OPT3-2 重试上限任务知晓（依赖已记录）。✓
- 维度 9（一致性）：与方案 S8 逐条对齐（含四轮"撤回按场景扣"修正）；dispatcher 白名单与 §2 #7 修复方向一致；idempotency_key 语义（debit:/reversal: 前缀）为本计划定稿并记录。✓
- 维度 4/6/8：不改外部调用、不涉评测；台账无敏感信息、outbox payload 仅 job_id。N/A
