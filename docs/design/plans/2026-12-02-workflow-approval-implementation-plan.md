# 工作流审核模块及产品导入后审批流程 — 整体技术设计方案与实施计划

- 日期：2026-12-02
- 状态：设计完成，待评审确认后启动 M0–M4 实施
- 依据规格：[工作流审核模块设计](../specs/2026-12-01-workflow-approval-design.md)
- 交互原型：[产品上架工作流审核原型](../prototypes/2026-12-01-workflow-product-approval.html)（结构已评审确认）
- UI 规范：[管理端 Web 全局设计规范](../specs/2026-06-28-admin-list-page-style-spec.md)

---

## 1. 设计目标与业务基线

本方案完整落地「通用轻量审批流引擎（`domains/workflow`）」与「产品导入/新建/编辑后的全链路批次审批流程（`domains/material` + `apps/admin-web`）」，严格锁定以下 5 条已确认业务规则：

1. **先草稿、后提审（R1）**：模板批量导入（Excel/ZIP）与手工新建产品统一先落为草稿（`approval_status = "draft"`, `status = "discontinued"`），核对无误后再按批次提交审核。
2. **方案 A 编辑重审（R2）**：已上架/已下架产品允许编辑（改基础信息、主图、SKU、价格、有效期等），保存时同事务自动转为草稿并暂时下架，归入待提交草稿批次，重新审核通过后恢复上架；不影响同批次其他已上架产品及历史算量单。
3. **轻量串行角色审批（R3）**：首期支持租户按角色自由配置 1~N 级串行审批（同级或签，该角色下任一有效成员通过即流转），兼容系统角色（如 `project-ops`）与租户自定义角色；不做条件路由、并行会签。
4. **全员统一审批链（R4）**：产品供应商与运营方/内部人员新建、导入、编辑产品均走同一套草稿 → 批次提审 → 审批上架流程；通过 `allow_self_approval` 开关兼顾防自审与小团队防卡死。
5. **纯批次提交、部分审核通过与不打断默认列表（R5）**：
   - 「产品管理」默认页签仍展示**已上架产品明细列表**不变；
   - 「草稿」「待审核」「已驳回」页签以**批次列表表格**展示（含批次号、来源、产品数量等），点击「详情」通过右侧抽屉查看/编辑明细或审批进度；
   - 「产品审核」全量按批次单行展示，支持**整批通过、整批驳回、以及抽屉内逐条 `[✓ 通过 | ✕ 驳回]` 部分审核通过**（通过部分流转下一级或上架，驳回部分立即退回整改）。

---

## 2. 总体架构与代码目录规划

### 2.1 分层架构与域边界

```mermaid
flowchart TB
    subgraph AdminWeb["管理端 Web (apps/admin-web)"]
        P1["ProductList.vue<br/>默认已上架列表 + 草稿/待审/驳回批次列表 + BatchDetailDrawer"]
        P2["ProductReviewList.vue<br/>批次审核工作台 + BatchReviewDrawer(部分通过)"]
        P3["WorkflowConfig.vue<br/>1~N 级串行审批流配置"]
    end

    subgraph API["FastAPI 后端 (apps/api/app)"]
        IAM["domains/identity<br/>权限码 · 角色成员 · 导航 · 默认流程种子"]
        WF["domains/workflow（新增）<br/>definitions · instances · items · tasks · actions<br/>行锁防重 · 防自审 · 角色鉴权 · 转交"]
        MAT["domains/material（改造）<br/>approval_batches · product_import 落草稿批<br/>方案 A 编辑守卫 · MaterialProductBatchHandler"]
        DOWN["下游全链路（零改造）<br/>domains/projects · domains/quantity · SU 插件检索"]
    end

    P1 --> MAT
    P1 --> WF
    P2 --> WF
    P3 --> WF
    MAT -->|"按批次发起/撤回审批"| WF
    WF -->|"同事务终态/部分驳回回调"| MAT
    WF -->|"角色与成员校验"| IAM
    MAT -->|"仍以 status='active' + valid_until 过滤"| DOWN
```

### 2.2 新增与改造文件清单

| 层级 | 文件路径 | 变更类型 | 职责 |
| --- | --- | --- | --- |
| 数据库迁移 | `apps/api/app/db/migrations/versions/<rev>_add_workflow_and_material_approval_batches.py` | 新增 | 新建 6 张审批/批次表、`materials_products` 增量列、部分唯一索引及存量回填 |
| 后端 IAM | `apps/api/app/domains/identity/seed.py` | 改造 | 注册 `workflow:config:manage`、`material:product:review` 及租户默认 1 级 `project-ops` 审批流种子 |
| 后端 IAM | `apps/api/app/domains/identity/navigation.py` | 改造 | 新增 `/supply/materials/reviews`（产品审核）与 `/supply/settings/workflows`（审批流配置）菜单键 |
| 后端工作流域 | `apps/api/app/domains/workflow/{models,schemas,errors,handlers,service,router,seed}.py` | 新增 | 完整工作流审批引擎、处理器注册表与 REST 路由 |
| 后端物料域 | `apps/api/app/domains/material/{models,schemas,errors,service,router,workflow_handler}.py` | 改造/新增 | 提审批次管理、导入/新建落草稿批、方案 A 全写入口守卫、批次提审与终态回调 |
| 后端入口 | `apps/api/app/main.py` | 改造 | 挂载 `workflow_router`、注册 `MaterialProductBatchHandler`、在 `lifespan` 初始化默认审批流 |
| 共享契约 | `packages/api-client/openapi.json`、`packages/api-client/src/generated/*` | 脚本生成 | OpenAPI 导出与 TypeScript 类型同步（禁止手工修改） |
| 管理端路由/壳层 | `apps/admin-web/src/router.ts`、`apps/admin-web/src/layouts/SupplyLayout.vue` | 改造 | 注册 2 个新路由与侧边栏入口（含待办计数徽标） |
| 管理端 API/Store | `apps/admin-web/src/api/workflow.ts`、`src/stores/workflow.ts`、`src/api/material.ts`、`src/stores/material.ts` | 新增/改造 | 封装审批流配置、批次提审、审核待办与部分通过接口 |
| 管理端页面 | `src/views/material/ProductList.vue`、`BatchDetailDrawer.vue`、`ProductReviewList.vue`、`BatchReviewDrawer.vue`、`src/views/tenant-admin/WorkflowConfig.vue` | 新增/改造 | 落地 3 个核心页面与 2 个右侧详情/审核抽屉 |

---

## 3. 产品导入后审批全链路时序设计

### 3.1 完整端到端时序

```mermaid
sequenceDiagram
    actor Sup as 供应商 / 运营录入人
    participant Mat as material 域
    participant Wf as workflow 域
    actor Ops1 as 第 1 级审核（如 project-ops）
    actor Ops2 as 第 2 级终审（如集采复审）

    Note over Sup,Mat: 1. 模板导入 / 新建 → 自动归入草稿批次
    Sup->>Mat: POST /materials/products/import (Excel/ZIP)
    Mat->>Mat: 新建 materials_approval_batches(source_kind="import")
    Mat->>Mat: 批量写入 products(approval_status="draft", status="discontinued", batch_id=...)
    Mat-->>Sup: 返回导入结果 + batch_no（可在「草稿」批次列表点击详情核对/补图）

    Note over Sup,Wf: 2. 按批次一次性提交审核
    Sup->>Mat: POST /materials/approval-batches/submit (batch_id)
    Mat->>Mat: 校验批次内草稿均未过期、必填齐全、归属合法
    Mat->>Wf: 同事务创建 WorkflowInstance(vN) + N条 InstanceItem + 第1级 Task
    Mat->>Mat: 同事务将 N 款产品置 approval_status="pending"（锁定编辑）
    Mat-->>Sup: 批次进入「待审核」页签，下游项目/算量/SU 仍不可见

    Note over Ops1,Wf: 3. 第 1 级审核（支持整批通过或部分通过）
    Ops1->>Wf: POST /workflows/tasks/{task1}/approve (rejected_items=[P3])
    Wf->>Wf: SELECT ... FOR UPDATE 锁 Task + 校验权限/角色/防自审
    Wf->>Mat: 回调 on_items_rejected([P3]) → P3 立刻置 approval_status="rejected"
    Wf->>Wf: 创建第 2 级 Task（仅含剩余 N-1 款待审明细）
    Wf-->>Ops1: 1 款退回整改，N-1 款流转第 2 级

    Note over Ops2,Mat: 4. 第 2 级终审通过 → 自动上架
    Ops2->>Wf: POST /workflows/tasks/{task2}/approve ()
    Wf->>Mat: 校验剩余 N-1 款未过期，同事务回调 on_batch_approved
    Mat->>Mat: N-1 款产品置 approval_status="approved", status="active"
    Mat-->>Ops2: 上架完成，立即进入「已上架」列表及下游全链路
```

### 3.2 关键流转规则补充

1. **草稿批次的归集规则**：
   - **模板导入**：每次确认导入（`import_products`）自动创建 1 条独立 `materials_approval_batches` 记录（`source_kind = "import"`，自动生成可读编号如 `BATCH-20261202-001`，保留原始导入文件名），本次导入的 1~1000 条产品全部绑定该 `batch_id`。
   - **手工新建 / 方案 A 编辑重审**：当用户手工新建单条产品，或编辑已上架产品触发方案 A 暂下架时，系统自动查找该主体（同 `tenant_id` + 同 `source_party_id`）当前是否已有尚未提交的 `source_kind = "manual"` 草稿批次；若有则自动归入（避免建 5 个产品产生 5 个零散草稿批），若无则自动新建 1 条手工草稿批次。
   - **已驳回产品整改重提**：部分通过的批次中，已上架产品留在「已上架」列表，被驳回的 M 款产品出现在「已驳回（批次）」页签；供应商在抽屉中编辑整改后点击「重新提交」，系统为这 M 款产品创建 1 条新批次（`source_kind = "resubmit"`）发起新一轮审批，不影响原批次历史审计记录。
2. **撤回整批**：
   - 仅 `applicant_id`（或持 `workflow:config:manage` 的企业管理员）可对 `status = "pending"` 的批次调用撤回；
   - 撤回仅将当前仍为 `pending` 的明细与对应产品恢复为 `draft`，此前节点已单独驳回的产品保持 `rejected` 不变。

---

## 4. 数据库 Schema 与 Alembic 迁移回填设计

所有新表均继承 `TenantScopedBase`（`id`, `tenant_id`, `created_at`, `updated_at`, `created_by`, `updated_by`, `deleted_at`）。

### 4.1 物料域增量结构

#### 新增表：`materials_approval_batches`（产品提审批次元数据表）

| 字段名 | 类型 | 约束 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `batch_no` | `String(64)` | `NOT NULL` | 租户内唯一可读批次号（如 `BATCH-20261202-001`） |
| `title` | `String(255)` | `NOT NULL` | 批次名称（模板导入默认取文件名或“XX供应商 模板导入批次”，手工默认“XX 手工维护批次”） |
| `source_kind` | `String(16)` | `NOT NULL` | `import` / `manual` / `resubmit` |
| `source_filename` | `String(255)` | `NULL` | 模板导入原始文件名 |
| `source_party_id` | `String(36)` | `NULL`, FK → `brand_parties.id` | 归属产品供应商 ID（运营自建为空） |

约束与索引：
- `uq_material_batches_tenant_no (tenant_id, batch_no) WHERE deleted_at IS NULL`
- `ix_material_batches_tenant_party (tenant_id, source_party_id, created_at)`

#### 改造表：`materials_products` 新增列

| 字段名 | 类型 | 约束 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `approval_status` | `String(16)` | `NOT NULL`, server_default `'draft'` | `draft` / `pending` / `approved` / `rejected` |
| `batch_id` | `String(36)` | `NULL`, FK → `materials_approval_batches.id` | 当前所属提审批次 ID（存量历史数据可空） |
| `latest_workflow_instance_id` | `String(36)` | `NULL`, FK → `workflow_instances.id` | 最近一次审批实例 ID |
| `latest_reject_reason` | `Text` | `NULL` | 末次驳回原因冗余，供草稿/驳回抽屉直显 |

索引：
- `ix_products_tenant_approval (tenant_id, approval_status)`
- `ix_products_tenant_batch (tenant_id, batch_id)`

### 4.2 工作流域 6 张核心表

沿用主规格 [2026-12-01-workflow-approval-design.md](../specs/2026-12-01-workflow-approval-design.md) §5.2–§5.7，完整落库：
1. `workflow_definitions`（部分唯一索引 `(tenant_id, biz_type) WHERE deleted_at IS NULL`）
2. `workflow_definition_nodes`（唯一索引 `(definition_id, step_order) WHERE deleted_at IS NULL`，`CheckConstraint("step_order >= 1")`）
3. `workflow_instances`（`target_type = 'material_product_batch'`、`target_id = batch_id`、`batch_no`、`source_kind`、`item_count`、`pending_item_count`、`approved_item_count`、`rejected_item_count`、`payload_snapshot_json`）
4. `workflow_instance_items`（**部分唯一索引** `uq_wf_items_active_product (tenant_id, product_id) WHERE item_status = 'pending' AND deleted_at IS NULL`，同时兼容 PostgreSQL 与 SQLite，防止同一产品并发进入两张在途批次单）
5. `workflow_tasks`（索引 `(tenant_id, assignee_role_id, status, created_at)` 与 `(tenant_id, handled_by, handled_at)`）
6. `workflow_actions`（不可变审计时间轴，记录 `submit`/`resubmit`/`approve`/`reject`/`withdraw`/`reassign`）

### 4.3 存量迁移与回滚策略

- **存量数据回填**（写在 Alembic `upgrade()` 内）：
  - `UPDATE materials_products SET approval_status = 'approved' WHERE status = 'active' AND deleted_at IS NULL`
  - `UPDATE materials_products SET approval_status = 'draft' WHERE status != 'active' OR deleted_at IS NOT NULL`
- **默认审批流初始化**：在 `seed_workflow_defaults(db)` 中为所有存量租户及新建租户幂等创建 `biz_type = "material_product_listing"` 的 v1 默认流程（1 级节点：`运营审核`，绑定 `project-ops` 角色，`enabled = True`，`allow_self_approval = False`）。
- **回滚风险与对策**：`downgrade()` 先删新增索引与列再删 6 张新表；生产发布前先备份库，因新增列与新表均为向后兼容增量，不会破坏既有 `active` 产品的下游消费。

---

## 5. 后端领域服务与核心守卫实现

### 5.1 `domains/workflow` 引擎核心逻辑

- **`WorkflowDefinitionService`**：
  - `get_definition(tenant_id, biz_type)`：返回当前激活配置、在途批次计数、以及本租户可选角色清单（通过联查 `TenantMembership` + `TenantMembershipRole` 实时计算每个角色的在职启用成员数 `member_count`）。
  - `update_definition(tenant_id, biz_type, payload, subject)`：
    - 校验 `nodes` 非空且每个节点名称非空；
    - 校验每个 `approver_role_id` 属于本租户可用角色（`tenant_id IS NULL` 的租户级系统角色或 `tenant_id == current` 的自定义角色）且 `member_count >= 1`，若为 0 人返回 `400 WORKFLOW_ROLE_HAS_NO_MEMBERS`；
    - 软删旧节点行、写入新节点行并将 `definition.version += 1`；已在途实例依赖 `payload_snapshot_json.nodes` 继续走旧版。
- **`WorkflowExecutionService`**：
  - `start_batch_instance(...)`：被业务域在同事务内调用，创建实例、明细与第 1 级 `workflow_tasks`，写入 `submit`/`resubmit` 审计流水。
  - `approve_task(tenant_id, task_id, comment, rejected_items, subject)`：
    1. 使用 `select(WorkflowTask).where(...).with_for_update()` 加行锁（SQLite 单测自动降级），校验 `task.status == "pending"`，否则抛 `409 TASK_ALREADY_HANDLED`；
    2. 校验权限 `material:product:review` 与当前成员有效角色包含 `task.assignee_role_id`，否则抛 `403 TASK_ROLE_FORBIDDEN`；
    3. 防自审校验：若 `not definition.allow_self_approval and instance.applicant_id == subject.identity_user_id`，抛 `403 SELF_APPROVAL_NOT_ALLOWED`；
    4. 若传了 `rejected_items`：校验每条 `product_id` 均属于当前批次且 `item_status == "pending"`、每条 `reason` 非空；若剩余待审数为 0 抛 `400 ALL_ITEMS_REJECTED_USE_REJECT`；
    5. 立刻更新被驳回明细并调用 `handler.on_items_rejected(...)` 将对应产品置 `rejected`；
    6. 判断是否还有下一节点：
       - 有下一节点 → 推进 `instance.current_step_order`、更新计数、新建下一节点 `WorkflowTask`；
       - 为终审节点 → 调用 `handler.on_batch_approved(remaining_product_ids)`（内部再次校验未过期），将剩余明细置 `approved`、实例置 `approved`；
    7. 写入 `workflow_actions`，统一随外层事务 commit。
  - `reject_task(...)` / `withdraw_instance(...)` / `reassign_task(...)` 同理采用行锁 + 同事务回调。

### 5.2 `domains/material` 改造与方案 A 全入口守卫

1. **创建与导入改为默认草稿**：
   - `MaterialService.create_product`：写入 `status = "discontinued"`, `approval_status = "draft"`, 绑定手工草稿批次 `batch_id`；
   - `MaterialService.import_products`：创建 1 条 `materials_approval_batches(source_kind="import")`，所有导入产品统一写入 `status = "discontinued"`, `approval_status = "draft"`, `batch_id = batch.id`，并在 `ProductImportResponse` 中透出 `batch_id` 与 `batch_no`。
2. **统一方案 A 写守卫 `_guard_product_mutation(product, *, allow_reset_approved=True)`**：
   - 若 `product.approval_status == "pending"`：抛出 `409 PRODUCT_UNDER_REVIEW`（“产品正在审核中，请先撤回整批申请后再修改”）；
   - 若 `product.approval_status == "approved"`：
     - 若不允许自动重置（如批量改类目/批量补图未显式传 `allow_reset_approved=True`），跳过该产品并在结果中返回明确原因；
     - 否则自动置 `product.approval_status = "draft"`、`product.status = "discontinued"`，并归入当前主体的手工草稿批次 `batch_id`。
   - 接入该守卫的全部写入口：`update_product`、`upload/delete primary_image`、`create/update/delete sku`、`price_list_item` 更新、`batch_update_category`、`batch_upload_images`。
3. **手动上下架限制**：
   - 仅 `approval_status == "approved"` 的产品允许在 `active` 与 `discontinued` 间切换；上架时复用 `is_product_expired` 校验未过期；`draft`/`pending`/`rejected` 调用上下架返回 `409 PRODUCT_NOT_APPROVED`。

---

## 6. 权限、导航与 API 契约汇总

### 6.1 权限与导航增量

- **`identity/seed.py`**：
  - 新增 `("workflow:config:manage", "tenant", "审批流配置", "system", "系统设置", 60)` → 默认授予 `tenant-admin`；
  - 新增 `("material:product:review", "tenant", "产品审核", "material", "物料中心", 50)` → 默认授予 `project-ops`。
- **`identity/navigation.py` & `SupplyLayout.vue`**：
  - `group:material` 下新增 `item:/supply/materials/reviews`（`产品审核`，`permission="material:product:review"`，`module="material"`，展示实时待我审核徽标计数）；
  - `group:system` 下新增 `item:/supply/settings/workflows`（`审批流配置`，`permission="workflow:config:manage"`）。

### 6.2 核心 API 与错误码

完整接口清单见主规格 [2026-12-01-workflow-approval-design.md](../specs/2026-12-01-workflow-approval-design.md) §7，核心接口汇总：

- **审批流配置**：`GET/PUT /api/v1/workflows/definitions/{biz_type}`
- **产品批次查询与提审**：`GET /api/v1/materials/approval-batches`、`POST /api/v1/materials/approval-batches/submit`、`POST /api/v1/workflows/instances/{instance_id}/withdraw`
- **审核工作台**：`GET /api/v1/workflows/tasks`、`GET /api/v1/workflows/instances/{instance_id}`、`POST /api/v1/workflows/tasks/{task_id}/approve`（支持 `rejected_items`）、`POST /api/v1/workflows/tasks/{task_id}/reject`、`POST /api/v1/workflows/tasks/batch-action`、`POST /api/v1/workflows/tasks/{task_id}/reassign`

标准业务错误码：
- `400 WORKFLOW_ROLE_HAS_NO_MEMBERS` / `400 WORKFLOW_NODES_REQUIRED` / `400 PRODUCT_EXPIRED_CANNOT_SUBMIT` / `400 REJECT_REASON_REQUIRED` / `400 ALL_ITEMS_REJECTED_USE_REJECT`
- `403 SELF_APPROVAL_NOT_ALLOWED` / `403 TASK_ROLE_FORBIDDEN` / `403 BATCH_SCOPE_DENIED`
- `409 PRODUCT_UNDER_REVIEW` / `409 PRODUCT_NOT_APPROVED` / `409 TASK_ALREADY_HANDLED` / `409 PRODUCT_ALREADY_IN_REVIEW`

---

## 7. 管理端 Web（`apps/admin-web`）前端设计

严格遵循 [管理端 Web 全局设计规范](../specs/2026-06-28-admin-list-page-style-spec.md)，所有颜色/间距/圆角复用 `styles.css` Token，列表页遵循 `.ops-page` + `.content-panel.filter-panel` + `.content-panel` 骨架：

1. **API 与 Store 层**：
   - 新增 `src/api/workflow.ts` 与 `src/stores/workflow.ts`（管理待我审核角标计数 `pendingCount`、任务列表与筛选、审批流定义）；
   - 扩展 `src/api/material.ts` 与 `src/stores/material.ts`（新增 `fetchApprovalBatches`、`submitApprovalBatch` 及产品列表 5 页签状态持久化）。
2. **产品管理页（`src/views/material/ProductList.vue` + `BatchDetailDrawer.vue`）**：
   - 顶部 `.status-tabs` 固定 5 页签：`已上架`（默认） / `草稿（批次）` / `待审核（批次）` / `已驳回（批次）` / `已下架`；
   - `已上架` / `已下架` 沿用现有产品表格与图片视图；编辑已上架产品时弹窗顶部展示方案 A 警告 `<el-alert type="warning">`，保存前明确提示转草稿下架；
   - `草稿（批次）` / `待审核（批次）` / `已驳回（批次）` 渲染 6 列标准批次表格（`批次号`、`批次名称与来源`、`产品数量`、`状态/审批进度/驳回摘要`、`时间`、`操作`）；
   - 点击「详情」打开右侧抽屉（`760px`）：草稿/驳回批次打开 `BatchDetailDrawer.vue`（支持搜索、编辑、移除、底部直接提交审核）；待审核批次复用 `BatchReviewDrawer.vue` 只读模式展示步骤条与时间轴。
3. **产品审核页（`src/views/material/ProductReviewList.vue` + `BatchReviewDrawer.vue`）**：
   - 顶部 `.status-tabs`：`待我审核` / `我已审核` / `全部批次`；
   - 表格 1 行 = 1 批次，支持多选批量整批通过/驳回；
   - `BatchReviewDrawer.vue`（`760px`）顶部展示步骤条，中部展示批次产品明细与逐条 `[✓ 通过 | ✕ 驳回]` 分段开关及驳回原因输入框，底部动态切换「整批通过（全部 N 款）」或「确认部分通过（通过 X 款，驳回 Y 款）」与「整批驳回」。
4. **审批流配置页（`src/views/tenant-admin/WorkflowConfig.vue`）**：
   - 顶部流程版本与在途批次数说明 + 启用/允许自审双开关 + 实时流程图预览条 + 1~N 级串行节点编排（上移/下移/删除/新增、角色下拉显示在职人数、0 人标红提示）。

---

## 8. 分阶段实施计划（M0–M4）

| 阶段 | 目标与交付物 | 验收退出条件 |
| --- | --- | --- |
| **M0：数据层与 IAM 基础** | 新增 6 张表与 `materials_products` 增量列的 SQLAlchemy models、Alembic 迁移与存量回填脚本；`identity` 权限码、导航项与租户默认审批流种子 | `uv run alembic upgrade head` 成功；存量 `active` 产品回填为 `approved`；`ruff` 与 `identity` 单测通过 |
| **M1：工作流审批引擎** | 完成 `domains/workflow` 全部 service/router/schemas/errors 与 `WorkflowTargetHandler` 机制 | 覆盖配置版本化、0 人角色拦截、多级串行流转、部分通过、整批驳回、撤回、转交、防自审、并发锁的 pytest 全部通过 |
| **M2：物料域全链路接入** | 改造 `create_product`/`import_products` 落草稿批次；接入方案 A 全写入口守卫；实现批次查询/提审接口与 `MaterialProductBatchHandler` 回调 | 端到端 API 测试覆盖供应商/运营导入→提审→部分通过→终审上架→方案 A 编辑重审→下游项目/算量/SU 仅见 `active` 产品；`pytest` 与 `ruff` 全绿 |
| **M3：OpenAPI 与契约同步** | 导出 `openapi.json`，重新生成 `packages/api-client`，运行漂移检查与类型检查 | `npm run check:openapi-drift` 与 `packages/api-client` / `shared-contracts` typecheck 全部通过 |
| **M4：管理端页面与联调验收** | 落地 `ProductList.vue` 5 页签与 `BatchDetailDrawer`、`ProductReviewList.vue` 与 `BatchReviewDrawer`、`WorkflowConfig.vue`、侧边栏与路由 | `npm run typecheck:admin`、`lint:admin`、`validate:ui`、Vitest 单测及本地端到端联调验收全部通过 |

---

## 9. 质量验证矩阵

- **后端自动化验证**：
  - `cd apps/api && uv run alembic upgrade head`
  - `cd apps/api && uv run ruff check app tests`
  - `cd apps/api && uv run pytest -n 4 --dist=worksteal`（重点新增 `tests/test_workflow_engine.py` 与 `tests/test_material_approval_flow.py`）
- **API 契约验证**：
  - `cd apps/api && uv run python scripts/export_openapi.py`
  - `npm --workspace packages/api-client run generate && npm --workspace packages/api-client run typecheck`
  - `npm run check:openapi-drift`
- **管理端前端验证**：
  - `npm run typecheck:admin`
  - `npm run lint:admin`
  - `npm --workspace apps/admin-web run validate:ui`
  - `npm --workspace apps/admin-web run test`
- **上线与运维核查**：
  - 生产发版严格先执行 Alembic 迁移回填，再滚动启动 API（`lifespan` 自动为存量租户幂等初始化默认 1 级审批流）；
  - 确认现有线上项目与算量单中已上架产品不受影响。
