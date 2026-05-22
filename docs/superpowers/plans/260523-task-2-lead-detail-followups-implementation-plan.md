# Task 2 线索详情与跟进后端 API 实施计划

**任务编号:** Task 2

**任务名称:** 线索详情与跟进后端 API

**状态:** 已完成

## 1. 目标

支持管理端查看单条线索详情、更新线索状态、添加跟进备注，并在新跟进记录中写入默认租户 `system_default`。本任务只实现后端 API、数据库表、OpenAPI 契约和生成类型，不实现管理端页面。

## 2. 涉及文件或模块

- Modify: `apps/api/app/db/models.py`
- Create: `apps/api/app/db/migrations/versions/260523_create_consult_lead_followups.py`
- Modify: `apps/api/app/domains/leads/schemas.py`
- Modify: `apps/api/app/domains/leads/service.py`
- Modify: `apps/api/app/domains/leads/router.py`
- Modify: `apps/api/tests/domains/test_leads.py`
- Modify: `apps/api/tests/api/test_lead_routes.py`
- Modify: `apps/api/tests/api/test_openapi_contract.py`
- Modify: `apps/api/tests/db/test_models.py`
- Generate: `packages/api-client/openapi.json`
- Generate: `packages/api-client/src/generated/schema.d.ts`
- Modify: `docs/superpowers/plans/260523-task-web-admin-overall-implementation-plan.md`
- Modify: `docs/superpowers/plans/260523-task-2-lead-detail-followups-implementation-plan.md`

## 3. 开发步骤

- [x] **Step 2.1: 写领域层失败测试**

  在 `apps/api/tests/domains/test_leads.py` 增加测试，验证 `LeadService.update_admin_lead()` 更新状态、创建跟进记录、跟进记录写入 `tenant_id = "system_default"`，并返回脱敏手机号和 followups。

- [x] **Step 2.2: 运行领域测试确认失败**

  运行：

  ```sh
  cd apps/api
  uv run pytest tests/domains/test_leads.py::test_update_admin_lead_status_creates_followup -v
  ```

  预期：因 model、schema 或 service 方法尚不存在失败。

- [x] **Step 2.3: 新增 model 和 migration**

  在 `apps/api/app/db/models.py` 新增 `ConsultLeadFollowUp`，并给 `ConsultLead` 添加 `followups` relationship。新增 migration 创建 `consult_lead_followups` 表和 `ix_consult_lead_followups_tenant_lead_created` 索引。

- [x] **Step 2.4: 新增 schema**

  在 `apps/api/app/domains/leads/schemas.py` 新增：

  - `LeadStatus = Literal["new", "contacted", "invalid", "closed"]`
  - `ConsultLeadFollowUp`
  - `ConsultLeadDetail`
  - `UpdateConsultLeadRequest`

- [x] **Step 2.5: 实现 service 和 router**

  增加管理端线索详情与更新方法：

  - `LeadService.get_admin_lead()`
  - `LeadService.update_admin_lead()`
  - `GET /api/v1/admin/leads/{lead_id}`
  - `PATCH /api/v1/admin/leads/{lead_id}`

  管理端 operator ID 在本地 token 阶段使用 `"local-admin"`。

- [x] **Step 2.6: API route tests 和 OpenAPI tests**

  覆盖：

  - `GET /api/v1/admin/leads/{lead_id}` 返回详情和 followups。
  - `PATCH /api/v1/admin/leads/{lead_id}` 更新状态并新增跟进记录。
  - 非法状态返回 422。
  - 缺失 admin token 返回 401。
  - OpenAPI 暴露新增路径和 schema。

- [x] **Step 2.7: 数据库元数据测试**

  更新 `apps/api/tests/db/test_models.py`，覆盖 `consult_lead_followups` 表、外键和租户维度索引。

- [x] **Step 2.8: 验证后端**

  运行：

  ```sh
  cd apps/api
  uv run pytest tests/domains/test_leads.py tests/api/test_lead_routes.py tests/api/test_openapi_contract.py tests/db/test_models.py -v
  uv run ruff check app/domains/leads app/db/models.py tests/domains/test_leads.py tests/api/test_lead_routes.py tests/api/test_openapi_contract.py tests/db/test_models.py
  ```

- [x] **Step 2.9: 导出 OpenAPI 并生成 API client**

  运行：

  ```sh
  cd apps/api
  uv run python scripts/export_openapi.py
  cd ../..
  npm --workspace packages/api-client run generate
  npm --workspace packages/api-client run typecheck
  npm run check:openapi-drift
  ```

- [x] **Step 2.10: 差异检查**

  运行：

  ```sh
  git diff --check
  git status --short
  ```

- [x] **Step 2.11: 提交任务改动**

  提交信息建议：

  ```sh
  git commit -m "Add admin lead detail followups API"
  ```

- [x] **Step 2.12: 质量复核修复**

  修复代码质量复核提出的 Task 2 问题：

  - `LeadService.update_admin_lead()` 在 `expire_on_commit=False` session 下返回详情时，强制刷新已载入的 `followups` relationship，确保 PATCH 响应立即包含新跟进记录。
  - `UpdateConsultLeadRequest` 要求至少提供 `status` 或非空 `follow_up_note`，空对象、全 null 和空白备注由 API 返回 422。
  - `LeadService.update_admin_lead()` 增加空更新防御，直接调用时抛出 `EmptyLeadUpdateError`，避免污染跟进历史。
  - `ConsultLead.followups` 排序追加 `id` 作为相同 `created_at` 下的稳定 tie-breaker。
  - 已补充 `expire_on_commit=False`、空更新不创建 followup、API 空更新和空白备注 422 的回归测试。

## 4. 验证方式

- `cd apps/api && uv run pytest tests/domains/test_leads.py tests/api/test_lead_routes.py tests/api/test_openapi_contract.py tests/db/test_models.py -v`
- `cd apps/api && uv run ruff check app/domains/leads app/db/models.py tests/domains/test_leads.py tests/api/test_lead_routes.py tests/api/test_openapi_contract.py tests/db/test_models.py`
- `cd apps/api && uv run python scripts/export_openapi.py`
- `npm --workspace packages/api-client run generate`
- `npm --workspace packages/api-client run typecheck`
- `npm run check:openapi-drift`
- `git diff --check`

## 5. 可能影响的上下游模块

- 管理端 Task 3 将使用新增详情和 PATCH 接口构建线索跟进 UI。
- `packages/api-client/src/generated/schema.d.ts` 由 OpenAPI 重新生成，小程序和管理端引用类型可能感知新增 schema。
- 新表只保存后续跟进记录，不回填历史跟进；历史线索详情返回空 followups。
- 本任务新增 migration，不修改既有字段，不改变小程序提交线索接口行为。
