# 任务 7：渲染任务状态机实施计划

> **给执行 agent 的要求：** 按本计划逐步执行，使用复选框记录进度。每个开发步骤必须先写失败测试并确认失败，再实现代码并确认通过。

**目标：** 实现渲染任务状态流转规则、创建渲染任务接口和渲染任务轮询接口。

**架构：** `state_machine.py` 只定义状态流转和非法流转错误；`service.py` 负责编排用户、额度、风格模板、户型快照、渲染任务和初始场景；`router.py` 只处理 FastAPI 依赖注入、`X-Mock-User-Id` 当前用户识别和 HTTP 错误转换。任务 8 才接入真实 Celery worker，本任务只提供 `RenderJobQueue` 协议和默认 no-op 队列，确保创建任务时已有明确入队边界。

**技术栈：** FastAPI、SQLAlchemy ORM、Pydantic、Pytest、OpenAPI TypeScript client 生成流程。

---

## 范围与边界

本任务只实现主计划中的任务 7，不实现 worker 渲染流水线、AI 供应商适配器、图片资产生成、管理端任务列表、场景重试或线索提交。`POST /api/v1/render-jobs` 在 MVP 本地模式下使用 `X-Mock-User-Id` header 识别当前用户；`GET /api/v1/render-jobs/{job_id}` 只允许读取该用户自己的任务，未找到或不属于该用户均返回 404。

创建渲染任务时会同步创建或复用户型快照和结构快照，因此任务落库状态为 `STRUCTURE_READY`。后续任务 8 的 worker 从 `STRUCTURE_READY` 流转到 `RENDERING`。

## 文件职责

- 新增 `apps/api/app/domains/rendering/state_machine.py`：定义允许的 `RenderJobStatus` 流转、终态集合和非法流转错误。
- 新增 `apps/api/app/domains/rendering/service.py`：实现渲染任务创建、轮询查询、快照复用、额度扣减、初始场景创建、入队边界和 ORM 到 Pydantic schema 转换。
- 修改 `apps/api/app/domains/rendering/router.py`：接入服务层，实现创建和轮询接口，保留管理端列表与重试接口为 501。
- 新增 `apps/api/tests/domains/test_render_state_machine.py`：覆盖合法与非法状态流转。
- 新增 `apps/api/tests/domains/test_render_job_creation.py`：覆盖创建任务服务、快照复用、额度扣减、风格模板校验和轮询查询。
- 新增 `apps/api/tests/api/test_render_job_routes.py`：覆盖创建接口、轮询接口、鉴权 header、任务不存在、户型不存在和额度不足。
- 按需更新 `packages/api-client/openapi.json` 和 `packages/api-client/src/generated/schema.d.ts`。
- 更新本任务计划、主实施计划和 `docs/project-progress.md`。

## 行为约定

- 允许的主线流转：
  - `CREATED -> PLAN_RESOLVED`
  - `PLAN_RESOLVED -> STRUCTURE_READY`
  - `STRUCTURE_READY -> RENDERING`
  - `RENDERING -> PARTIAL_READY`
  - `RENDERING -> SUCCEEDED`
  - `RENDERING -> FAILED`
  - `PARTIAL_READY -> SUCCEEDED`
  - `PARTIAL_READY -> FAILED`
- 非终态可流转到 `EXPIRED`：`CREATED`、`PLAN_RESOLVED`、`STRUCTURE_READY`、`RENDERING`、`PARTIAL_READY`。
- 终态为 `SUCCEEDED`、`FAILED`、`EXPIRED`，终态不能再流转。
- 创建渲染任务时至少创建两个初始场景：`living_room` 和 `master_bedroom`，状态均为 `PENDING`。
- 创建渲染任务前先确认当前用户存在、风格模板存在且启用、今日额度仍有剩余。
- 额度扣减使用已创建的 `RenderJob.id`，扣减 reason 仍由 `QuotaService` 维护。
- 已存在相同 `plan_id` 的户型快照和结构快照时复用最新快照；没有可复用快照时调用 `FloorPlanService.create_snapshots(plan_id)`。

---

## 任务 7.1：编写状态机失败测试

状态：已完成

**文件：**

- 新增：`apps/api/tests/domains/test_render_state_machine.py`

- [x] **步骤 1：新增合法流转测试**

测试应覆盖主线流转和非终态流转到 `EXPIRED`。

- [x] **步骤 2：新增非法流转测试**

测试应覆盖：

- `SUCCEEDED -> RENDERING`
- `FAILED -> SUCCEEDED`
- `EXPIRED -> RENDERING`
- `CREATED -> SUCCEEDED`

- [x] **步骤 3：运行状态机测试并确认失败**

运行：

```sh
cd apps/api
uv run pytest tests/domains/test_render_state_machine.py -v
```

预期：测试失败，原因是 `apps/api/app/domains/rendering/state_machine.py` 尚未实现。

---

## 任务 7.2：实现状态机

状态：已完成

**文件：**

- 新增：`apps/api/app/domains/rendering/state_machine.py`

- [x] **步骤 1：实现状态机模块**

实现要求：

- 提供 `InvalidRenderJobStatusTransitionError`。
- 提供 `TERMINAL_RENDER_JOB_STATUSES`。
- 提供 `can_transition_render_job(current, target) -> bool`。
- 提供 `ensure_render_job_transition_allowed(current, target) -> None`。

- [x] **步骤 2：运行状态机测试并确认通过**

运行：

```sh
cd apps/api
uv run pytest tests/domains/test_render_state_machine.py -v
```

预期：状态机测试全部通过。

---

## 任务 7.3：编写渲染任务服务失败测试

状态：已完成

**文件：**

- 新增：`apps/api/tests/domains/test_render_job_creation.py`

- [x] **步骤 1：新增创建任务服务测试**

测试应覆盖：

- 创建任务会创建 `RenderJob`、两个初始 `RenderScene`、扣减一次额度并调用队列入队。
- 响应包含户型快照、结构快照、风格模板、场景列表和计数字段。
- 创建后的任务状态为 `STRUCTURE_READY`。

- [x] **步骤 2：新增快照复用测试**

测试应覆盖：已有相同 `plan_id` 的户型快照和结构快照时，不重复创建快照。

- [x] **步骤 3：新增失败分支测试**

测试应覆盖：

- 今日额度不足时抛出 `QuotaExceededError` 且不创建任务。
- 风格模板不存在或已停用时抛出领域错误。
- 户型不存在时透出 `FloorPlanNotFoundError`。
- 查询不存在或不属于当前用户的任务时抛出 `RenderJobNotFoundError`。

- [x] **步骤 4：运行服务测试并确认失败**

运行：

```sh
cd apps/api
uv run pytest tests/domains/test_render_job_creation.py -v
```

预期：测试失败，原因是 `apps/api/app/domains/rendering/service.py` 尚未实现。

---

## 任务 7.4：实现渲染任务服务

状态：已完成

**文件：**

- 新增：`apps/api/app/domains/rendering/service.py`

- [x] **步骤 1：实现服务错误和队列协议**

实现要求：

- 提供 `RenderJobNotFoundError`。
- 提供 `StyleTemplateUnavailableError`。
- 提供 `RenderJobQueue` 协议。
- 提供 `NoopRenderJobQueue`。

- [x] **步骤 2：实现 `create_render_job`**

实现要求：

- 参数为 `user_id` 和 `CreateRenderJobRequest`。
- 调用 `QuotaService.get_today_quota` 检查剩余额度。
- 确认风格模板存在且 `enabled=True`。
- 复用或创建户型快照和结构快照。
- 创建 `RenderJob`，状态使用 `STRUCTURE_READY`。
- 创建 `living_room` 和 `master_bedroom` 两个 `RenderScene`，状态使用 `PENDING`。
- 调用 `QuotaService.deduct_for_render_job(user_id, render_job_id)`。
- 调用 `queue.enqueue_render_job(render_job_id)`。
- 返回完整 `RenderJob` schema。

- [x] **步骤 3：实现 `get_render_job`**

实现要求：

- 参数为 `user_id` 和 `job_id`。
- 只返回该用户自己的任务。
- 响应包含快照、结构、风格、场景、资产和成功/失败场景数量。

- [x] **步骤 4：运行服务测试并确认通过**

运行：

```sh
cd apps/api
uv run pytest tests/domains/test_render_job_creation.py -v
```

预期：服务测试全部通过。

---

## 任务 7.5：编写路由失败测试

状态：已完成

**文件：**

- 新增：`apps/api/tests/api/test_render_job_routes.py`

- [x] **步骤 1：新增 API 创建和轮询测试**

测试应覆盖：

- `POST /api/v1/render-jobs` 返回 201，响应包含 `STRUCTURE_READY` 状态和两个初始场景。
- 创建任务后 `GET /api/v1/render-jobs/{job_id}` 能返回同一任务。
- 创建任务后今日额度剩余为 0。

- [x] **步骤 2：新增 API 错误测试**

测试应覆盖：

- 缺少 `X-Mock-User-Id` 返回 401。
- 查询不存在任务返回 404。
- 创建不存在户型返回 404。
- 额度不足返回 409。

- [x] **步骤 3：运行路由测试并确认失败**

运行：

```sh
cd apps/api
uv run pytest tests/api/test_render_job_routes.py -v
```

预期：测试失败，原因是当前渲染路由仍返回 501 或未处理 header。

---

## 任务 7.6：实现渲染任务路由

状态：已完成

**文件：**

- 修改：`apps/api/app/domains/rendering/router.py`

- [x] **步骤 1：接入服务依赖**

实现要求：

- 使用 `Depends(get_db_session)` 和 `Depends(get_settings)`。
- 构造 `FloorPlanService`、`QuotaService` 和 `RenderJobService`。
- 使用 `MockKujialeAdapter` 作为 MVP 本地适配器。

- [x] **步骤 2：实现创建和轮询接口**

实现要求：

- `POST /api/v1/render-jobs` 读取 `X-Mock-User-Id`。
- `GET /api/v1/render-jobs/{job_id}` 读取 `X-Mock-User-Id`。
- 缺少 header 返回 401。
- `RenderJobNotFoundError`、`StyleTemplateUnavailableError`、`UserNotFoundError`、`FloorPlanNotFoundError` 转为 404。
- `QuotaExceededError` 转为 409。

- [x] **步骤 3：运行路由测试并确认通过**

运行：

```sh
cd apps/api
uv run pytest tests/api/test_render_job_routes.py -v
```

预期：路由测试全部通过。

---

## 任务 7.7：契约生成、回归验证和文档更新

状态：已完成

**文件：**

- 按需修改：`packages/api-client/openapi.json`
- 按需修改：`packages/api-client/src/generated/schema.d.ts`
- 修改：`docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改：`docs/superpowers/plans/2026-05-04-task-7-render-job-state-machine-implementation-plan.md`
- 修改：`docs/project-progress.md`

- [x] **步骤 1：运行后端任务范围测试**

运行：

```sh
cd apps/api
uv run pytest tests/domains/test_render_state_machine.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py tests/api/test_openapi_contract.py -v
```

预期：全部通过。

- [x] **步骤 2：运行渲染任务相关 Ruff 检查**

运行：

```sh
cd apps/api
uv run ruff check app/domains/rendering tests/domains/test_render_state_machine.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py
```

预期：通过。

- [x] **步骤 3：导出 OpenAPI 并生成 API client**

运行：

```sh
cd apps/api
uv run python scripts/export_openapi.py

cd ../../packages/api-client
npm run generate
npm run typecheck
```

预期：生成流程和类型检查通过。

- [x] **步骤 4：更新计划状态**

更新要求：

- 主实施计划中任务 7 标记为已完成。
- 主实施计划中任务 8 标记为下一项。
- 本任务计划所有已完成步骤勾选。
- `docs/project-progress.md` 更新到任务 7 完成，进度为 8 / 16。

- [x] **步骤 5：最终验证**

运行：

```sh
cd apps/api
uv run pytest tests/test_health.py tests/domains/test_render_status.py tests/api/test_openapi_contract.py tests/db/test_models.py tests/integrations/test_kujiale_mock.py tests/domains/test_floorplan_service.py tests/api/test_floorplan_routes.py tests/domains/test_user_service.py tests/domains/test_quota_service.py tests/api/test_user_quota_routes.py tests/domains/test_style_templates.py tests/api/test_style_template_routes.py tests/domains/test_render_state_machine.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py -v
```

预期：任务 0 到任务 7 范围内的后端测试全部通过。
