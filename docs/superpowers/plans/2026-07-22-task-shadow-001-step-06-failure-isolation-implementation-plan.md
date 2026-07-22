# SHADOW-001 步骤 6：故障注入与正式链隔离实施计划

- 日期：2026-07-22
- 任务编号：SHADOW-001-S06
- 任务名称：影子链故障恢复、关闭回滚与正式链零副作用
- 状态：已完成
- 所属任务：[SHADOW-001 新旧链双轨影子评测实施计划](2026-07-22-task-shadow-001-dual-pipeline-evaluation-implementation-plan.md)

## 目标与边界

对影子队列/worker/PBR/QUALITY/存储/数据库/旧 AI/开关关闭/背压执行故障注入，证明任何故障仅影响 `ShadowEvaluationCase` 或可重试 outbox，绝不改写正式 `RenderJob`、`RenderScene`、配额、selected 资产、AI attempt 或通知。为无 attempt 的 worker 崩溃增加可审计超时收敛，避免 case 无限停留在 `PBR_RUNNING`。

不进行真实 Blender 批次、生产进程枚举或人工盲评；这些属于步骤 7–8 的真实验收。

## 涉及文件或模块

- `apps/api/app/core/config.py`：影子 worker crash recovery 超时。
- `apps/api/app/domains/shadow/orchestrator.py`、`reconciliation.py`：outbox 原子失败与过期 worker 收敛。
- `apps/api/app/workers/tasks.py`：flag 关闭取消、周期补偿。
- `apps/api/tests/domains/shadow/`：故障注入和正式链快照对账。
- `apps/api/tests/domains/test_outbox_dispatcher.py`、`tests/workers/`：消息失败/重复及 worker 入口验证。

## 开发步骤

- [x] 1. 审核步骤 3–5 的事务边界、状态机、outbox 和 worker 失败路径，冻结故障口径。
- [x] 2. 修正 outbox 写入/提交失败的原子回滚；增加 worker 无权威 attempt 时的超时收敛。
- [x] 3. 实现 shadow flag 关闭时对尚未完成 case 的安全取消；不触碰已经运行的正式链。
- [x] 4. 补齐 PBR/QUALITY/存储/DB/旧 AI/重复/背压/worker crash 故障注入及正式链零副作用断言。
- [x] 5. 运行相关 pytest、ruff 与 `git diff --check`；通过后同步本计划和主计划状态。

## 验证方式

- outbox 或 DB 写入失败后 case 不得虚假进入 `PBR_QUEUED`，也不得留下第二次投递。
- flag 关闭后不创建/入队，已排队/未产生 PBR attempt 的 case 收敛为 `CANCELLED`；已完成 case 保持不可变。
- worker crash 超时只将没有 PBR 权威终态 attempt 的 case 记为 `FAILED_SHADOW(worker_lost)`。
- PBR/QUALITY/存储/旧 AI 失败均写入稳定 shadow reason/unknown 证据；正式链快照前后完全一致。

## 实现与验证记录

- outbox 的事件创建与 `PBR_QUEUED` 状态改为同一个 `try/commit/rollback` 边界。outbox 写入或 DB commit 失败均回滚为 `DISCOVERED`，不留下虚假队列状态或半条 shadow event。
- 新增 `shadow_pbr_worker_recovery_seconds=600`。周期补偿仅对超时且尚无 PBR 权威终态 attempt 的 `PBR_RUNNING` case 写入 `FAILED_SHADOW(worker_lost)`；SQLite naive datetime 已显式归一化 UTC，避免与 PostgreSQL 行为分叉。
- flag 关闭时，worker 对尚未开始执行的 `PBR_QUEUED` case 写入 `CANCELLED(cancelled_by_flag_off)`；对已 `PBR_RUNNING` 的 case 不强行改状态，避免与仍在独立 Blender worker 中运行的执行者形成孤儿。后续补偿/终态归集仍只操作 shadow 表。
- 故障注入覆盖：重复调用和背压、outbox/DB 失败、PBR renderer 与 QUALITY gate 失败、报告存储失败、旧 AI 失败、worker crash 超时、flag 关闭。每项均断言正式 scene 的 status/claim token/selected asset 未变；shadow 成功与失败不增加 AI 调用或配额写入。
- 2026-07-22：`pytest tests/domains/shadow tests/domains/test_outbox_dispatcher.py tests/workers/test_celery_registration.py tests/workers/test_render_pipeline.py tests/core/test_config.py -q`，`206 passed`；最终受影响回归 `134 passed`。PBR renderer/QUALITY audit trail 专项 `66 passed`（1 条 Pillow 弃用警告）。
- 2026-07-22：受影响文件 `uv run ruff check` 与 `git diff --check` 通过。

## 上下游影响

- 上游依赖步骤 3 的独立队列和步骤 4 的 reconciliation。
- 下游步骤 7 的真实 Blender 批次可复用 worker crash/flag rollback 机制；步骤 9 进行真实队列回滚演练。
