# SHADOW-001 步骤 3：影子开关与独立编排实施计划

- 日期：2026-07-22
- 任务编号：SHADOW-001-S03
- 任务名称：默认关闭的 tenant shadow flag、独立队列/并发/背压与幂等 orchestrator
- 状态：已完成
- 所属任务：[SHADOW-001 新旧链双轨影子评测实施计划](2026-07-22-task-shadow-001-dual-pipeline-evaluation-implementation-plan.md)

## 目标与边界

仅在 tenant shadow flag 与既有 PBR 能力同时开启时，为已冻结的影子 run 创建 case 并投递**独立** PBR 影子任务。复用正式 AI attempt/asset 作为旧臂证据；不得调用旧 AI、变更正式 render job/scene、配额、selected 资产或通知。

本步骤不实现乱序终态归集、报告封存、管理端/OpenAPI 契约、故障注入、真实 Blender 批次或盲评（分别属于步骤 4–10）。

## 涉及文件或模块

- `apps/api/app/core/config.py`、`apps/api/app/core/runtime_config.py`：默认关闭的 shadow flag 和独立并发/背压配置。
- `apps/api/app/domains/shadow/`：编排服务、稳定调度结果与幂等/背压校验。
- `apps/api/app/domains/rendering/pbr_pipeline.py`、`apps/api/app/workers/celery_app.py`、`apps/api/app/workers/tasks.py`：独立 `shadow-pbr` 队列、无正式 scene lease 的 PBR 影子执行入口。
- `apps/api/tests/domains/shadow/`、`apps/api/tests/workers/`：flag、PBR 能力、幂等、队列隔离、并发/背压及正式链零写入验证。

## 开发步骤

- [x] 1. 审核现有 runtime config、PBR worker 与 Celery 队列边界，冻结本步骤接口与失败口径。
- [x] 2. 增加默认关闭的 `shadow_dual_pipeline_enabled` 与 tenant 有效配置；增加独立队列名、并发和背压上限。
- [x] 3. 实现只创建/冻结 shadow case 并投递独立 PBR 影子任务的幂等 orchestrator；flag/PBR 能力关闭或背压时不得投递。
- [x] 4. 注册独立 worker 任务和队列路由；任务入口以 shadow case 为所有权边界运行 PBR，不读取、写入或续约正式 scene lease。
- [x] 5. 补齐领域与 worker 测试，验证关闭、重复消息、队列隔离、背压和正式链零副作用。
- [x] 6. 运行受影响 pytest、ruff 与 `git diff --check`；通过后同步本计划和主计划步骤状态。

## 部署约束

- `shadow-pbr` 必须由独立 worker 消费，例如：`celery -A app.workers.celery_app worker -Q shadow-pbr --concurrency="$AI_INTERIOR_SHADOW_PBR_WORKER_CONCURRENCY"`；不得与 `render`、`pbr-render` 或 `ai` 队列混跑。
- `AI_INTERIOR_SHADOW_PBR_WORKER_CONCURRENCY` 默认 `1`，只控制该独立 worker；`AI_INTERIOR_SHADOW_PBR_MAX_ACTIVE_CASES` 默认 `8`，是单个 shadow run 的数据库背压上限。达到上限时 case 留在 `READY`，后续调度可安全重试。
- `shadow.pbr.enqueue` 使用 transactional outbox 进入 `shadow-pbr`；outbox dispatcher 在默认队列运行，但它只负责投递，实际影子执行始终位于独立队列。

## 验证方式

- flag 默认关闭，或 PBR 能力关闭时：不创建 case、不入队。
- 同一 run/scene/snapshot 的重复调度：仅一条 case、一次独立任务投递。
- 超过并发/背压上限：不调用正式链，case 留下稳定的 shadow 终态/原因。
- 独立任务只更新 shadow case，并可写入 PBR candidate/attempt 作为影子证据；正式 `RenderJob`/`RenderScene`、配额、selected 资产、AI attempt 和通知均不变。
- 执行 Shadow 域与 worker 专项 pytest、ruff、`git diff --check`。

## 验证记录

- 2026-07-22：`cd apps/api && uv run pytest tests/domains/shadow/test_shadow_orchestrator.py tests/domains/rendering/test_pbr_pipeline.py::test_pbr_pipeline_shadow_execution_does_not_require_or_write_scene_lease tests/core/test_config.py tests/workers/test_celery_registration.py tests/workers/test_render_pipeline.py -q`，`67 passed`（1 条既有 Pillow `getdata` 弃用警告）。
- 2026-07-22：受影响文件 `uv run ruff check` 通过；`git diff --check` 通过。

## 上下游影响

- 上游依赖步骤 1–2 的冻结 config、run/case 状态机和 PBR 生产 pipeline。
- 下游步骤 4 将消费本步骤的调度状态和 PBR attempt/asset/quality evidence；步骤 5 才暴露管理端/OpenAPI 开关。
