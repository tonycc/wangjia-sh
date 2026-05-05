# 任务 9：咨询线索提交实施计划

> **给执行 agent 的要求：** 按本计划逐步执行，使用复选框记录进度。每个开发步骤必须先写失败测试并确认失败，再实现代码并确认通过。

**目标：** 实现用户从渲染结果提交咨询线索，并提供管理端线索列表查询。

**架构：** `LeadService` 负责校验当前用户的渲染任务、持久化 `ConsultLead`、执行管理端过滤查询和 ORM 到 Pydantic schema 的转换；`leads/router.py` 只处理 FastAPI 依赖注入、`X-Mock-User-Id` 当前用户识别、查询参数解析和 HTTP 错误转换。数据库结构已在任务 3 中创建，本任务不新增迁移。

**技术栈：** FastAPI、SQLAlchemy ORM、Pydantic、Pytest、OpenAPI TypeScript client 生成流程。

---

## 范围与边界

本任务只实现主计划中的任务 9，不实现管理端线索详情、线索状态更新、跟进备注、CRM 分配、手机号脱敏权限、前端页面或通知能力。

小程序侧提交接口使用 `X-Mock-User-Id` header 识别当前用户。用户只能给自己的渲染任务提交线索；任务不存在或不属于当前用户时返回 404。管理端列表暂不加鉴权，延续当前管理端 MVP 占位接口风格。

`ConsultLead.status` 沿用现有数据库默认值 `new` 和现有 schema 默认值，不在本任务中调整为大写枚举，避免引入数据库默认值迁移。

## 文件职责

- 修改 `apps/api/app/domains/leads/router.py`：接入 `LeadService`，实现提交线索和管理端列表接口。
- 修改 `apps/api/app/domains/leads/schemas.py`：保持现有请求字段，按需要补充 schema 配置；不改变现有响应字段语义。
- 新增 `apps/api/app/domains/leads/service.py`：实现线索创建、任务归属校验、管理端过滤和 schema 转换。
- 新增 `apps/api/tests/domains/test_leads.py`：覆盖线索创建关联、任务归属、管理端 status/date/style 过滤。
- 新增 `apps/api/tests/api/test_lead_routes.py`：覆盖 API 提交、管理端列表、缺少 header 和未知任务错误。
- 按需更新 `packages/api-client/openapi.json` 和 `packages/api-client/src/generated/schema.d.ts`。
- 更新本任务计划、主实施计划和 `docs/project-progress.md`。

## 行为约定

- `POST /api/v1/render-jobs/{job_id}/leads` 请求字段为 `phone`、`contact_name`、`city`、`note`。
- 创建线索时写入 `user_id`、`render_job_id`、`floor_plan_snapshot_id`、`style_template_id`、`phone`、`contact_name`、`city`、`note` 和 `status="new"`。
- 返回 schema 中 `plan_snapshot_id` 映射数据库字段 `floor_plan_snapshot_id`。
- `GET /api/v1/admin/leads` 支持过滤：
  - `status`
  - `date_from`
  - `date_to`
  - `style_template_id`
- `date_from` 和 `date_to` 使用 `YYYY-MM-DD` 日期；`date_to` 按包含整天处理。
- 管理端列表按 `created_at` 倒序返回。

---

## 任务 9.1：编写领域层失败测试

状态：已完成

**文件：**

- 新增：`apps/api/tests/domains/test_leads.py`

- [x] **步骤 1：新增线索创建关联测试**

测试应覆盖：

- 使用任务 7 的 `RenderJobService` 创建渲染任务。
- `LeadService.create_lead` 创建 `ConsultLead`。
- 数据库行包含用户 ID、渲染任务 ID、户型快照 ID、风格模板 ID 和联系方式字段。
- 返回 schema 的 `plan_snapshot_id` 等于渲染任务的 `floor_plan_snapshot_id`。

- [x] **步骤 2：新增任务归属错误测试**

测试应覆盖：

- 未知 `job_id` 抛出 `RenderJobNotFoundError`。
- 其他用户的 `job_id` 抛出 `RenderJobNotFoundError`。

- [x] **步骤 3：新增管理端过滤测试**

测试应覆盖：

- `status` 过滤。
- `style_template_id` 过滤。
- `date_from` / `date_to` 日期范围过滤。

- [x] **步骤 4：运行领域层测试并确认失败**

运行：

```sh
cd apps/api
uv run pytest tests/domains/test_leads.py -v
```

预期：测试失败，原因是 `apps/api/app/domains/leads/service.py` 尚未实现。

---

## 任务 9.2：实现线索服务

状态：已完成

**文件：**

- 新增：`apps/api/app/domains/leads/service.py`

- [x] **步骤 1：实现 `LeadService.create_lead`**

实现要求：

- 参数为 `user_id`、`job_id` 和 `CreateConsultLeadRequest`。
- 只查询 `RenderJob.id == job_id` 且 `RenderJob.user_id == user_id` 的任务。
- 未找到时抛出 `RenderJobNotFoundError`。
- 创建并提交 `db_models.ConsultLead`。
- 返回 `app.domains.leads.schemas.ConsultLead`。

- [x] **步骤 2：实现 `LeadService.list_admin_leads`**

实现要求：

- 参数为 `status`、`date_from`、`date_to` 和 `style_template_id`。
- 支持组合过滤。
- `date_to` 包含当天 23:59:59.999999。
- 按 `created_at` 倒序返回。

- [x] **步骤 3：运行领域层测试并确认通过**

运行：

```sh
cd apps/api
uv run pytest tests/domains/test_leads.py -v
```

预期：领域层线索测试全部通过。

---

## 任务 9.3：编写路由失败测试

状态：已完成

**文件：**

- 新增：`apps/api/tests/api/test_lead_routes.py`

- [x] **步骤 1：新增 API 提交和管理端列表测试**

测试应覆盖：

- 登录并创建渲染任务后，`POST /api/v1/render-jobs/{job_id}/leads` 返回 201。
- 响应包含用户 ID、渲染任务 ID、户型快照 ID、风格模板 ID 和联系方式字段。
- `GET /api/v1/admin/leads` 能查到该线索。

- [x] **步骤 2：新增 API 错误测试**

测试应覆盖：

- 缺少 `X-Mock-User-Id` 返回 401。
- 未知或不属于当前用户的 `job_id` 返回 404。

- [x] **步骤 3：运行路由测试并确认失败**

运行：

```sh
cd apps/api
uv run pytest tests/api/test_lead_routes.py -v
```

预期：测试失败，原因是当前 `leads/router.py` 仍返回 501。

---

## 任务 9.4：实现线索路由

状态：已完成

**文件：**

- 修改：`apps/api/app/domains/leads/router.py`

- [x] **步骤 1：接入服务依赖**

实现要求：

- 使用 `Depends(get_db_session)` 获取数据库会话。
- 提供 `get_lead_service` 依赖函数。

- [x] **步骤 2：实现提交线索接口**

实现要求：

- 读取 `X-Mock-User-Id`。
- 缺少 header 返回 401。
- 调用 `LeadService.create_lead`。
- `RenderJobNotFoundError` 转为 404。

- [x] **步骤 3：实现管理端列表接口**

实现要求：

- 支持查询参数 `status`、`date_from`、`date_to` 和 `style_template_id`。
- 调用 `LeadService.list_admin_leads`。

- [x] **步骤 4：运行路由测试并确认通过**

运行：

```sh
cd apps/api
uv run pytest tests/api/test_lead_routes.py -v
```

预期：路由测试全部通过。

---

## 任务 9.5：契约生成、回归验证和文档更新

状态：已完成

**文件：**

- 按需修改：`packages/api-client/openapi.json`
- 按需修改：`packages/api-client/src/generated/schema.d.ts`
- 修改：`docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`
- 修改：`docs/superpowers/plans/2026-05-05-task-9-consult-leads-implementation-plan.md`
- 修改：`docs/project-progress.md`

- [x] **步骤 1：运行后端任务范围测试**

运行：

```sh
cd apps/api
uv run pytest tests/domains/test_leads.py tests/api/test_lead_routes.py tests/api/test_openapi_contract.py -v
```

预期：全部通过。

- [x] **步骤 2：运行线索相关 Ruff 检查**

运行：

```sh
cd apps/api
uv run ruff check app/domains/leads tests/domains/test_leads.py tests/api/test_lead_routes.py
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

- 主实施计划中任务 9 标记为已完成。
- 主实施计划中任务 10 标记为下一项。
- 本任务计划所有已完成步骤勾选。
- `docs/project-progress.md` 更新到任务 9 完成，进度为 10 / 16。

- [x] **步骤 5：最终验证**

运行：

```sh
cd apps/api
uv run pytest tests/test_health.py tests/domains/test_render_status.py tests/api/test_openapi_contract.py tests/db/test_models.py tests/integrations/test_kujiale_mock.py tests/domains/test_floorplan_service.py tests/api/test_floorplan_routes.py tests/domains/test_user_service.py tests/domains/test_quota_service.py tests/api/test_user_quota_routes.py tests/domains/test_style_templates.py tests/api/test_style_template_routes.py tests/domains/test_render_state_machine.py tests/domains/test_render_job_creation.py tests/api/test_render_job_routes.py tests/workers/test_mock_render_pipeline.py tests/domains/test_leads.py tests/api/test_lead_routes.py -v
```

预期：任务 0 到任务 9 范围内的后端测试全部通过。
