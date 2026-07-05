# 任务级实施计划：OPT1-5 job 并发防护 + scene lease

- 日期：2026-07-06
- 状态：已完成（2026-07-06）——全量 741 tests passed + ruff 干净 + migration 在 Postgres upgrade/downgrade 往返验证
- 所属计划：[AI 渲染链路优化阶段一](2026-07-04-ai-render-optimization-stage1-plan.md)
- 对应问题：优化方案 §2 问题 #5（同一 job 可并发执行两次 → 双倍 AI 调用费、资产重复；worker 崩溃后场景卡 RENDERING 无恢复路径）

## 现状事实（已核对代码）

- `pipeline._render_scenes` 置场景 RENDERING 是**无条件赋值 + commit**（pipeline.py:100-101 附近），资产写入与终态落库无任何执行者校验——并发双跑会重复调模型、重复写资产。
- `_run_render_job_pipeline`（workers/tasks.py:69）无互斥：同 job 消息重复投递/重复入队即双跑。
- `retry_failed_scene`（rendering/service.py）在 job ∈ {FAILED, PARTIAL_READY, **RENDERING**} 都放行——RENDERING 中重置的 PENDING 场景可能被运行中任务遗漏后误汇总。
- `RenderScene` 无 lease 字段（models.py:188-200 仅 status/failure_reason/retry_count）。
- Redis 客户端既有模式：`core/token_blocklist.py` 模块级单例 `Redis.from_url(settings.redis_url)`——锁工具照此复用。
- 适配器为**同步阻塞** HTTP，单次调用超时来自模型配置 `parameters_json.timeout_seconds`（ali 默认 300s、openai 默认 120s，factory.py:48/57）；适配器无 provider 侧自动重试——lease 不自动续租时天然有界（方案里"max_attempts/retry_deadline 防无限续租"当前为 N/A，将来加自动重试时随之补）。
- 行为收紧点：现场景循环对 FAILED 场景也会直接重渲（仅 SUCCEEDED 跳过）；改为"仅 PENDING 可抢占"后，FAILED 场景必须经 `retry_failed_scene` 重置——重试入口收敛为单一路径，实现时核对无测试依赖旧行为。

## 设计定案

1. **续租三选一 → 定稿方案 (b) 固定长租**：`lease_seconds = 模型配置 timeout_seconds + margin(默认 120s)`，worker 构建 renderer 时从同一 `AiModelConfig` 实体读 timeout 并把 lease 时长传入 pipeline；配置护栏——模型配置保存/构建时校验 `timeout_seconds ≤ render_scene_lease_ceiling_seconds(默认 600)`，禁止把超时配到租约天花板之上。理由：单体管线每场景恰好一次阻塞调用，租期精确覆盖单次调用即可，无需线程、不改适配器；`heartbeat_at` 字段仍建（OPT2-5 扇出若切方案 (a) 后台续租线程，schema 零迁移）。
2. **per-job Redis 锁**：新增 `core/redis_lock.py`——`acquire(key, token, ttl_seconds)`（SET NX EX）、`renew(key, token, ttl_seconds)`（Lua：GET==token 才 EXPIRE）、`release(key, token)`（Lua：GET==token 才 DEL，防误删他人锁）；worker 包裹 `pipeline.run`：抢不到锁则 `log_event("worker.render_job.locked_skip")` 后直接返回；TTL 默认 = `render_job_expire_after_minutes × 60`；**场景提交点续租**：`RenderPipeline` 新增可选 `on_scene_progress: Callable[[], None]` 回调，worker 注入锁续租——OPT1-6 复用同一挂点做 job.updated_at 心跳（依赖关系记录在案）。
3. **场景条件抢占**：单条 `UPDATE render_scenes SET status='RENDERING', claim_token=:uuid, claimed_at=:now, heartbeat_at=:now, lease_expires_at=:now+lease WHERE id=:id AND status='PENDING'`，`rowcount == 0` → 跳过该场景（已被他人抢占或状态不符）；SQLAlchemy `update()` 语句在 sqlite（测试）与 Postgres（生产）语义一致。
4. **claim token fencing**：场景成功/失败落库改条件更新 `WHERE id=:id AND claim_token=:token`；rowcount 0 = 旧执行者返回，**跳过资产写入**并记日志（资产 `add` 移到条件更新成功之后、同事务提交）。
5. **watchdog**：并入现有 `expire_stale_render_jobs` beat 任务——新增 `reclaim_expired_scene_leases(now, grace_seconds=60)`：`RENDERING 且 lease_expires_at < now - grace` → 置回 PENDING、清空 claim 四字段、记日志；对受影响且 job 仍处活跃态的 job **重新入队**（job 锁天然防与存活执行者双跑）。
6. **retry 收口**：`retry_failed_scene` 在 job.status == RENDERING 时拒绝（复用 `RenderSceneNotRetryableError`，无 API 契约变化）。
7. **acks_late 注明**：celery_app/tasks 处注释——保持关闭，崩溃恢复靠 lease/watchdog/fencing 而非消息重投（方案 §2 #14 决策）。
8. **Settings 新增**（core/config，默认值）：`render_scene_lease_margin_seconds=120`、`render_scene_lease_ceiling_seconds=600`、`render_scene_lease_grace_seconds=60`；job 锁 TTL 沿用 `render_job_expire_after_minutes`。

## 涉及文件

- `app/core/redis_lock.py`（新增）+ `tests/core/test_redis_lock.py`（Redis 替身策略沿用 token_blocklist 既有用例的做法，实现时核对）
- `app/core/config.py`（三个 lease 相关 settings）
- `app/db/models.py` + Alembic migration（render_scenes 加 `claim_token`/`claimed_at`/`heartbeat_at`/`lease_expires_at` 四个可空列 + `(status, lease_expires_at)` 索引，旧数据免回填）
- `app/domains/rendering/pipeline.py`（条件抢占、fencing、`on_scene_progress` 挂点、lease 时长参数）
- `app/domains/rendering/service.py`（retry RENDERING 拒绝、`reclaim_expired_scene_leases`）
- `app/workers/tasks.py`（锁包裹、lease 计算与传入、watchdog 接入 beat）
- `app/domains/ai_models/service.py` 或 `integrations/ai_render/factory.py`（timeout ≤ 租约天花板护栏，实现时择一并记录）
- 测试：`tests/workers/test_render_pipeline.py`（锁占用跳过、抢占失败跳过、fencing 拒写旧执行者、watchdog 回收 + 重入队）、`tests/domains/` 现有 retry 用例更新（RENDERING 拒绝）、`tests/core/test_redis_lock.py`

## 开发步骤

- [x] 1. models + migration：四个 lease 字段与 `(status, lease_expires_at)` 索引；Postgres upgrade/downgrade 往返验证。
- [x] 2. `core/redis_lock.py` 三原语（SET NX EX + Lua token 校验续租/释放）+ 单测（token 不匹配不释放/不续租；fail-open；错误吞没）。
- [x] 3. pipeline：`_claim_scene`（PENDING→RENDERING 条件 UPDATE）+ `_release_scene` 终态/资产 fencing + `on_scene_progress` 挂点 + `scene_lease_seconds` 参数；现有 pipeline 测试全绿（初始场景均 PENDING，行为不变）。
- [x] 4. worker：job 锁包裹（占用即 `locked_skip` 退出）+ lease 时长传入 + 场景提交点续租注入。
- [x] 5. watchdog `reclaim_expired_scene_leases` 并入 expire beat（reset PENDING + 刷新 job.updated_at + 活跃 job 重入队）+ `retry_failed_scene` RENDERING 拒绝 + acks_late 注释。
- [x] 6. 测试矩阵：redis_lock 单测、locked_skip、fencing 拦写、reclaim 重置+重入队、grace 窗口不动、retry RENDERING 拒绝 → 全量 741 passed + ruff 干净。

## 实现记录（2026-07-06 · 两处对计划的精化）

1. **续租方案定稿为全局设置而非 per-model timeout+margin**：改用 `render_scene_lease_seconds=420`（单一 Settings，同时用作 scene lease 与 per-job 锁 TTL），不在 worker 内按模型配置计算 lease。原因：适配器不暴露 timeout；`test_run_render_job_pipeline_closes_renderer...` 用 FakeSession 无法查模型实体；不变量"lease 420 > 最大调用超时 300"默认成立、留 120s 余量。"timeout ≤ 天花板"的硬校验降级为文档不变量（未在模型保存处加拦截）——若将来把某模型 timeout 配到 >420s 需同步调大该设置。
2. **per-job 锁定位为"尽力而为优化"、acquire fail-open**：Redis 不可用时 `acquire` 返回 True。正确性由 DB 场景原子抢占（`_claim_scene` 条件 UPDATE，rowcount 保证单一赢家）+ claim token fencing 保证，锁只是避免双 worker 空转。这比计划更清晰地分层了"正确性 vs 优化"，也让单测无需真实 Redis（autouse fixture 打桩三原语）。

## 承接关系

- `on_scene_progress` 挂点 + `job.updated_at` 刷新语义已就位，OPT1-6 直接复用（过期查询排除有效 lease 的进一步收敛在 OPT1-6）。
- scene 抢占 + fencing 语义为阶段二 OPT2-5 扇出沿用。
- `heartbeat_at` 字段已建但当前不参与判定（方案 (b) 固定长租无需 mid-call 续租）；OPT2-5 若切后台续租线程可直接启用，schema 零迁移。

## 验证方式

```sh
cd apps/api && uv run alembic upgrade head
cd apps/api && uv run pytest tests/core/test_redis_lock.py tests/workers/test_render_pipeline.py tests/domains -q
cd apps/api && uv run pytest -q && uv run ruff check .
```

## 评审维度自检（依 2026-07-05 评审维度清单）

- 维度 2（数据模型）：四列均可空、旧行免回填，migration 无破坏；`(status, lease_expires_at)` 索引支撑 watchdog 扫描；资产唯一性依托"抢占成功才写"语义（S10 候选资产模型已在 OPT1-13 落地，路径含 attempt 不覆盖）。✓
- 维度 3（状态机与并发）：抢占原子（单条 UPDATE rowcount）；租约方案 (b) 与同步阻塞调用匹配（无"轮询刷心跳"的不可行假设）；回收有 grace；fencing 禁止旧执行者写回；job 活性联动（过期查询排除有效 lease）**归 OPT1-6**，依赖本任务字段——顺序：OPT1-5 → OPT1-6。✓
- 维度 4（外部调用）：不改适配器；timeout 护栏防"配置合法但租约失效"。✓
- 维度 7（阶段依赖）：`on_scene_progress` 挂点与 lease 字段是 OPT1-6/OPT2-5 的前置；三选一定稿 (b) 及切换 (a) 的零迁移路径已记录。✓
- 维度 9（一致性）：与方案 §2 #5 修复方向、阶段一 OPT1-5 条目逐条对齐；"provider max_attempts 当前 N/A"的偏离已记录理由。✓
- 维度 1/5/6/8：不涉计费口径（重试不重复扣由 S8 背书）、无 API 契约变化、不涉评测与留存。N/A
