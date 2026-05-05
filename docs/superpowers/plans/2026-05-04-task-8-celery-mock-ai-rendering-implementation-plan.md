# 任务 8：Celery Worker 与模拟 AI 渲染实施计划

> **给执行 agent 的要求：** 按本计划逐步执行，使用复选框记录进度。每个开发步骤必须先写失败测试并确认失败，再实现代码并确认通过。

**目标：** 实现 Celery worker 骨架、模拟 AI 渲染适配器和渲染流水线，让已创建的渲染任务可以被 worker 推进到 `SUCCEEDED` 或 `PARTIAL_READY`。

**架构：** `ai_render/base.py` 定义 AI 渲染适配器协议和请求/响应模型，`ai_render/mock.py` 提供确定性模拟实现。`rendering/pipeline.py` 负责读取 `RenderJob` 和 `RenderScene`、推进状态机、调用渲染适配器、写入 `RenderAsset` 并汇总任务状态。`workers/celery_app.py` 配置 Celery 与队列，`workers/tasks.py` 负责打开数据库会话并调用流水线。

**技术栈：** Celery、Redis broker、SQLAlchemy ORM、Pytest、Ruff。

---

## 范围与边界

本任务只实现主计划中的任务 8，不实现真实 AI 供应商、对象存储上传、质量检测、场景重试、线索提交、前端页面或管理端恢复能力。

任务 7 已经在创建渲染任务时同步完成户型快照和结构快照，因此正常业务任务进入 worker 前已处于 `STRUCTURE_READY`。本任务的流水线从 `STRUCTURE_READY` 流转到 `RENDERING`，然后根据场景结果进入 `SUCCEEDED`、`PARTIAL_READY` 或 `FAILED`。为了兼容未来异步快照拆分，流水线也支持从 `CREATED` 任务补齐 `PLAN_RESOLVED -> STRUCTURE_READY -> RENDERING` 的状态推进，但本任务不重新拉取户型快照。

本任务新增 Celery worker 任务和队列配置，但不改变现有 API 创建接口的同步响应字段，也不新增 OpenAPI 路径或 schema。

## 文件职责

- 新增 `apps/api/app/integrations/ai_render/base.py`：定义 `AiRenderAdapter`、`AiRenderRequest`、`AiRenderResult` 和 `AiRenderError`。
- 新增 `apps/api/app/integrations/ai_render/mock.py`：提供确定性模拟 AI 渲染适配器，可按 room type 配置失败场景。
- 新增 `apps/api/app/domains/rendering/pipeline.py`：实现渲染流水线、任务状态推进、场景状态推进和资产写入。
- 新增 `apps/api/app/workers/celery_app.py`：配置 Celery app、Redis broker 和 `default`、`kujiale`、`render`、`ai`、`quality` 队列。
- 新增 `apps/api/app/workers/tasks.py`：定义 `process_render_job` 任务和 `CeleryRenderJobQueue`。
- 新增 `apps/api/tests/workers/test_mock_render_pipeline.py`：覆盖 Celery 配置、模拟适配器、成功流水线和部分成功流水线。
- 更新本任务计划、主实施计划和 `docs/project-progress.md`。

## 行为约定

- `MockAiRenderAdapter` 对同一 `job_id`、`scene_id` 和 `room_type` 返回稳定的 `image_url`、`width`、`height` 和 `provider_request_id`。
- 成功场景写入一条 `RenderAsset`，场景状态更新为 `SUCCEEDED`。
- 失败场景不写入资产，场景状态更新为 `FAILED`，`failure_reason` 使用模拟适配器返回的错误消息。
- 全部场景成功时，任务状态更新为 `SUCCEEDED`，`failure_summary=None`。
- 至少一个成功且至少一个失败时，任务状态更新为 `PARTIAL_READY`，`failure_summary` 汇总失败场景数量。
- 全部场景失败时，任务状态更新为 `FAILED`，`failure_summary` 汇总失败场景数量。
- 当前任务状态必须通过 `ensure_render_job_transition_allowed` 推进，不直接绕过状态机。

---

## 任务 8.1：编写模拟 AI 适配器失败测试

状态：已完成

**文件：**

- 新增：`apps/api/tests/workers/test_mock_render_pipeline.py`

- [x] **步骤 1：新增模拟 AI 渲染成功测试**

测试应覆盖：

- `MockAiRenderAdapter.render_scene` 返回确定性的 `image_url`。
- 响应包含 `width=1024`、`height=768` 和 `provider_request_id`。

- [x] **步骤 2：新增模拟 AI 渲染失败测试**

测试应覆盖：

- 配置 `failing_room_types={"master_bedroom"}` 后，渲染 `master_bedroom` 抛出 `AiRenderError`。
- 错误消息包含失败 room type。

- [x] **步骤 3：运行测试并确认失败**

运行：

```sh
cd apps/api
uv run pytest tests/workers/test_mock_render_pipeline.py -v
```

预期：测试失败，原因是 `apps/api/app/integrations/ai_render/base.py` 和 `mock.py` 尚未实现。

---

## 任务 8.2：实现模拟 AI 适配器

状态：已完成

**文件：**

- 新增：`apps/api/app/integrations/ai_render/__init__.py`
- 新增：`apps/api/app/integrations/ai_render/base.py`
- 新增：`apps/api/app/integrations/ai_render/mock.py`

- [x] **步骤 1：实现 `base.py`**

实现要求：

- `AiRenderRequest` 包含 `job_id`、`scene_id`、`room_type`、`style_code`。
- `AiRenderResult` 包含 `image_url`、`width`、`height`、`provider_request_id`。
- `AiRenderAdapter` 使用 `Protocol` 定义 `render_scene(request) -> AiRenderResult`。
- `AiRenderError` 继承 `Exception`。

- [x] **步骤 2：实现 `mock.py`**

实现要求：

- `MockAiRenderAdapter` 支持 `failing_room_types: set[str] | None`。
- 成功时返回确定性 URL：`mock://render-jobs/{job_id}/scenes/{scene_id}.jpg`。
- 失败时抛出 `AiRenderError(f"mock render failed for {room_type}")`。

- [x] **步骤 3：运行模拟适配器测试并确认通过**

运行：

```sh
cd apps/api
uv run pytest tests/workers/test_mock_render_pipeline.py -v
```

预期：适配器相关测试通过，流水线相关测试仍未编写。

---

## 任务 8.3：编写渲染流水线失败测试

状态：已完成

**文件：**

- 修改：`apps/api/tests/workers/test_mock_render_pipeline.py`

- [x] **步骤 1：新增全成功流水线测试**

测试应覆盖：

- 使用任务 7 的 `RenderJobService` 创建一个 `STRUCTURE_READY` 任务。
- `RenderPipeline.run(job_id)` 后任务状态为 `SUCCEEDED`。
- 两个场景均为 `SUCCEEDED`。
- 写入两条 `RenderAsset`。

- [x] **步骤 2：新增部分成功流水线测试**

测试应覆盖：

- `MockAiRenderAdapter(failing_room_types={"master_bedroom"})` 让一个场景失败。
- `RenderPipeline.run(job_id)` 后任务状态为 `PARTIAL_READY`。
- 成功场景存在资产。
- 失败场景有 `failure_reason`。

- [x] **步骤 3：新增全部失败流水线测试**

测试应覆盖：

- 两个初始场景都失败时任务状态为 `FAILED`。
- 不写入 `RenderAsset`。
- `failure_summary` 记录失败场景数量。

- [x] **步骤 4：运行流水线测试并确认失败**

运行：

```sh
cd apps/api
uv run pytest tests/workers/test_mock_render_pipeline.py -v
```

预期：新增流水线测试失败，原因是 `apps/api/app/domains/rendering/pipeline.py` 尚未实现。

---

## 任务 8.4：实现渲染流水线

状态：已完成

**文件：**

- 新增：`apps/api/app/domains/rendering/pipeline.py`

- [x] **步骤 1：实现 `RenderPipeline` 初始化和任务读取**

实现要求：

- 构造参数为 `db_session: Session` 和 `renderer: AiRenderAdapter`。
- `run(job_id: str) -> None` 读取 `RenderJob`、`style_template`、`scenes` 和 `assets`。
- 未找到任务时抛出 `RenderJobNotFoundError`。

- [x] **步骤 2：实现状态推进**

实现要求：

- `CREATED` 任务依次推进到 `PLAN_RESOLVED`、`STRUCTURE_READY`、`RENDERING`。
- `PLAN_RESOLVED` 任务推进到 `STRUCTURE_READY`、`RENDERING`。
- `STRUCTURE_READY` 任务推进到 `RENDERING`。
- 已为 `RENDERING` 或 `PARTIAL_READY` 的任务可继续处理未成功场景。
- `SUCCEEDED`、`FAILED` 和 `EXPIRED` 终态任务不再处理。

- [x] **步骤 3：实现场景渲染和资产写入**

实现要求：

- 对 `PENDING`、`RENDERING` 和 `FAILED` 场景进行渲染。
- 调用适配器前将场景状态置为 `RENDERING`。
- 成功后写入 `RenderAsset`，资产 ID 使用 `asset-{scene.id}`，并将场景状态置为 `SUCCEEDED`。
- 失败后将场景状态置为 `FAILED` 并记录 `failure_reason`。

- [x] **步骤 4：实现任务最终状态汇总**

实现要求：

- 全部成功：`SUCCEEDED`。
- 部分成功：`PARTIAL_READY`。
- 全部失败：`FAILED`。
- `failure_summary` 使用中文，例如 `1 个场景渲染失败`。

- [x] **步骤 5：运行流水线测试并确认通过**

运行：

```sh
cd apps/api
uv run pytest tests/workers/test_mock_render_pipeline.py -v
```

预期：流水线测试全部通过。

---

## 任务 8.5：编写 Celery 配置和任务失败测试

状态：已完成

**文件：**

- 修改：`apps/api/tests/workers/test_mock_render_pipeline.py`

- [x] **步骤 1：新增 Celery app 配置测试**

测试应覆盖：

- `celery_app.conf.broker_url` 来自 `Settings.redis_url`。
- 队列包含 `default`、`kujiale`、`render`、`ai` 和 `quality`。

- [x] **步骤 2：新增 Celery task eager 测试**

测试应覆盖：

- 将 `process_render_job.app.conf.task_always_eager` 临时设为 `True`。
- 创建任务后调用 `process_render_job.delay(job_id)`。
- 任务执行后数据库中的 `RenderJob.status` 为 `SUCCEEDED`。

- [x] **步骤 3：运行 Celery 测试并确认失败**

运行：

```sh
cd apps/api
uv run pytest tests/workers/test_mock_render_pipeline.py -v
```

预期：Celery 相关测试失败，原因是 `workers/celery_app.py` 和 `workers/tasks.py` 尚未实现。

---

## 任务 8.6：实现 Celery app 和 worker task

状态：已完成

**文件：**

- 新增：`apps/api/app/workers/__init__.py`
- 新增：`apps/api/app/workers/celery_app.py`
- 新增：`apps/api/app/workers/tasks.py`

- [x] **步骤 1：实现 `celery_app.py`**

实现要求：

- 创建 `Celery("ai_interior_worker")`。
- broker 使用 `get_settings().redis_url`。
- 配置 `task_default_queue="default"`。
- 配置队列：`default`、`kujiale`、`render`、`ai`、`quality`。
- 不使用 Celery result backend 作为业务真相。

- [x] **步骤 2：实现 `tasks.py`**

实现要求：

- 定义 `process_render_job(job_id: str) -> None`，绑定到 `queue="render"`。
- task 内部创建 `SessionLocal()`，调用 `RenderPipeline(db_session, MockAiRenderAdapter()).run(job_id)`。
- finally 中关闭 session。
- 定义 `CeleryRenderJobQueue.enqueue_render_job(job_id)`，内部调用 `process_render_job.delay(job_id)`。

- [x] **步骤 3：运行 Celery 测试并确认通过**

运行：

```sh
cd apps/api
uv run pytest tests/workers/test_mock_render_pipeline.py -v
```

预期：worker 测试全部通过。

---

## 任务 8.7：回归验证和文档更新

状态：已完成

**文件：**

- 修改：`docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改：`docs/superpowers/plans/2026-05-04-task-8-celery-mock-ai-rendering-implementation-plan.md`
- 修改：`docs/project-progress.md`

- [x] **步骤 1：运行后端任务范围测试**

运行：

```sh
cd apps/api
uv run pytest tests/workers/test_mock_render_pipeline.py tests/domains/test_render_state_machine.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py tests/api/test_openapi_contract.py -v
```

预期：全部通过。

- [x] **步骤 2：运行 worker 相关 Ruff 检查**

运行：

```sh
cd apps/api
uv run ruff check app/integrations/ai_render app/domains/rendering/pipeline.py app/workers tests/workers/test_mock_render_pipeline.py
```

预期：通过。

- [x] **步骤 3：确认 API client 不需要生成更新**

运行：

```sh
cd packages/api-client
npm run typecheck
```

预期：类型检查通过；本任务不改变 API 契约。

- [x] **步骤 4：更新计划状态**

更新要求：

- 主实施计划中任务 8 标记为已完成。
- 主实施计划中任务 9 标记为下一项。
- 本任务计划所有已完成步骤勾选。
- `docs/project-progress.md` 更新到任务 8 完成，进度为 9 / 16。

- [x] **步骤 5：最终验证**

运行：

```sh
cd apps/api
uv run pytest tests/test_health.py tests/domains/test_render_status.py tests/api/test_openapi_contract.py tests/db/test_models.py tests/integrations/test_kujiale_mock.py tests/domains/test_floorplan_service.py tests/api/test_floorplan_routes.py tests/domains/test_user_service.py tests/domains/test_quota_service.py tests/api/test_user_quota_routes.py tests/domains/test_style_templates.py tests/api/test_style_template_routes.py tests/domains/test_render_state_machine.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py tests/workers/test_mock_render_pipeline.py -v
```

预期：任务 0 到任务 8 范围内的后端测试全部通过。
