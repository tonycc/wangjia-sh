# Web 管理端整体实施计划 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 按已确认的 Web 管理端产品方案，分阶段完成运营闭环、任务排查、用户运营、配置中心、登录权限、本地验收和生产准备能力。

**Architecture:** 管理端继续使用 Vue 3 + Element Plus，以 FastAPI OpenAPI 作为唯一 API 契约来源。当前按单租户交付，服务端保留默认租户上下文，后续新增数据、配置、审计和异步任务时避免锁死单租户。

**Tech Stack:** Vue 3、Element Plus、Vite、TypeScript、FastAPI、Pydantic、SQLAlchemy、Alembic、SQLite/PostgreSQL、OpenAPI generated API client、npm、uv、pytest、ruff。

---

## 0. 执行规则

- 状态值使用 `未开始`、`进行中`、`已完成` 或 `阻塞`。
- 每次只执行一个任务；任务完成并验证后再进入下一项。
- 每个任务按 TDD 方式推进: 先写失败测试或 UI 契约，再实现，再验证。
- API 字段变更必须从后端 schema 和路由开始，再导出 OpenAPI、生成 API client，最后改管理端。
- 不手工修改 `packages/api-client/src/generated/*`。
- 当前产品按单租户实现；新增表、配置、审计、worker 任务时必须考虑默认租户 `system_default` 的归属。
- 每个任务完成后至少运行本任务列出的验证命令；无法运行时记录原因。

## 1. 总体任务状态

| 顺序 | 任务 | 状态 | 说明 |
| --- | --- | --- | --- |
| 0 | 收口当前管理端详情增强 | 已完成 | 已验证并提交 |
| 1 | 单租户上下文与多租户预留基线 | 已完成 | 为后续新增表和审计提供默认租户边界 |
| 2 | 线索详情与跟进后端 API | 已完成 | 支持详情、状态更新、备注记录 |
| 3 | 管理端线索跟进 UI | 已完成 | 支持客服运营闭环 |
| 4 | 渲染任务列表与详情排查增强 | 已完成 | 补时间、耗时、状态时间线和中间产物入口 |
| 5 | 用户详情与用户运营 | 已完成 | 补用户详情、任务、线索和额度视图 |
| 6 | Dashboard 聚合指标 | 已完成 | 后端聚合指标和前端展示 |
| 7 | 管理端登录、权限与审计基础 | 已完成 | 从本地 token 过渡到管理员会话 |
| 8 | 配置中心第一阶段 | 已完成 | 免费额度、渲染策略、运营开关 |
| 9 | 外部接入配置中心 | 已完成 | AI 供应商和酷家乐配置 |
| 10 | 本地验收与生产准备 | 已完成 | 环境、检查清单、端到端验收 |

## 2. 文件与模块边界

### 2.1 后端

- `apps/api/app/core/tenancy.py`: 默认租户上下文和租户校验工具。
- `apps/api/app/core/security.py`: 管理员身份、角色和租户上下文解析。
- `apps/api/app/db/models.py`: 新增表、字段和关系。
- `apps/api/app/db/migrations/versions/*`: Alembic migration。
- `apps/api/app/domains/leads/*`: 线索详情、跟进记录、状态更新。
- `apps/api/app/domains/rendering/*`: 管理端任务详情、状态时间线、排查字段。
- `apps/api/app/domains/users/*`: 管理端用户详情和用户维度聚合。
- `apps/api/app/domains/admin/*`: 后续可新增 Dashboard、配置中心、审计等管理端专属领域。
- `apps/api/tests/**`: 后端单元和 API 回归测试。

### 2.2 管理端

- `apps/admin-web/src/api/client.ts`: 管理端 API 封装，只引用生成类型。
- `apps/admin-web/src/router.ts`: 页面路由。
- `apps/admin-web/src/app.vue`: 应用外壳和导航。
- `apps/admin-web/src/views/dashboard/index.vue`: Dashboard。
- `apps/admin-web/src/views/render-jobs/*`: 任务列表、详情、结构预览、排查组件。
- `apps/admin-web/src/views/leads/*`: 线索列表、详情、跟进表单。
- `apps/admin-web/src/views/users/*`: 用户列表、详情。
- `apps/admin-web/src/views/style-templates/*`: 风格模板管理。
- `apps/admin-web/src/views/config/*`: 配置中心页面组。
- `apps/admin-web/src/views/audit/*`: 审计日志页面。
- `apps/admin-web/scripts/validate-ui-contract.mjs`: 管理端 UI 契约验证。

### 2.3 共享契约

- `packages/api-client/src/generated/*`: OpenAPI 生成产物，只能由生成脚本更新。
- `packages/shared-contracts/*`: 仅放非 API DTO 的业务常量，不镜像后端响应对象。

## 3. Task 0: 收口当前管理端详情增强

**状态:** 已完成

**目标:** 将已经完成的管理端任务详情增强、结构预览、资产预览和本地 API 代理配置验证并提交。

**Files:**

- Modify: `apps/admin-web/scripts/validate-ui-contract.mjs`
- Modify: `apps/admin-web/src/api/client.ts`
- Modify: `apps/admin-web/src/views/render-jobs/detail.vue`
- Create: `apps/admin-web/src/views/render-jobs/structure-preview.vue`
- Modify: `apps/admin-web/vite.config.ts`
- Create: `docs/product/admin-web-product-solution.md`
- Create: `docs/superpowers/plans/260523-task-web-admin-overall-implementation-plan.md`

**Steps:**

- [x] **Step 0.1: 检查工作区**

  Run:

  ```sh
  git status --short
  git diff --stat
  ```

  Expected: 只包含管理端详情增强、产品方案和本实施计划相关文件。

- [x] **Step 0.2: 运行管理端验证**

  Run:

  ```sh
  cd apps/admin-web
  npm run validate:ui
  npm run typecheck
  npm run lint
  npm run build
  ```

  Expected: 全部通过。

- [x] **Step 0.3: 运行仓库差异检查**

  Run:

  ```sh
  git diff --check
  ```

  Expected: 无 trailing whitespace 或 patch 格式问题。

- [x] **Step 0.4: 浏览器验收任务详情**

  Run:

  ```sh
  cd apps/admin-web
  VITE_API_PROXY_TARGET=http://127.0.0.1:8001 npm run dev -- --host 127.0.0.1 --port 4174 --strictPort
  ```

  Open: `http://127.0.0.1:4174/render-jobs/<已有任务 ID>`

  Expected:

  - 页面展示“户型结构预览”。
  - 页面展示空间、墙体、门窗、结构件统计。
  - 页面展示“渲染结果预览”图片卡片。
  - 没有接口跨域错误。

  Verification: 主控已完成浏览器验收，页面包含“户型结构预览”“结构数据摘要”“渲染结果预览”“未命名”“35.84㎡”“查看 mesh 原始快照”“1024 × 1024”；DOM 指标为资产卡片 2、资产图片 2、统计项“空间1、墙体10、门窗3、结构件6”、渲染墙体 22、空间 1，且无页面错误。

- [x] **Step 0.5: 提交当前改动**

  Run:

  ```sh
  git add apps/admin-web/scripts/validate-ui-contract.mjs apps/admin-web/src/api/client.ts apps/admin-web/src/views/render-jobs/detail.vue apps/admin-web/src/views/render-jobs/structure-preview.vue apps/admin-web/vite.config.ts docs/product/admin-web-product-solution.md docs/superpowers/plans/260523-task-web-admin-overall-implementation-plan.md
  git commit -m "Enhance admin render job diagnostics"
  ```

  Expected: 生成一条只包含管理端详情增强和产品/实施计划文档的提交。

## 4. Task 1: 单租户上下文与多租户预留基线

**状态:** 已完成

**任务级实施计划:** [260523-task-1-single-tenant-context-implementation-plan.md](260523-task-1-single-tenant-context-implementation-plan.md)

**目标:** 在不实现多租户管理的前提下，为后续新增配置、审计和跟进记录提供默认租户上下文。

**Files:**

- Create: `apps/api/app/core/tenancy.py`
- Modify: `apps/api/app/core/security.py`
- Test: `apps/api/tests/core/test_tenancy.py`
- Test: `apps/api/tests/core/test_security.py`
- Modify: `docs/product/admin-web-product-solution.md` if implementation发现产品约束需要补充

**Steps:**

- [x] **Step 1.1: 写默认租户测试**

  Add `apps/api/tests/core/test_tenancy.py`:

  ```python
  from app.core.tenancy import DEFAULT_TENANT_ID, TenantContext, get_default_tenant_context


  def test_default_tenant_context_is_stable() -> None:
      context = get_default_tenant_context()

      assert DEFAULT_TENANT_ID == "system_default"
      assert context.tenant_id == "system_default"
      assert context.tenant_name == "系统默认租户"
  ```

- [x] **Step 1.2: 运行测试确认失败**

  Run:

  ```sh
  cd apps/api
  uv run pytest tests/core/test_tenancy.py -v
  ```

  Expected: 因 `app.core.tenancy` 不存在失败。

- [x] **Step 1.3: 实现默认租户上下文**

  Create `apps/api/app/core/tenancy.py`:

  ```python
  from dataclasses import dataclass


  DEFAULT_TENANT_ID = "system_default"
  DEFAULT_TENANT_NAME = "系统默认租户"


  @dataclass(frozen=True)
  class TenantContext:
      tenant_id: str
      tenant_name: str


  def get_default_tenant_context() -> TenantContext:
      return TenantContext(
          tenant_id=DEFAULT_TENANT_ID,
          tenant_name=DEFAULT_TENANT_NAME,
      )
  ```

- [x] **Step 1.4: 验证默认租户测试通过**

  Run:

  ```sh
  cd apps/api
  uv run pytest tests/core/test_tenancy.py -v
  uv run ruff check app/core/tenancy.py tests/core/test_tenancy.py
  ```

  Expected: 全部通过。

- [x] **Step 1.5: 明确后续任务使用规则**

  在本计划后续任务执行时，新增表必须包含 `tenant_id` 字段，单租户阶段写入 `DEFAULT_TENANT_ID`。不在本任务中回填所有既有核心表，避免在没有租户管理功能时扩大数据库改造面。

## 5. Task 2: 线索详情与跟进后端 API

**状态:** 已完成

**任务级实施计划:** [260523-task-2-lead-detail-followups-implementation-plan.md](260523-task-2-lead-detail-followups-implementation-plan.md)

**目标:** 支持管理端查看单条线索详情、更新线索状态、添加跟进备注，并保留默认租户上下文。

**Files:**

- Modify: `apps/api/app/db/models.py`
- Create: `apps/api/app/db/migrations/versions/<revision>_create_consult_lead_followups.py`
- Modify: `apps/api/app/domains/leads/schemas.py`
- Modify: `apps/api/app/domains/leads/service.py`
- Modify: `apps/api/app/domains/leads/router.py`
- Test: `apps/api/tests/domains/test_leads.py`
- Test: `apps/api/tests/api/test_lead_routes.py`
- Modify generated later: `packages/api-client/src/generated/schema.d.ts` via generation script only

**API Design:**

- `GET /api/v1/admin/leads/{lead_id}` returns `ConsultLeadDetail`
- `PATCH /api/v1/admin/leads/{lead_id}` accepts `UpdateConsultLeadRequest`
- Allowed statuses: `new`、`contacted`、`invalid`、`closed`
- Follow-up record stores: `id`、`tenant_id`、`lead_id`、`operator_id`、`status`、`note`、`created_at`

**Steps:**

- [x] **Step 2.1: 写领域层失败测试**

  Add tests in `apps/api/tests/domains/test_leads.py`:

  ```python
  def test_update_admin_lead_status_creates_followup(db_session: Session) -> None:
      lead = create_lead_fixture(db_session)
      service = LeadService(db_session=db_session)

      updated = service.update_admin_lead(
          lead_id=lead.id,
          status="contacted",
          follow_up_note="已电话联系，用户希望周末回访",
          operator_id="admin-local",
      )

      assert updated.status == "contacted"
      assert updated.followups[0].note == "已电话联系，用户希望周末回访"
      assert updated.followups[0].tenant_id == "system_default"
  ```

  如果现有 fixture 名称不同，执行前先按当前测试文件里的 fixture 命名补齐 `create_lead_fixture`。

- [x] **Step 2.2: 运行领域测试确认失败**

  Run:

  ```sh
  cd apps/api
  uv run pytest tests/domains/test_leads.py::test_update_admin_lead_status_creates_followup -v
  ```

  Expected: 因 `update_admin_lead` 或 schema 不存在失败。

- [x] **Step 2.3: 新增 model 和 migration**

  在 `apps/api/app/db/models.py` 新增 `ConsultLeadFollowUp`:

  ```python
  class ConsultLeadFollowUp(TimestampMixin, Base):
      __tablename__ = "consult_lead_followups"

      id: Mapped[str] = mapped_column(String(36), primary_key=True)
      tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default=DEFAULT_TENANT_ID)
      lead_id: Mapped[str] = mapped_column(ForeignKey("consult_leads.id"), nullable=False)
      operator_id: Mapped[str] = mapped_column(String(64), nullable=False)
      status: Mapped[str] = mapped_column(String(32), nullable=False)
      note: Mapped[str | None] = mapped_column(Text)
  ```

  Migration creates the same table and index:

  ```python
  op.create_table(
      "consult_lead_followups",
      sa.Column("created_at", sa.DateTime(), nullable=False),
      sa.Column("updated_at", sa.DateTime(), nullable=False),
      sa.Column("id", sa.String(length=36), nullable=False),
      sa.Column("tenant_id", sa.String(length=64), nullable=False),
      sa.Column("lead_id", sa.String(length=36), nullable=False),
      sa.Column("operator_id", sa.String(length=64), nullable=False),
      sa.Column("status", sa.String(length=32), nullable=False),
      sa.Column("note", sa.Text(), nullable=True),
      sa.ForeignKeyConstraint(["lead_id"], ["consult_leads.id"]),
      sa.PrimaryKeyConstraint("id"),
  )
  op.create_index(
      "ix_consult_lead_followups_tenant_lead_created",
      "consult_lead_followups",
      ["tenant_id", "lead_id", "created_at"],
  )
  ```

- [x] **Step 2.4: 新增 schema**

  In `apps/api/app/domains/leads/schemas.py`:

  ```python
  from typing import Literal


  LeadStatus = Literal["new", "contacted", "invalid", "closed"]


  class ConsultLeadFollowUp(BaseModel):
      id: str
      tenant_id: str
      lead_id: str
      operator_id: str
      status: LeadStatus
      note: str | None = None


  class ConsultLeadDetail(ConsultLead):
      followups: list[ConsultLeadFollowUp] = Field(default_factory=list)


  class UpdateConsultLeadRequest(BaseModel):
      status: LeadStatus | None = None
      follow_up_note: str | None = Field(default=None, max_length=1000)
  ```

- [x] **Step 2.5: 实现 service 和 router**

  Add service methods:

  ```python
  def get_admin_lead(self, lead_id: str) -> ConsultLeadDetail:
      lead = self._get_lead_or_raise(lead_id)
      return self._to_detail_schema(lead)


  def update_admin_lead(
      self,
      lead_id: str,
      status: str | None,
      follow_up_note: str | None,
      operator_id: str,
  ) -> ConsultLeadDetail:
      lead = self._get_lead_or_raise(lead_id)
      next_status = status or lead.status
      lead.status = next_status
      followup = db_models.ConsultLeadFollowUp(
          id=str(uuid4()),
          tenant_id=DEFAULT_TENANT_ID,
          lead_id=lead.id,
          operator_id=operator_id,
          status=next_status,
          note=follow_up_note,
      )
      self.db_session.add(followup)
      self.db_session.commit()
      self.db_session.refresh(lead)
      return self._to_detail_schema(lead)
  ```

  Add routes:

  ```python
  @router.get("/api/v1/admin/leads/{lead_id}", response_model=ConsultLeadDetail)
  def get_admin_lead(
      lead_id: str,
      service: Annotated[LeadService, Depends(get_lead_service)],
      _admin: Annotated[None, Depends(require_admin_token)] = None,
  ) -> ConsultLeadDetail:
      return service.get_admin_lead(lead_id)


  @router.patch("/api/v1/admin/leads/{lead_id}", response_model=ConsultLeadDetail)
  def update_admin_lead(
      lead_id: str,
      request: UpdateConsultLeadRequest,
      service: Annotated[LeadService, Depends(get_lead_service)],
      _admin: Annotated[None, Depends(require_admin_token)] = None,
  ) -> ConsultLeadDetail:
      return service.update_admin_lead(
          lead_id=lead_id,
          status=request.status,
          follow_up_note=request.follow_up_note,
          operator_id="local-admin",
      )
  ```

  Operator ID in local token phase can be `"local-admin"` until formal admin auth is implemented.

- [x] **Step 2.6: API route tests**

  Add route tests covering:

  - `GET /api/v1/admin/leads/{lead_id}` returns detail and followups.
  - `PATCH /api/v1/admin/leads/{lead_id}` updates status.
  - Invalid status returns 422.
  - Missing admin token returns 401 or 403 according to current security behavior.

- [x] **Step 2.7: 验证后端与契约**

  Run:

  ```sh
  cd apps/api
  uv run pytest tests/domains/test_leads.py tests/api/test_lead_routes.py -v
  uv run ruff check app/domains/leads app/db/models.py tests/domains/test_leads.py tests/api/test_lead_routes.py
  ```

  Then export OpenAPI and regenerate API client using the repository’s existing contract commands:

  ```sh
  npm run check:openapi-drift
  ```

  Expected: tests pass, lint passes, OpenAPI generated types are in sync.

## 6. Task 3: 管理端线索跟进 UI

**状态:** 已完成

**任务级实施计划:** [260523-task-3-admin-lead-followup-ui-implementation-plan.md](260523-task-3-admin-lead-followup-ui-implementation-plan.md)

**目标:** 让客服在管理端完成线索查看、状态更新、备注添加和关联任务跳转。

**Files:**

- Modify: `apps/admin-web/src/api/client.ts`
- Modify: `apps/admin-web/src/router.ts`
- Modify: `apps/admin-web/src/views/leads/index.vue`
- Create: `apps/admin-web/src/views/leads/detail.vue`
- Modify: `apps/admin-web/scripts/validate-ui-contract.mjs`

**Steps:**

- [x] **Step 3.1: 写 UI 契约失败检查**

  Extend `apps/admin-web/scripts/validate-ui-contract.mjs`:

  ```js
  {
    file: "src/views/leads/detail.vue",
    required: ["线索详情", "跟进状态", "跟进备注", "保存跟进", "关联渲染任务"],
  }
  ```

  Run:

  ```sh
  cd apps/admin-web
  npm run validate:ui
  ```

  Expected: 因 `src/views/leads/detail.vue` 不存在失败。

- [x] **Step 3.2: 增加 API client 方法**

  In `apps/admin-web/src/api/client.ts` add typed methods:

  ```ts
  export type ConsultLeadDetail = components["schemas"]["ConsultLeadDetail"];
  export type UpdateConsultLeadRequest = components["schemas"]["UpdateConsultLeadRequest"];

  export function getAdminLead(leadId: string): Promise<ConsultLeadDetail> {
    return apiRequest<ConsultLeadDetail>({
      method: "GET",
      path: `/api/v1/admin/leads/${leadId}`,
    });
  }

  export function updateAdminLead(
    leadId: string,
    body: UpdateConsultLeadRequest,
  ): Promise<ConsultLeadDetail> {
    return apiRequest<ConsultLeadDetail>({
      body,
      method: "PATCH",
      path: `/api/v1/admin/leads/${leadId}`,
    });
  }
  ```

- [x] **Step 3.3: 增加路由**

  In `apps/admin-web/src/router.ts`:

  ```ts
  {
    component: () => import("./views/leads/detail.vue"),
    path: "/leads/:leadId",
    props: true,
  }
  ```

- [x] **Step 3.4: 列表增加详情入口**

  In `apps/admin-web/src/views/leads/index.vue`, turn lead ID or operation column into:

  ```vue
  <router-link class="code-text" :to="`/leads/${row.id}`">{{ row.id }}</router-link>
  ```

- [x] **Step 3.5: 创建线索详情页**

  Implement `apps/admin-web/src/views/leads/detail.vue` with:

  - 基础信息描述列表。
  - 手机号脱敏展示。
  - 状态选择 `new/contacted/invalid/closed`。
  - 备注 textarea。
  - 保存跟进按钮。
  - 跟进记录列表。
  - 关联渲染任务链接。

- [x] **Step 3.6: 管理端验证**

  Run:

  ```sh
  cd apps/admin-web
  npm run validate:ui
  npm run typecheck
  npm run lint
  npm run build
  ```

  Expected: 全部通过。

- [x] **Step 3.7: 浏览器验收**

  Open: `http://127.0.0.1:5173/leads`

  Expected:

  - 可以从线索列表进入详情。
  - 可以修改状态并保存备注。
  - 保存后跟进记录出现在详情页。
  - 可跳转关联渲染任务。

## 7. Task 4: 渲染任务列表与详情排查增强

**状态:** 已完成

**任务级实施计划:** [260523-task-4-render-job-diagnostics-implementation-plan.md](260523-task-4-render-job-diagnostics-implementation-plan.md)

**目标:** 补齐任务列表时间、耗时、结果入口，并让详情页支持独立详情 API、状态时间线和中间产物入口。

**Files:**

- Inspect: `apps/api/app/domains/rendering/schemas.py`（已有任务时间字段，无需改动）
- Modify: `apps/api/app/domains/rendering/service.py`
- Modify: `apps/api/app/domains/rendering/router.py`
- Test: `apps/api/tests/api/test_render_job_routes.py`
- Modify: `apps/admin-web/src/api/client.ts`
- Modify: `apps/admin-web/src/views/render-jobs/index.vue`
- Modify: `apps/admin-web/src/views/render-jobs/detail.vue`
- Modify: `apps/admin-web/scripts/validate-ui-contract.mjs`

**Steps:**

- [x] Add `GET /api/v1/admin/render-jobs/{job_id}` backend route with admin token.
- [x] Add API test proving admin can read any task and non-admin cannot.
- [x] Update admin client `getAdminRenderJob` to call the detail endpoint instead of loading the whole list.
- [x] Add list columns: 创建时间、更新时间、耗时、结果入口.
- [x] Add detail sections rendered from admin detail fields: `created_at`, `updated_at`, `status`, `scenes`, `assets`, `failure_summary`, `structure_snapshot.raw_snapshot_url`.
- [x] Run:

  ```sh
  cd apps/api
  uv run pytest tests/api/test_render_job_routes.py -v
  uv run ruff check app/domains/rendering tests/api/test_render_job_routes.py
  cd ../..
  npm run check:openapi-drift
  cd apps/admin-web
  npm run validate:ui
  npm run typecheck
  npm run lint
  npm run build
  ```

**验收标准:**

- 任务详情不再从列表里查找。
- 任务列表能直接判断创建时间、更新时间和耗时。
- 任务详情能帮助技术排查状态流转和中间产物。

## 8. Task 5: 用户详情与用户运营

**状态:** 已完成

**任务级实施计划:** [260523-task-5-user-detail-operations-implementation-plan.md](260523-task-5-user-detail-operations-implementation-plan.md)

**目标:** 支持查看单个用户的基础信息、额度状态、任务和线索记录。

**Files:**

- Modify: `apps/api/app/domains/users/schemas.py`
- Modify: `apps/api/app/domains/users/service.py`
- Modify: `apps/api/app/domains/users/router.py`
- Test: `apps/api/tests/api/test_user_quota_routes.py`
- Modify: `apps/admin-web/src/router.ts`
- Modify: `apps/admin-web/src/views/users/index.vue`
- Create: `apps/admin-web/src/views/users/detail.vue`
- Modify: `apps/admin-web/scripts/validate-ui-contract.mjs`

**Steps:**

- [x] Add `GET /api/v1/admin/users/{user_id}` returning user detail, quota summary, recent jobs and recent leads.
- [x] Add API route tests for success, not found and missing admin token.
- [x] Regenerate API client.
- [x] Add user detail route and page.
- [x] Link user list rows to detail page.
- [x] Run backend and admin validation commands.

**验收标准:**

- 运营可以从用户列表进入用户详情。
- 用户详情能看到手机号绑定状态、额度、最近任务和最近线索。
- 手机号和 openid 仍然脱敏展示。

## 9. Task 6: Dashboard 聚合指标

**状态:** 已完成

**任务级实施计划:** [260523-task-6-dashboard-summary-implementation-plan.md](260523-task-6-dashboard-summary-implementation-plan.md)

**目标:** 用后端聚合指标替代前端从多个列表临时计算的 Dashboard。

**Files:**

- Create: `apps/api/app/domains/admin/dashboard.py`
- Create or Modify: `apps/api/app/domains/admin/router.py`
- Modify: `apps/api/app/main.py`
- Test: `apps/api/tests/api/test_admin_dashboard_routes.py`
- Modify: `apps/admin-web/src/api/client.ts`
- Modify: `apps/admin-web/src/views/dashboard/index.vue`

**Steps:**

- [x] Add `GET /api/v1/admin/dashboard/summary`.
- [x] Return task counts, failed scene count, lead counts, enabled style count and API health summary.
- [x] Add API tests with seeded data.
- [x] Update Dashboard to call summary endpoint.
- [x] Keep fallback error panels for partial failures.
- [x] Run backend tests, OpenAPI drift check and admin validations.

**验收标准:**

- Dashboard 不依赖一次性加载完整任务和线索列表。
- 指标含义清晰，异常时能显示具体失败模块。

## 10. Task 7: 管理端登录、权限与审计基础

**状态:** 已完成

**任务级实施计划:** [260524-task-7-admin-auth-audit-implementation-plan.md](260524-task-7-admin-auth-audit-implementation-plan.md)

**目标:** 从本地固定 admin token 过渡到可追溯的管理员身份、角色权限和审计事件。

**Files:**

- Modify: `apps/api/app/db/models.py`
- Create: `apps/api/app/db/migrations/versions/<revision>_create_admin_auth_audit.py`
- Create: `apps/api/app/domains/admin/auth.py`
- Create: `apps/api/app/domains/admin/audit.py`
- Modify: `apps/api/app/core/security.py`
- Test: `apps/api/tests/api/test_admin_auth_routes.py`
- Test: `apps/api/tests/domains/test_admin_audit.py`
- Modify: `apps/admin-web/src/api/client.ts`
- Create: `apps/admin-web/src/views/login/index.vue`
- Modify: `apps/admin-web/src/router.ts`

**Steps:**

- [x] Create admin user/session/audit models with `tenant_id`.
- [x] Add local admin login endpoint for development.
- [x] Add role checks: read-only, customer-service, task-ops, config-admin, super-admin.
- [x] Record audit events for lead update, scene retry and style template update.
- [x] Add login page and route guard in admin web.
- [x] Preserve local token fallback only for local development if explicitly configured.
- [x] Run backend auth/audit tests and admin validations.

**验收标准:**

- 高风险操作能追溯到管理员。
- 不同角色只能执行被授权的操作。
- 审计记录包含默认租户上下文。

## 11. Task 8: 配置中心第一阶段

**状态:** 已完成

**任务级实施计划:** [260524-task-8-admin-config-center-implementation-plan.md](260524-task-8-admin-config-center-implementation-plan.md)

**目标:** 落地免费额度、渲染策略和运营开关配置，控制成本和前台体验。

**Files:**

- Create: `apps/api/app/domains/admin/config_schemas.py`
- Create: `apps/api/app/domains/admin/config_service.py`
- Modify: `apps/api/app/domains/admin/router.py`
- Test: `apps/api/tests/api/test_admin_config_routes.py`
- Create: `apps/admin-web/src/views/config/quota.vue`
- Create: `apps/admin-web/src/views/config/rendering.vue`
- Create: `apps/admin-web/src/views/config/feature-flags.vue`
- Modify: `apps/admin-web/src/router.ts`
- Modify: `apps/admin-web/src/app.vue`

**Steps:**

- [x] Add tenant-aware config storage with global defaults.
- [x] Add quota config GET/PATCH.
- [x] Add rendering strategy config GET/PATCH.
- [x] Add feature flags config GET/PATCH.
- [x] Add config pages with二次确认 for high-risk changes.
- [x] Write audit events for every config save.
- [x] Run backend and admin validations.

**验收标准:**

- 管理员能修改配置并看到保存反馈。
- 配置变更有审计记录。
- 单租户阶段配置归属默认租户。

## 12. Task 9: 外部接入配置中心

**状态:** 已完成

**任务级实施计划:** [260524-task-9-provider-config-center-implementation-plan.md](260524-task-9-provider-config-center-implementation-plan.md)

**目标:** 管理 AI 供应商和酷家乐接入模式，为真实供应商联调做准备。

**Files:**

- Modify: `apps/api/app/domains/admin/config_schemas.py`
- Modify: `apps/api/app/domains/admin/config_service.py`
- Modify: `apps/api/app/domains/admin/router.py`
- Test: `apps/api/tests/api/test_admin_provider_config_routes.py`
- Create: `apps/admin-web/src/views/config/ai-providers.vue`
- Create: `apps/admin-web/src/views/config/kujiale.vue`

**Steps:**

- [x] Add AI provider config list/update/test endpoints.
- [x] Add Kujiale config get/update/test endpoints.
- [x] Ensure secret fields only support reset and masked display.
- [x] Add provider pages with密钥状态、测试连接 and二次确认.
- [x] Add audit logs for mode switch and secret reset.
- [x] Run backend and admin validations.

**验收标准:**

- 不展示密钥明文。
- mock/real 切换需要二次确认。
- 测试连接结果可追溯。

## 13. Task 10: 本地验收与生产准备

**状态:** 已完成

**任务级实施计划:** [260525-task-10-local-acceptance-production-readiness-implementation-plan.md](260525-task-10-local-acceptance-production-readiness-implementation-plan.md)

**目标:** 让管理端可以进入本地验收和生产发布准备。

**Files:**

- Modify: `docs/runbooks/local-development.md`
- Create: `docs/runbooks/admin-web-local-acceptance-checklist.md`
- Modify: `docs/project-progress.md`

**Steps:**

- [x] Document environment variables for admin API target, admin auth, object storage and provider modes.
- [x] Add local acceptance checklist covering login, tasks, leads, users, templates, config and audit.
- [x] Verify admin web against local mode.
- [x] Run full validation:

  ```sh
  cd apps/api
  uv run pytest
  uv run ruff check .
  cd ../..
  npm run check:openapi-drift
  cd apps/admin-web
  npm run validate:ui
  npm run typecheck
  npm run lint
  npm run build
  git diff --check
  ```

**验收标准:**

- 管理端关键页面在本地配置下可访问。
- 小程序创建的任务和线索能在管理端闭环查看和处理。
- 发布前检查清单可直接交给人工验收。

## 14. 后续每轮交付说明模板

每个任务完成后最终说明必须包含:

- 完成了什么。
- 修改了哪些关键文件。
- 执行了哪些验证命令。
- 本实施计划中对应任务和步骤是否已更新。
- 是否存在遗留问题或下一步建议。

## 15. 当前推荐下一步

先执行 **Task 0: 收口当前管理端详情增强**。完成提交后，执行 **Task 1: 单租户上下文与多租户预留基线**，再进入 **Task 2: 线索详情与跟进后端 API**。
