# 工作流审核模块及产品导入后审批流程 — 整体技术设计方案与实施计划

- 日期：2026-12-02（二轮评审全部闭环，与主规格 100% 同源）
- 状态：实施完成（M0–M4 已完成，M3 契约同步已随各里程碑增量完成）；待 M2（PR #40）与 M4 一并合并后，按仓库规范将仍有效结论回写主规格并删除本计划
- 最高依据：[工作流审核模块设计](../specs/2026-12-01-workflow-approval-design.md)
- 交互原型：[产品上架工作流审核原型](../prototypes/2026-12-01-workflow-product-approval.html)
- UI 规范：[管理端 Web 全局设计规范](../specs/2026-06-28-admin-list-page-style-spec.md)

---

## 1. 设计目标与最终业务基线

本计划落地「通用轻量审批流引擎（`domains/workflow`）」与「产品导入/新建后的批次审批流程（`domains/material` + `apps/admin-web`）」，严格锁定以下 6 条业务规则：

1. **先草稿、后提审（R1）**：模板批量导入（Excel/ZIP）与手工新建产品统一先落草稿（`approval_status = "draft"`, `status = "discontinued"`）；导入 0 行成功时不生成导入批次记录。
2. **已上架产品禁止供应商编辑（R2）**：`approval_status == "approved"`（已上架/已下架）的产品对供应商完全只读（编辑、改图、改 SKU、删除均拦截返回 `409 PRODUCT_APPROVED_SUPPLIER_READONLY`）；已审产品如需延期/换图/修正，**首期显式由供应商联系运营方（`material:write`）代为维护并直接生效**（记入审计日志），二期按需演进变更申请审批流。
3. **轻量串行审批 + 显式停用自动免审（R3）**：支持租户按角色自由配置 1~N 级串行或签审批；**仅当租户显式存在流程定义且 `enabled = false` 时**自动免审上架，若流程定义缺失则 Fail-Closed 拦截提交（`503 WORKFLOW_DEFINITION_MISSING`）。
4. **全员统一审批、允许内部自审、严禁供应商审批（R4）**：供应商与运营方新建/导入的产品均走同一套审批链；任何环境允许内部审核人自审，但保存配置、转交与审批执行三处均**强制排除供应商角色（`brand-party`、`design-supplier`）及绑定供应商主体的账号**。
5. **拆开「导入来源批次」与「提审批次」（R5）**：
   - 导入来源批次（`materials_import_batches`）只读不改写，仅用于草稿页签按来源筛选与一键打包提审；
   - 提审批次（`materials_approval_batches` + `workflow_instances`）仅在提交审核时生成且成单后不可变（单次上限 1000 款）；
   - 「产品管理」默认保留「已上架」产品列表不变，「待审核 / 已驳回」展示提审批次列表，「产品审核」全量按提审批次单行展示并支持部分审核通过（终态区分 `approved` 与 `partially_approved`）。
6. **终审过期自动单条驳回（R6）**：提审时包含已过期产品直接拦截；终审通过瞬间若批次内个别产品刚过期，自动将其单条驳回并写明原因，其余未过期产品正常上架。

---

## 2. 总体架构与文件变更清单

### 2.1 领域解耦原则

- **`domains/workflow`（纯通用引擎）**：仅通过 `biz_type`、`target_type`、`target_id`、`snapshot_json` 运转，**不含任何 `materials_*` 外键或物料专有列**，不冗余存储明细计数字段（列表统计按 `workflow_instance_items` 聚合查询）。
- **`domains/material`（物料批次与业务守卫）**：承载 `materials_import_batches`、`materials_approval_batches` 与 `materials_products`；通过 `MaterialProductBatchHandler` 响应 `on_items_rejected`、`on_batch_approved`、`on_batch_withdrawn` 三个同事务回调。
- **单一事实来源**：产品可用性以 `materials_products.status` + `approval_status`（带数据库 CHECK 约束）为准；单次批次明细结果以 `workflow_instance_items.item_status` 为准。

### 2.2 新增与改造文件清单

| 层级 | 文件路径 | 变更类型 | 核心职责 |
| --- | --- | --- | --- |
| 数据库迁移 | `apps/api/app/db/migrations/versions/<rev>_add_workflow_and_material_batches.py` | 新增 | 新建 **8 张表**（2 张物料批次表 + 6 张通用工作流表）、`materials_products` 增量列与 CHECK 约束、存量未删产品统一回填 `approved`、为已有 `project-ops` 租户覆盖补授 `material:product:review` |
| 后端 IAM | `apps/api/app/domains/identity/seed.py` | 改造 | 注册 `workflow:config:manage`、`material:product:review` |
| 后端 IAM | `apps/api/app/domains/identity/navigation.py` | 改造 | 新增 `/supply/materials/reviews`（产品审核）与 `/supply/settings/workflows`（审批流配置） |
| 后端工作流域 | `apps/api/app/domains/workflow/{models,schemas,errors,handlers,service,router,seed}.py` | 新增 | 通用 6 表模型、流程定义/执行服务、实例级行锁、在途监控与转交路由、租户默认流程种子 |
| 后端物料域 | `apps/api/app/domains/material/{models,schemas,errors,service,router,workflow_handler}.py` | 改造/新增 | 导入/提审 2 张批次表、导入/新建落草稿、真实路由全写入口守卫、SU/选品检索 `approved` 强制过滤、批次提审与回调 |
| 后端种子/测试 | `apps/api/app/domains/material/seed.py`、`seed_baoli_denghu_a4.py` 及约 15 处测试 fixture | 改造 | 写入 `status="active"` 时显式同步写入 `approval_status="approved"`，满足数据库 CHECK 约束 |
| 后端状态核查 | `apps/api/app/domains/brand_party/service.py`、`apps/api/app/domains/quantity/service.py` | 核查/改造 | 核查透出原始 `MaterialProduct.status` 处是否需过滤或补充 `approval_status` 口径 |
| 后端入口 | `apps/api/app/main.py` | 改造 | 挂载 `workflow_router`、注册 `MaterialProductBatchHandler`、`lifespan` 初始化默认审批流 |
| 共享契约 | `packages/api-client/openapi.json`、`packages/api-client/src/generated/*` | 脚本生成 | OpenAPI 导出与 TypeScript 类型重新生成 |
| 管理端壳层 | `apps/admin-web/src/router.ts`、`apps/admin-web/src/layouts/SupplyLayout.vue` | 改造 | 注册 2 个新路由与侧边栏入口（含待办徽标） |
| 管理端 API/Store | `src/api/workflow.ts`、`src/stores/workflow.ts`、`src/api/material.ts`、`src/stores/material.ts` | 新增/改造 | 封装审批流配置、在途转交、导入/提审批次、批次审核（含部分通过）接口 |
| 管理端页面 | `src/views/material/ProductList.vue`、`BatchDetailDrawer.vue`、`ProductReviewList.vue`、`BatchReviewDrawer.vue`、`src/views/tenant-admin/WorkflowConfig.vue` | 新增/改造 | 落地 3 个页面与 2 个右侧详情/审核抽屉 |

---

## 3. 产品导入后审批全链路时序设计

```mermaid
sequenceDiagram
    actor Sup as 供应商 / 运营录入人
    participant Mat as material 域
    participant Wf as workflow 域
    actor Ops1 as 第 1 级审核（如 project-ops）
    actor Ops2 as 第 2 级终审（如集采复审）

    Note over Sup,Mat: 1. 模板导入 → 创建只读导入来源批次并落草稿
    Sup->>Mat: POST /api/v1/supply/materials/products/import
    Mat->>Mat: 成功 >= 1 条时建 materials_import_batches（0 条成功不建空批）
    Mat->>Mat: 写入 products(approval_status="draft", status="discontinued", import_batch_id)
    Mat-->>Sup: 返回导入结果 + import_batch_id / import_batch_no

    Note over Sup,Wf: 2. 按批次提交审核（创建不可变提审批次）
    Sup->>Mat: POST /api/v1/supply/materials/approval-batches/submit (import_batch_id 或 product_ids)
    Mat->>Mat: 校验 <= 1000 款、均为 draft/rejected 且未过期、归属合法
    Mat->>Mat: 创建不可变 materials_approval_batches
    alt 审批流已启用 (enabled=true)
        Mat->>Wf: 同事务创建 WorkflowInstance + N条 WorkflowInstanceItem + 第1级 Task
        Mat->>Mat: 将 N 款产品置 approval_status="pending"（锁定编辑与删除）
    else 无启用审批流 (enabled=false)
        Mat->>Wf: 同事务创建已通过实例(status="approved", auto_approve 流水)
        Mat->>Mat: 将 N 款产品直接置 approval_status="approved", status="active" 上架
    end

    Note over Ops1,Wf: 3. 第 1 级审批（支持部分通过）
    Ops1->>Wf: POST /api/v1/workflows/tasks/{task1}/approve (rejected_items=[P3])
    Wf->>Wf: SELECT ... FOR UPDATE 锁 WorkflowInstance 行 + 校验权限与角色
    Wf->>Mat: 同事务回调 on_items_rejected([P3]) → P3 立刻置 rejected
    Wf->>Wf: 推进第 2 级 Task（仅含剩余 N-1 款待审明细）

    Note over Ops2,Mat: 4. 第 2 级终审通过（含过期自动单条驳回）
    Ops2->>Wf: POST /api/v1/workflows/tasks/{task2}/approve ()
    Wf->>Mat: 复检剩余 N-1 款有效期：过期品自动单条驳回，未过期品同事务置 approved + active
    Wf->>Wf: 实例终态记为 approved（全过）或 partially_approved（含驳回）
```

---

## 4. 数据库 Schema 与迁移回填要点

共新建 **8 张表**（均继承 `TenantScopedBase`），详细字段定义以主规格 [2026-12-01-workflow-approval-design.md](../specs/2026-12-01-workflow-approval-design.md) §5 为准：

1. **物料域（2 张新表 + `materials_products` 增量列）**：
   - `materials_import_batches`（只读导入来源：`batch_no`, `source_filename`, `source_party_id`, `imported_count`）
   - `materials_approval_batches`（不可变提审批次：`batch_no`, `title`, `source_kind`, `import_batch_id`, `source_party_id`, `workflow_instance_id`）
   - `materials_products` 新增 `approval_status`、`import_batch_id`、`latest_approval_batch_id`、`latest_reject_reason`，并加数据库 CHECK 约束：
     - `CheckConstraint("status <> 'active' OR approval_status = 'approved'", name="ck_products_active_must_approved")`
2. **工作流域（6 张通用表，无外键循环、无物料列、无冗余计数）**：
   - `workflow_definitions`、`workflow_definition_nodes`、`workflow_instances`、`workflow_instance_items`、`workflow_tasks`、`workflow_actions`
   - `workflow_instance_items` 部分唯一索引（同时声明 `postgresql_where` 与 `sqlite_where`）：
     - `uq_workflow_items_active_target (tenant_id, target_type, target_id) WHERE item_status = 'pending' AND deleted_at IS NULL`
3. **Alembic `upgrade()` 严格执行顺序（防止存量 `active` 行触发 CHECK 失败）**：
   - **Step 1（建表与加列）**：先建 8 张新表，并为 `materials_products` 添加 `approval_status`（`server_default='draft'`）、`import_batch_id`、`latest_approval_batch_id`、`latest_reject_reason` 列（**此时暂不加 CHECK 约束**）；
   - **Step 2（存量数据回填与覆盖补授权）**：
     - 存量产品回填：`UPDATE materials_products SET approval_status = 'approved'`（全部存量行，保留原 `active` 与 `discontinued`；软删行中含 `status='active'` 的记录，保持 `draft` 会违反 CHECK 约束）；
     - 已有角色覆盖补授权：对所有未删除且指向 `project-ops` 的 `TenantSystemRoleOverride` 自动补授 `material:product:review` 并递增对应成员 `permission_version`；
   - **Step 3（加 CHECK 约束与索引）**：数据回填完成后，再为 `materials_products` 添加 `ck_products_active_must_approved`（`status <> 'active' OR approval_status = 'approved'`）约束与全部索引。

---

## 5. 后端服务、并发锁与写入口守卫细节

### 5.1 `WorkflowExecutionService` 并发与锁顺序

- 所有修改在途实例状态的动作（`approve`、`reject`、`withdraw`、`reassign`）统一执行：
  1. 先查 `instance_id`，以 `select(WorkflowInstance).where(WorkflowInstance.id == instance_id, WorkflowInstance.tenant_id == tenant_id).with_for_update()` 锁定实例行；
  2. 再校验 `instance.status == "pending"` 与对应 `task.status == "pending"`，彻底消除「审批通过」与「发起人撤回」并发双成功；
  3. `POST /api/v1/workflows/tasks/batch-action` 批量操作多张任务时，先解析出对应的 `instance_id` 列表并**按 `instance_id` 升序排序**依次加锁，杜绝并发死锁。

### 5.2 `MaterialService` 全写入口统一守卫

- 新增辅助方法 `_assert_product_writable(product, subject)`：
  - `product.approval_status == "pending"` → 抛 `409 PRODUCT_UNDER_REVIEW`；
  - `product.approval_status == "approved"` 且当前主体为供应商（`self.owner_party_id is not None`） → 抛 `409 PRODUCT_APPROVED_SUPPLIER_READONLY`。
- 对齐真实路由的全部写入口：
  - `POST /api/v1/supply/materials/products`：忽略入参 `status`，强制 `status = "discontinued"`, `approval_status = "draft"`；
  - `POST /api/v1/supply/materials/products/import`：全部落 `draft` + `discontinued`；仅当 `created_count > 0` 时创建 `materials_import_batches`；
  - `PATCH /api/v1/supply/materials/products/{product_id}`：先走 `_assert_product_writable`；若 `product.approval_status != "approved"` 且入参试图设 `status == "active"`，抛 `409 PRODUCT_NOT_APPROVED`；运营方对 `approved` 产品可直接改属性及手动上下架（改 `active` 时校验 `valid_until` 未过期）；
  - `DELETE /api/v1/supply/materials/products/{product_id}`、`POST .../products/{product_id}/image`、顶层 `POST/PATCH/DELETE /api/v1/supply/materials/skus`（先反查所属 `MaterialProduct`）：统一走 `_assert_product_writable`；
  - `POST .../products/batch-category`、`POST .../products/batch-images`：遇 `pending` 或供应商名下 `approved` 产品时跳过并在 `failed` 明细中标注原因，不中断其余合规产品；
  - `GET /api/v1/su/materials`、`GET /api/v1/supply/materials` 以及 **`GET /api/v1/supply/materials/{sku_id}`（SKU 详情）**：均强制过滤 `MaterialProduct.approval_status == "approved"`，杜绝草稿/待审 SKU 泄漏；
  - 审批流配置保存与 `reassign` 转交共用目标角色强校验：排除供应商角色（`brand-party`、`design-supplier`），且校验角色具备 `material:product:review` 权限与在职成员 `>= 1`。

---

## 6. 管理端页面与组件拆分

1. **`src/views/material/ProductList.vue` + `BatchDetailDrawer.vue`**：
   - 5 个页签：`已上架`（默认） / `草稿` / `待审核` / `已驳回` / `已下架`；
   - `已上架` / `已下架`：保持现有产品表格与图片视图；供应商（`ownsCatalog`）对已审产品不渲染编辑与删除按钮，运营方保留编辑与上下架；
   - `草稿`：顶部展示含待提审草稿的模板导入批次快捷条（批次号、文件名、待提审数、`详情`抽屉、`整批提交审核`）；下方草稿产品表格支持按导入来源筛选、编辑/删除及勾选打包提交（最多 1000 款）；
   - `待审核` / `已驳回`：展示 6 列提审批次表格（`批次号`、`批次名称与来源`、`产品数量`、`节点进度/驳回摘要`、`时间`、`操作`），点击「详情」通过右侧抽屉查看/整改；其中 `已驳回` 页签仅展示仍存在至少 1 款 `approval_status == 'rejected' AND latest_approval_batch_id == batch.id` 产品的批次，全部重提或删除后自动退出该页签。
2. **`src/views/material/ProductReviewList.vue` + `BatchReviewDrawer.vue`**：
   - 顶部 Tab：`待我审核` / `我已审核` / `全部批次`；1 行 = 1 提审批次；
   - 抽屉支持批内产品搜索与逐条 `[✓ 通过 | ✕ 驳回]` 切换、驳回原因填写、底部动态主按钮（`整批通过` / `确认部分通过（通过 X 款，驳回 Y 款）`）与 `整批驳回`，终态徽章区分「全部通过」与「部分通过」。
3. **`src/views/tenant-admin/WorkflowConfig.vue`**：
   - 上半区：产品上架审批流启停开关（关闭时自动免审）、实时流程图预览条、1~N 级串行节点编排（仅可选具备 `material:product:review` 的角色，展示在职人数，0 人标红阻止保存）；
   - 下半区：管理员「在途批次监控与转交」列表（仅依赖 `workflow:config:manage`，无需额外授审核权限即可完成卡死转交）。

---

## 7. 分阶段实施计划（M0–M4）

| 阶段 | 任务范围 | 验收退出条件 |
| --- | --- | --- |
| **M0：数据层、回填与 IAM 基础** | 建 8 张新表与 `materials_products` 增量列/CHECK 约束；编写 Alembic 迁移（含未删存量产品全量回填 `approved` + `project-ops` 已有覆盖补授 `material:product:review`）；更新 `material/seed.py`、`seed_baoli_denghu_a4.py`、相关测试 fixture 及 `identity` 权限/导航 | ✅ 已完成（2026-12-02）：迁移 `261202_workflow_approval_m0` 本地 Postgres 升级/回滚/再升级通过；CHECK 约束生效；`ruff` 与全量后端 `pytest` 通过。M0 期间 `create_product`/`import_products` 仍写 `approved` + `active` 保持既有行为，M2 切换为草稿 |
| **M1：通用工作流引擎** | 完成 `domains/workflow` 全部模型、服务、处理器注册表与路由（定义配置、实例级行锁、多级流转、部分通过、整批驳回、撤回、在途监控与转交、无流程自动免审、默认流程种子） | ✅ 已完成（2026-12-02）：新增 `domains/workflow/{access,errors,handlers,schemas,service,router,seed}.py`，`main.py` 挂载路由并在 `lifespan` 补建默认流程，`create_tenant` 同步建默认 1 级「运营审核」流程。`tests/domains/workflow/test_workflow_engine.py` 与 `test_workflow_routes.py` 覆盖配置校验（供应商角色/无权限角色/0 人角色/供应商账号不计人数）、版本快照、Fail-Closed 503、停用免审、多级部分通过、`partially_approved`、终审阻断自动驳回、自审放行、供应商拦截、撤回与通过互斥、管理员转交、批量操作与查询；审核动作与工作台校验 `material` 模块开关（审批流配置、撤回不受限）；流程定义保存锁定义行防并发丢版本。实例行锁的并发互斥由本地 Postgres 手工脚本验证（审批持锁期间撤回阻塞、释放后返回 409），仓库暂无 Postgres 门控测试，未纳入自动化。OpenAPI 已导出并重新生成 `api-client`（原 M3 的契约同步随各里程碑增量完成）。`GET /tasks` 的 `source_kind`/`source_party_id` 筛选依赖物料批次表，顺延至 M2 实现 |
| **M2：物料域全链路接入** | 改造 `create_product`/`import_products` 落草稿与导入批次；接入真实路由全写入口守卫；强制过滤 SU/选品检索 `approved`；实现导入批次查询、提审批次查询/提审接口及 `MaterialProductBatchHandler`（含终审过期自动单条驳回）；核查 `brand_party`/`quantity` 状态展示 | ✅ 已完成（2026-12-03）：新建/导入落 `draft` + `discontinued`，导入至少 1 行成功才建导入来源批次；新增 `material/{approval,workflow_handler}.py` 与导入批次、提审批次、批次提交 3 个接口；全写入口守卫（含批量设类目/传图跳过并返回 `error_code`）；选品、SU 检索与 SKU 详情强制 `approved`；`MaterialProductBatchHandler` 同事务回写产品状态并实现终审过期/已删自动单条驳回。工作流引擎新增可选处理器钩子：`target_filter`（`GET /tasks` 的 `source_kind`/`source_party_id` 筛选）、`enrich_items`（明细实时图片地址，快照不存签名 URL）、`can_view`（同一供应商其他账号可查看本供应商批次详情）。`projects`/`quantity` 已按 `status == 'active'` 过滤，CHECK 约束保证其等价于已审核，无需改动；`brand_party` 分析只统计已被项目选用的产品，不受草稿影响。`tests/domains/material/test_material_approval_flow.py` 覆盖全链路与异常码；全量后端 `pytest`、`ruff`、契约漂移、`typecheck:admin` 通过，`api-client` 递增至 0.49.0 |
| **M3：OpenAPI 与契约同步** | 导出 `openapi.json`，生成 `packages/api-client` 类型并运行漂移与类型检查 | `npm run check:openapi-drift`、`api-client` 与 `shared-contracts` typecheck 全绿 |
| **M4：管理端落地与联调验收** | 落地路由、侧边栏、`api/workflow.ts`、`stores/workflow.ts` 及 3 页面 + 2 抽屉；补齐 Vitest 组件单测并完成本地端到端联调 | ✅ 已完成（2026-12-04）：新增路由 `/supply/materials/reviews`（产品审核）与 `/supply/settings/workflows`（审批流配置）及侧边栏入口，「产品审核」带待我审核徽标（审批、提审、撤回后主动刷新，不轮询）；新增 `api/workflow.ts`、`stores/workflow.ts`，`ApiClientError` 增加 `code`/`detail` 以识别 `TASK_ALREADY_HANDLED`、提审失败产品明细与 `WORKFLOW_DEFINITION_MISSING`。`ProductList.vue` 改为 5 页签（已上架/草稿/待审核/已驳回/已下架），草稿页签含导入批次快捷条、按导入来源筛选与勾选打包提审（≤1000 款），待审核/已驳回页签由 `ApprovalBatchPanel.vue` 展示 6 列批次表并支持撤回整批、整批重提；`BatchDetailDrawer.vue` 支持查看进度、修改并勾选重提被驳回产品；供应商对已审核产品、所有人对审核中产品隐藏编辑/删除，编辑弹窗仅对已审核产品开放上下架；导入时上报 `source_filename` 并在结果页给出导入批次号与「去草稿提交审核」。`ProductReviewList.vue` + `BatchReviewDrawer.vue`（760px）实现三页签工作台、批量整批通过/驳回（失败明细回显）、逐条通过/驳回与动态主按钮；`WorkflowConfig.vue` 实现启停、流程预览、1~10 级节点编排（仅可选审核角色、0 人禁选并阻止保存）与在途批次转交。`typecheck:admin`、`lint:admin`、`validate:ui`、admin 全量 `test`（49 文件 / 276 用例）通过；本地端到端走通草稿提审 → 部分通过 → 驳回修改重提 → 撤回 → 审批流保存 |

---

## 8. 质量验证命令清单

```sh
# 后端迁移、代码规范与全量测试
cd apps/api && uv run alembic upgrade head
cd apps/api && uv run ruff check app tests
cd apps/api && uv run pytest -n 4 --dist=worksteal

# OpenAPI 与契约生成校验
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
npm --workspace packages/shared-contracts run typecheck
npm run check:openapi-drift

# 管理端前端类型、规范、UI 校验与单测
npm run typecheck:admin
npm run lint:admin
npm --workspace apps/admin-web run validate:ui
npm --workspace apps/admin-web run test
```
