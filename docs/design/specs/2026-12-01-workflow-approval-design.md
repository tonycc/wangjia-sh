# 工作流审核模块设计（产品上架审批）

- 日期：2026-12-01（2026-12-02 依据设计评审完成结构修订）
- 状态：第 1~9 章已实施（M0–M4 于 2026-12-04 全部合入 main；实施计划已完成并删除，有效结论已回写本文）；第 10 章「供应商独立审批流程与节点指定审批人」为增量设计，已实施（后端、契约与管理端均已合入），待回写主章节
- 适用范围：后端 `apps/api/app/domains/workflow/`、`apps/api/app/domains/material/`、`apps/api/app/domains/identity/`，以及管理端 `apps/admin-web/`
- 关联文档：
  - [供应链能力扩展设计](2026-06-05-supply-chain-extension-design.md)
  - [管理端 Web 全局设计规范](2026-06-28-admin-list-page-style-spec.md)
  - [产品上架工作流审核原型](../prototypes/2026-12-01-workflow-product-approval.html)

---

## 1. 背景与设计目标

当前系统已具备多租户 IAM 角色体系、供应商主体（`brand_parties`）以及物料产品库（单条创建与 Excel/ZIP 模板批量导入），但产品新建或导入后即直接以 `status = "active"` 进入全链路（项目选品、智能算量、SketchUp 插件检索），缺少运营方的准入审核闸门。

本设计引入独立、通用、轻量的**工作流审核模块（`domains/workflow`）**，首期支撑**产品上架批次审批**场景，并保持 `workflow` 域与业务域的严格解耦，以便后续低成本扩展至供应商入驻、价目表、算量单等业务审批。

### 核心目标

1. **审核准入闭环**：新建与模板导入的产品先落草稿，经租户配置的审批链通过后方可上架并进入下游全链路。
2. **保护线上已上架产品**：已审核通过的产品禁止供应商单方面编辑或下架，避免在售商品从选品、算量与 SU 检索中意外消失；运营方（`material:write`）可维护已审产品及手动上下架。
3. **导入来源与提审批次解耦**：模板导入批次仅作为只读来源属性便于筛选与一键打包，审批批次仅在提交审核时生成且成单后不可变。
4. **轻量可配置与高效批审**：支持 1~N 级按角色串行或签审批、无审批流自动免审、按批次提交与审核，以及批次内部分产品审核通过。

---

## 2. 已确认的业务规则基线

| 编号 | 规则项 | 定稿口径 |
| --- | --- | --- |
| R1 | 上传初始状态 | 无论单条新建还是模板导入，新产品均**先存为草稿**（`approval_status = "draft"`, `status = "discontinued"`），核对无误后再按批次提交审核；导入 0 行成功时不生成导入批次记录。 |
| R2 | 已上架产品编辑边界 | **已审核通过（`approved`）的产品禁止供应商编辑与删除**（供应商仅可编辑 `draft` / `rejected` 产品）；若已审产品临近/已过有效期或需更换主图、规格等信息，**首期显式由供应商联系运营方（`material:write`）代为维护并直接生效**（操作记入审计日志），二期按需演进「变更申请先审后生效」审批流。 |
| R3 | 审批流形态与停用兜底 | 首期支持 **1~N 级按角色串行或签审批**（兼容系统角色与租户自定义角色），不做条件路由与并行会签（增量设计见 [§10](#10-增量设计供应商独立审批流程与节点指定审批人待评审)：按供应商匹配独立流程、节点在角色内指定审批人）；**仅当租户显式存在流程定义且 `enabled = false` 时**，提交审核自动免审通过并上架；若流程定义缺失（Fail-Closed），拦截提交并返回 `503 WORKFLOW_DEFINITION_MISSING`。 |
| R4 | 适用对象与自审/角色隔离 | 供应商与运营方新建、导入的产品均走同一套草稿 → 批次提审 → 审批上架流程；任何环境均允许内部审核人自审，但**严格禁止供应商角色（`brand-party`、`design-supplier`）及绑定供应商主体的账号参与审批**（保存配置、转交与审批执行三处共同拦截）。 |
| R5 | 批次拆分与部分审核通过 | 拆开「导入来源批次（只读属性）」与「提审批次（提交时生成、不可变，单次上限 1000 款）」；「产品管理」默认保留「已上架」产品列表不变，「待审核 / 已驳回」以提审批次列表展示、「草稿」支持按导入来源分组一键提审与多选打包提审；「产品审核」全量以提审批次单行展示，支持整批通过、整批驳回、以及抽屉内逐条部分审核通过。 |
| R6 | 过期产品处理 | 提审时若包含已过期产品，拦截提交并列出明细；终审通过瞬间若批次内个别产品在审批期间刚过期，**自动单条驳回该过期产品（写明过期原因）**，其余未过期产品正常上架，不卡死整批。 |

---

## 3. 架构分层与领域边界

新增独立领域 `apps/api/app/domains/workflow/`，与 `apps/api/app/domains/material/` 严格隔离：

```mermaid
flowchart LR
    UI["管理端 Web (admin-web)<br/>产品管理 / 产品审核 / 审批流配置"]
    WF["workflow 域（纯通用引擎）<br/>definitions · instances · items · tasks · actions"]
    MAT["material 域（业务承载）<br/>import_batches · approval_batches · products<br/>MaterialProductBatchHandler"]
    IAM["identity 域<br/>租户 · 角色 · 成员权限"]
    DOWN["下游全链路<br/>projects · quantity · SU 检索"]

    UI --> WF
    UI --> MAT
    MAT -->|"发起/撤回通用审批实例"| WF
    WF -->|"同事务回调 (WorkflowTargetHandler)"| MAT
    WF -->|"角色与权限鉴权"| IAM
    MAT -->|"CHECK 约束 + approved 强制过滤"| DOWN
```

### 职责边界与单一事实来源

- **`workflow` 域（零物料字段、零物料外键）**：
  - 仅通过通用的 `biz_type`、`target_type`、`target_id`、`snapshot_json` 管理审批流模板、实例、明细、任务与不可变审计流水；
  - 并发控制统一锁定 **`workflow_instances` 行**（`SELECT ... FOR UPDATE`），避免「通过」与「撤回」竞态；批量审批多张实例时按 `instance_id` 升序加锁防死锁；
  - 通过注册表 `WorkflowTargetHandler` 在同事务内回调业务域（`on_items_rejected`、`on_batch_approved`、`on_batch_withdrawn`，以及终审前的 `final_approval_blockers`）；
  - 处理器可选实现三个查询钩子（经 `optional_hook(biz_type, name)` 按需查找，未实现即跳过）：`target_filter`（为 `GET /tasks` 提供 `source_kind` / `source_party_id` 筛选）、`enrich_items`（为明细补充实时字段，如图片地址与当前审批状态，快照中不存签名 URL）、`can_view`（允许同一供应商的其他账号查看本供应商批次详情）；
  - 审核工作台与审批动作额外校验 `material` 模块开关（关闭时返回 `MODULE_DISABLED`）；审批流配置与发起人撤回不受模块开关限制。
- **`material` 域**：
  - 承载导入批次（`materials_import_batches`）、提审批次（`materials_approval_batches`）及产品主数据；
  - 负责产品写入口权限与状态守卫、提审前置校验、以及实现 `MaterialProductBatchHandler` 回调。
- **单一事实来源**：
  - 产品线上可用性与当前审核阶段以 `materials_products.status` + `materials_products.approval_status` 为唯一事实来源，并由数据库 CHECK 约束强制保障；
  - 单次批次审批的明细结论以 `workflow_instance_items.item_status` 为唯一事实来源，批次汇总计数一律按明细表聚合查询，**不在实例表冗余存储计数字段**。

---

## 4. 产品生命周期与状态机

### 4.1 双字段状态解耦与数据库强约束

`materials_products` 保留现有 `status`（`ProductStatus = Literal["active", "discontinued"]`），新增 `approval_status`（`ProductApprovalStatus = Literal["draft", "pending", "approved", "rejected"]`），并在模型与迁移中强制加 **CHECK 约束**：

```sql
CHECK (status <> 'active' OR approval_status = 'approved')
```

| 业务展示状态 | `approval_status` | `status` | 下游可见性 | 允许操作 |
| --- | --- | --- | --- | --- |
| 草稿 | `draft` | `discontinued` | 不可见 | 编辑、补图、删除、打包提交审核 |
| 待审核 | `pending` | `discontinued` | 不可见 | 查看批次详情与进度、撤回整批、审核通过/驳回；**全员锁定编辑与删除** |
| 已驳回 | `rejected` | `discontinued` | 不可见 | 查看驳回原因、编辑整改、删除、重新打包提交审核 |
| 已上架 | `approved` | `active` | **可见**（配合 `valid_until` 未过期） | 供应商**只读不可编辑/删除**；运营方（`material:write`）可直接编辑或手动下架 |
| 已下架 | `approved` | `discontinued` | 不可见 | 供应商**只读不可编辑/删除**；运营方（`material:write`）可直接恢复上架（校验未过期）或编辑 |

### 4.2 状态流转图

```mermaid
stateDiagram-v2
    [*] --> 草稿: 单条新建 / 模板批量导入
    草稿 --> 待审核: 按批次提交审核（启用审批流）
    草稿 --> 已上架: 按批次提交审核（无启用审批流自动免审）
    待审核 --> 草稿: 撤回整批 (withdraw)
    待审核 --> 已驳回: 整批驳回 / 批内单品驳回 / 终审过期自动驳回
    已驳回 --> 待审核: 修改后重新按批提交
    待审核 --> 已上架: 终审节点通过 (approve → status=active)
    已上架 --> 已下架: 运营方手动下架 (status=discontinued, 保留 approved)
    已下架 --> 已上架: 运营方恢复上架 (校验未过期)
```

### 4.3 全写入口拦截矩阵（对齐真实 `/api/v1/supply/materials/...` 路由）

| 真实路由 | `draft` / `rejected` | `pending`（待审核） | `approved`（已上架 / 已下架） |
| --- | --- | --- | --- |
| `POST /api/v1/supply/materials/products` | 忽略客户端传 `status`，强制落 `draft` + `discontinued` | — | — |
| `POST /api/v1/supply/materials/products/import` | 强制落 `draft` + `discontinued`；至少 1 行成功才建 `materials_import_batches` | — | — |
| `PATCH /api/v1/supply/materials/products/{product_id}` | 允许改内容；禁止将 `status` 设为 `active`（返回 `409 PRODUCT_NOT_APPROVED`） | **全员拦截 `409 PRODUCT_UNDER_REVIEW`** | **供应商拦截 `409 PRODUCT_APPROVED_SUPPLIER_READONLY`**；运营方（`material:write`）允许改内容及在 `active`/`discontinued` 间手动上下架（上架校验未过期） |
| `DELETE /api/v1/supply/materials/products/{product_id}` | 允许删除 | **全员拦截 `409 PRODUCT_UNDER_REVIEW`** | **供应商拦截 `409 PRODUCT_APPROVED_SUPPLIER_READONLY`**；运营方沿用既有引用检查删除 |
| `POST /api/v1/supply/materials/products/{product_id}/image` | 允许上传/替换主图 | **全员拦截 `409 PRODUCT_UNDER_REVIEW`** | **供应商拦截 `409 PRODUCT_APPROVED_SUPPLIER_READONLY`**；运营方允许直接更新 |
| `POST /api/v1/supply/materials/skus`、`PATCH/DELETE .../skus/{sku_id}` | 先解析所属产品；允许维护 | **全员拦截 `409 PRODUCT_UNDER_REVIEW`** | **供应商拦截 `409 PRODUCT_APPROVED_SUPPLIER_READONLY`**；运营方允许维护 |
| `POST /api/v1/supply/materials/products/batch-category`、`batch-images` | 正常生效 | 跳过并在结果明细标注 `PRODUCT_UNDER_REVIEW` | 供应商跳过并标注只读；运营方正常生效 |

### 4.4 存量数据回填与下游检索兜底

1. **存量数据回填**（不让存量已下架产品消失）：
   - 所有 `deleted_at IS NULL` 的存量 `materials_products`（无论 `status = 'active'` 还是 `status = 'discontinued'`）统一回填 `approval_status = 'approved'`；原已下架产品继续停留在「已下架」页签，运营方可直接恢复上架。
   - 已软删除记录同样回填 `approval_status = 'approved'`：软删行中存在 `status = 'active'` 的记录，若回填 `draft` 会违反 `ck_products_active_must_approved` 约束；软删记录对所有查询不可见，回填为 `approved` 不影响业务。
2. **迁移执行顺序**（防止存量 `active` 行触发 CHECK 失败，迁移 `261202_workflow_approval_m0`）：先建 8 张新表并为 `materials_products` 加列（`approval_status` 默认 `draft`，此时不加约束）→ 回填存量产品为 `approved`，并为指向 `project-ops` 的 `TenantSystemRoleOverride` 补授 `material:product:review`、递增成员 `permission_version` → 最后添加 `ck_products_active_must_approved` 约束与索引。
3. **种子与测试 fixture 同步**：同步更新 `material/seed.py`、`seed_baoli_denghu_a4.py` 及写入 `status="active"` 的测试 fixture，显式设置 `approval_status = "approved"`。
4. **非管理检索强制过滤 `approved`**：
   - `GET /api/v1/su/materials`（SU 插件检索）、`GET /api/v1/supply/materials`（SKU 选品检索）以及 **`GET /api/v1/supply/materials/{sku_id}`（SKU 详情接口）**均强制叠加 `MaterialProduct.approval_status == "approved"`，防止外部传 `status=discontinued`、不传 `status` 或直接按 `sku_id` 查出草稿/待审产品；
   - `GET /api/v1/supply/materials/products` 新增 `approval_status`、`import_batch_id` 查询参数；不传 `approval_status` 时返回全部审批状态，管理端据此在前端按页签拆分。
5. **下游影响核查结论**：`projects` / `quantity` 已按 `status == 'active'` 过滤，CHECK 约束保证其等价于已审核，无需改动；`brand_party` 分析只统计已被项目选用的产品，不受草稿影响。

### 4.5 提审与审批全链路时序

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

## 5. 数据模型设计（共 8 张新表 + `materials_products` 增量列）

所有新表均继承 `TenantScopedBase`（`id`, `tenant_id`, `created_at`, `updated_at`, `created_by`, `updated_by`, `deleted_at`）。

### 5.1 物料域表结构（2 张新表 + 增量列）

#### `materials_import_batches`（模板导入来源批次表 — 只读不改写）

| 字段名 | 类型 | 约束 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `batch_no` | `String(64)` | `NOT NULL` | 导入批次号（如 `IMP-20261202-001`） |
| `source_filename` | `String(255)` | `NOT NULL` | 上传的 Excel/ZIP 原始文件名 |
| `source_party_id` | `String(36)` | `NULL`, FK → `brand_parties.id` | 发起导入的供应商 ID（运营导入为空） |
| `imported_count` | `Integer` | `NOT NULL` | 本次成功导入的产品数（`>= 1`，0 条成功不建记录） |

#### `materials_approval_batches`（产品提审批次表 — 提交时生成、成单后不可变）

| 字段名 | 类型 | 约束 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `batch_no` | `String(64)` | `NOT NULL` | 审批批次号（如 `APR-20261202-001`） |
| `title` | `String(255)` | `NOT NULL` | 批次标题（如“诺贝尔 12月新品交标清单”或“诺贝尔 提审批次（3 款）”） |
| `source_kind` | `String(16)` | `NOT NULL` | `import`（整批模板导入提交） / `manual`（手工挑选打包提交） / `resubmit`（驳回整改重提） |
| `import_batch_id` | `String(36)` | `NULL`, FK → `materials_import_batches.id` | 若源自某次模板导入，保留只读关联 |
| `source_party_id` | `String(36)` | `NULL`, FK → `brand_parties.id` | 归属供应商 ID（运营提交为空） |
| `workflow_instance_id` | `String(36)` | `NULL`, FK → `workflow_instances.id` | 关联的通用审批实例 ID（无外键循环） |

约束：
- `uq_material_import_batches_no (tenant_id, batch_no) WHERE deleted_at IS NULL`
- `uq_material_approval_batches_no (tenant_id, batch_no) WHERE deleted_at IS NULL`

#### `materials_products` 增量列

| 字段名 | 类型 | 约束 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `approval_status` | `String(16)` | `NOT NULL`, server_default `'draft'` | `draft` / `pending` / `approved` / `rejected` |
| `import_batch_id` | `String(36)` | `NULL`, FK → `materials_import_batches.id` | 导入来源批次（只读，手工新建为空） |
| `latest_approval_batch_id` | `String(36)` | `NULL`, FK → `materials_approval_batches.id` | 最近一次参与的提审批次 ID |
| `latest_reject_reason` | `Text` | `NULL` | 末次驳回原因冗余，供草稿/驳回明细展示 |

约束与索引：
- `CheckConstraint("status <> 'active' OR approval_status = 'approved'", name="ck_products_active_must_approved")`
- `ix_products_tenant_approval (tenant_id, approval_status)`
- `ix_products_tenant_import_batch (tenant_id, import_batch_id)`

### 5.2 工作流域表结构（6 张通用表，零物料字段与外键）

1. **`workflow_definitions`（审批流定义表）**
   - `biz_type`（`String(64)`，如 `material_product_listing`）、`name`、`description`、`version`（`Integer`, default `1`）、`enabled`（`Boolean`, default `True`）
   - 唯一索引：`uq_workflow_definitions_tenant_biz (tenant_id, biz_type) WHERE deleted_at IS NULL`
2. **`workflow_definition_nodes`（流程节点模板表）**
   - `definition_id`（FK → `workflow_definitions.id`）、`step_order`（`>= 1`）、`name`、`approver_role_id`（FK → `roles.id`）
   - 唯一索引：`uq_workflow_def_nodes_step (definition_id, step_order) WHERE deleted_at IS NULL`
3. **`workflow_instances`（通用审批实例表）**
   - `definition_id`（FK → `workflow_definitions.id`）、`definition_version`、`biz_type`、`target_type`（如 `material_approval_batch`）、`target_id`（业务单据 ID，无跨表外键）、`title`、`status`（`pending` / `approved` / `partially_approved` / `rejected` / `withdrawn`）、`current_step_order`、`total_steps`、`applicant_id`（FK → `identity_users.id`）、`submitted_at`、`completed_at`、`reject_reason`、`payload_snapshot_json`（固化节点链与业务摘要快照）
   - 注：**不冗余存储计数字段**，列表与详情的通过/驳回/待审数统一按 `workflow_instance_items` 聚合查询。
4. **`workflow_instance_items`（通用审批明细表）**
   - `instance_id`（FK → `workflow_instances.id`）、`target_type`（如 `material_product`）、`target_id`（`String(36)`，无跨表外键，彻底消除外键循环）、`item_status`（`pending` / `approved` / `rejected` / `withdrawn`）、`reject_reason`、`handled_step_order`、`handled_by`、`handled_at`、`snapshot_json`
   - **防重复在途唯一索引**（PostgreSQL 与 SQLite 双兼容）：`uq_workflow_items_active_target (tenant_id, target_type, target_id) WHERE item_status = 'pending' AND deleted_at IS NULL`
   - `uq_workflow_items_inst_target (instance_id, target_type, target_id)`
5. **`workflow_tasks`（待办任务表）**
   - `instance_id`（FK → `workflow_instances.id`）、`step_order`、`node_name`、`assignee_role_id`（FK → `roles.id`）、`status`（`pending` / `approved` / `rejected` / `cancelled`）、`handled_by`、`handled_at`、`comment`
   - 索引：`(tenant_id, assignee_role_id, status, created_at)`、`(tenant_id, handled_by, handled_at)`
6. **`workflow_actions`（不可变审计流水表）**
   - `instance_id`、`task_id`、`action`（`submit` / `resubmit` / `auto_approve` / `approve` / `reject` / `withdraw` / `reassign`）、`actor_id`、`actor_name_snapshot`、`actor_role_snapshot`、`comment`

### 5.3 默认初始化与在途隔离

1. **租户默认种子**：在 `seed_workflow_defaults` 及新建租户逻辑中，幂等初始化 `biz_type = "material_product_listing"` 的 v1 默认流程（1 级节点：`运营审核`，绑定 `project-ops` 角色，`enabled = True`）。
2. **存量角色覆盖补授权**：Alembic 迁移同步为已存在 `TenantSystemRoleOverride` 的 `project-ops` 租户覆盖记录补授 `material:product:review` 权限，避免自定义过角色的租户默认节点无人可审。
3. **在途单据版本隔离**：提审时将节点链固化到 `payload_snapshot_json.nodes`；后续修改流程配置递增 `version`，不影响已在途批次。

---

## 6. 权限模型、并发与核心防线

### 6.1 新增权限码（注册至 `identity/seed.py`）

| 权限码 | 作用域 | 权限目录分组 | 所需模块 | 默认授权角色 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `workflow:config:manage` | `tenant` | 系统设置 (`system`) | 公共基础权限 | `tenant-admin` | 配置审批流节点、启停开关，以及在审批流配置页查看在途批次并执行管理员转交（`reassign`） |
| `material:product:review` | `tenant` | 物料中心 (`material`) | `material` | `project-ops` | 访问「产品审核」页面，查看并审批流转至本人所属角色的待办任务 |

> 将管理员转交入口放在「系统设置 → 审批流配置」的「在途批次管理」区域（仅需 `workflow:config:manage`），彻底解决 `tenant-admin` 默认无 `material:product:review` 进不了产品审核页的问题。

### 6.2 核心业务防线

1. **双保险审批鉴权与供应商隔离（允许内部自审）**：
   - 执行 `approve` / `reject` 时，校验：① 当前主体**未绑定在有效或历史 `brand_party_accounts` 供应商账号下**（否则返回 `403 SUPPLIER_CANNOT_APPROVE`）；② 当前主体拥有 `material:product:review`；③ 当前租户成员的有效角色集合包含 `task.assignee_role_id`。满足上述条件时，任何环境均允许内部人员自审。
2. **配置保存与管理员转交强校验**：
   - `enabled = True` 时至少保留 1 个节点；
   - 保存流程配置与执行管理员转交（`reassign`）共用同一目标角色校验：目标 `role_id` 必须是本租户可用角色、**不得为供应商角色（`brand-party`、`design-supplier`）**、具备 `material:product:review` 权限，且在职启用成员数 `>= 1`，否则拒绝保存/转交并明确提示。
3. **统一行锁防竞态与防死锁**：
   - `approve`、`reject`、`withdraw`、`reassign` 统一使用 `SELECT ... FOR UPDATE` 锁定 **`workflow_instances` 行**（而非只锁 `workflow_tasks`），彻底杜绝「审批通过」与「发起人撤回」并发双成功；
   - `batch-action` 批量审批多张实例时，先按 `instance_id` 升序排序再逐一加锁，防止死锁。
4. **显式停用自动免审（Fail-Closed 原则）**：
   - 提交审核时必须查询本租户的 `workflow_definitions(biz_type="material_product_listing")`：
     - **记录不存在（配置缺失）**：按 Fail-Closed 原则**拦截提交**，返回 `503 WORKFLOW_DEFINITION_MISSING`，绝不静默跳过审核；
     - **记录存在且 `enabled = False`（管理员显式停用）**：创建不可变 `materials_approval_batches` 与 `workflow_instances`（`status = "approved"`, `total_steps = 0`）并记录 `auto_approve` 审计流水，同事务将批次内合规未过期产品直接置 `approved` + `active` 上架。
5. **终审过期自动单条驳回**：
   - 提审时若包含已过期产品，直接拦截返回 `400 PRODUCT_EXPIRED_CANNOT_SUBMIT`；
   - 终审节点点击通过时，逐条复检 `valid_until`：若个别产品审批期间刚过期，自动将其标为 `rejected`（原因：“产品已过有效期，请更新有效期后重新提交”）并回写产品 `approval_status = "rejected"`，其余未过期产品正常上架（实例终态为 `partially_approved`；若全部过期则实例终态为 `rejected`）。
6. **部分驳回与全量驳回边界**：
   - 调用 `approve` 时若 `rejected_items` 覆盖了当前全部待审明细（通过数为 0），返回 `400 ALL_ITEMS_REJECTED_USE_REJECT`，引导调用整批驳回接口；
   - 多级审批中第 1 级驳回的个别产品立即回写 `approval_status = "rejected"`，其余产品继续流转下一级；终审通过后若本批次累计存在任意被驳回明细，实例终态记为 `partially_approved`，全部通过则记为 `approved`。
7. **撤回权限**：
   - 发起人（`applicant_id`）或企业管理员（持 `workflow:config:manage`）可撤回在途批次；撤回仅将当前仍为 `pending` 的产品退回 `draft`，此前节点已单独驳回的产品保持 `rejected`。

---

## 7. API 契约设计（统一对齐 `/api/v1/supply/...` 与 `/api/v1/workflows/...`）

### 7.1 审批流配置与管理员监控接口（`workflow:config:manage`）

| 方法与路径 | 说明 | 核心请求 / 响应 |
| --- | --- | --- |
| `GET /api/v1/workflows/definitions/{biz_type}` | 获取流程定义与可选角色列表（含各角色有效人数与是否具备审核权限） | 返回 `id`, `version`, `enabled`, `nodes[]`, `available_roles[]` |
| `PUT /api/v1/workflows/definitions/{biz_type}` | 更新流程节点与启停开关（版本号 +1） | 入参：`enabled`, `nodes: [{name, approver_role_id}]` |
| `GET /api/v1/workflows/instances/in-flight` | 管理员查看在途批次列表（用于卡死转交） | 查询参数：`biz_type`, `keyword`, `page`, `page_size` |
| `POST /api/v1/workflows/tasks/{task_id}/reassign` | 管理员转交在途待办任务 | 入参：`assignee_role_id`, `comment` |

### 7.2 物料批次查询、提审与撤回接口（产品写权限 + 归属校验）

| 方法与路径 | 说明 | 核心请求 / 响应 |
| --- | --- | --- |
| `GET /api/v1/supply/materials/import-batches` | 查询当前可见的模板导入来源批次（含草稿剩余数） | 用于「草稿」页签筛选与一键打包导入批次 |
| `GET /api/v1/supply/materials/approval-batches` | 按提审批次分页查询（服务「待审核 / 已驳回」页签） | 查询参数：`status`（`pending`/`rejected`/`approved`/`partially_approved`）、`source_kind`、`keyword`、`page`、`page_size`；聚合返回每批总款数、待审/通过/驳回数与当前节点 |
| `POST /api/v1/supply/materials/approval-batches/submit` | **统一按批次提交审核**（上限 1000 款） | 入参：`import_batch_id?: str` 或 `product_ids?: list[str]`、`title?: str`；创建不可变提审批次与审批实例（若流程停用则自动免审上架） |
| `POST /api/v1/workflows/instances/{instance_id}/withdraw` | 发起人或企业管理员撤回整批在途审批 | 锁实例行，仅将仍在审明细与产品退回 `draft` |

提交审核的实现口径（M2 落地）：

- `source_kind`：传 `import_batch_id` 时为 `import`（只打包该导入批次中仍为 `draft` 的产品）；传 `product_ids` 且全部为 `rejected` 时为 `resubmit`，否则为 `manual`。
- 前置校验错误码（`detail.products` 列出逐条明细）：`404 PRODUCT_NOT_FOUND`（不存在或不归属当前供应商）、`409 PRODUCT_NOT_SUBMITTABLE`（`pending`/`approved`）、`400 PRODUCT_EXPIRED_CANNOT_SUBMIT`、`400 APPROVAL_BATCH_EMPTY`、`400 APPROVAL_BATCH_TOO_LARGE`、`404 IMPORT_BATCH_NOT_FOUND`。
- 运营方恢复上架已过期产品返回 `409 PRODUCT_EXPIRED_CANNOT_LIST`；同一请求内更新有效期后再上架可通过。

### 7.3 审核工作台接口（`material:product:review`）

| 方法与路径 | 说明 | 核心请求 / 响应 |
| --- | --- | --- |
| `GET /api/v1/workflows/tasks` | 审核工作台列表（1 行 = 1 个审批批次） | 查询参数：`tab=pending\|handled\|all`, `biz_type`, `source_kind`, `source_party_id`, `keyword`, `page`, `page_size`；聚合返回批内各状态计数与 Tab 计数 |
| `GET /api/v1/workflows/instances/{instance_id}` | 批次审批详情（右侧抽屉展示用） | 返回批次摘要、节点进度条、`actions[]` 时间轴及 `items[]`（产品快照、明细状态与驳回原因） |
| `POST /api/v1/workflows/tasks/{task_id}/approve` | **整批通过 / 批次内部分审核通过** | 入参：`comment?: str`, `rejected_items?: [{target_id, reason}]`；终审自动单条驳回已过期产品 |
| `POST /api/v1/workflows/tasks/{task_id}/reject` | **整批驳回** | 入参：`comment: str`（必填）；全部仍在审明细与产品置 `rejected` |
| `POST /api/v1/workflows/tasks/batch-action` | 多选批次批量整批通过/驳回 | 入参：`task_ids: list[str]`, `action: "approve"\|"reject"`, `comment?: str`；按 `instance_id` 升序加锁防死锁 |

### 7.4 物料产品接口增量字段与契约影响

- `GET /api/v1/supply/materials/products` 新增查询参数：`approval_status?: "draft" | "pending" | "approved" | "rejected"`、`import_batch_id?: str`；
- `ProductResponse` 新增只读字段：`approval_status`、`import_batch_id`、`latest_approval_batch_id`、`latest_reject_reason`；
- `ProductImportResponse` 新增字段：`import_batch_id`、`import_batch_no`（导入成功数为 0 时为 `null`）；
- 均为向后兼容增量字段，变更后执行 OpenAPI 导出、`@tonycc/api-client` 重新生成与漂移校验，小程序独立仓库 `wangjia-sh-app` 无破坏性影响。

---

## 8. 管理端页面与交互设计

严格遵循 [管理端 Web 全局设计规范](2026-06-28-admin-list-page-style-spec.md)，配套可交互原型见 [产品上架工作流审核原型](../prototypes/2026-12-01-workflow-product-approval.html)。

### 8.1 左侧导航扩展（同步更新 `identity/navigation.py` 与 `SupplyLayout.vue`）

| 菜单分组 | 新增菜单项 | 路由路径 | 权限要求 | 说明 |
| --- | --- | --- | --- | --- |
| 物料中心 (`group:material`) | **产品审核** | `/supply/materials/reviews` | `material:product:review` | 紧邻「产品管理」下方，展示待我审核批次徽标计数 |
| 系统设置 (`group:system`) | **审批流配置** | `/supply/settings/workflows` | `workflow:config:manage` | 配置租户审批链、启停开关与在途批次转交 |

### 8.2 页面 1：系统设置 → 审批流配置 (`/supply/settings/workflows`)

- 上半区为「产品上架审批流配置」：展示版本号、在途批次数、「启用审批流（关闭后提交自动免审上架）」开关、可交互流程图（提交审核 → 1~N 级节点 → 上架）。节点编排直接在流程图内完成：点击节点卡片在下方展开该节点的配置（节点名称、审核角色、前移 / 后移 / 删除），流程图末尾「添加节点」追加新节点并自动选中；审核角色只能选择具备 `material:product:review` 权限的角色，显示在职人数，0 人禁选，未配置完整的节点标红并阻止保存。
- 下半区为「在途批次管理（管理员兜底）」：列出当前全部 `pending` 批次与卡住节点，支持 `tenant-admin` 一键转交至其他有效审核角色。
- 增量设计（待评审）：本页将扩展为「默认流程 + 供应商独立流程」列表，节点配置增加指定审批人，详见 [§10.7](#107-管理端交互扩展-82-审批流配置页)。

### 8.3 页面 2：物料中心 → 产品审核 (`/supply/materials/reviews`)

- 顶部 `.status-tabs`：`待我审核` / `我已审核` / `全部批次`；筛选栏：关键词、批次来源、供应商、重置。
- 表格 1 行 = 1 个审批批次，列包含：复选框、审批批次信息（批次号 + 来源徽章 + 标题 + 代表产品）、批次明细统计（共 N 款 / 待审 / 上架 / 驳回）、供应商/发起人、节点与状态（区分 `全部通过` 与 `部分通过`）、提交时间、操作（`进入批次审核` / `整批通过` / `整批驳回`）。
- 右侧批次审核抽屉（`760px`）：步骤条 + 批次产品明细列表（支持搜索、逐条 `[✓ 通过 | ✕ 驳回]` 分段开关及驳回原因输入）+ 审批时间轴 + 底部动态主按钮（`整批通过（全部 N 款）` 或 `确认部分通过（通过 X 款，驳回 Y 款）`）与 `整批驳回`。

### 8.4 页面 3：物料中心 → 产品管理改造 (`/supply/materials/products`)

- **默认列表不变**：打开默认选中 **`已上架`** 页签，沿用现有产品表格与图片视图；供应商视角隐藏编辑与删除按钮（只读），运营方（`material:write`）保留编辑与手动下架操作。
- 顶部 5 个页签：`已上架`（默认） / `草稿` / `待审核` / `已驳回` / `已下架`：
  - **`已上架` / `已下架`（产品明细列表）**：展示已审核产品；`已下架` 仅运营方可恢复上架或编辑。
  - **`草稿`（产品列表 + 导入批次快捷提审）**：顶部展示含待提审草稿的模板导入批次快捷条（显示导入批次号、文件名、待提审产品数，提供「详情」右侧抽屉与「整批提交审核」）；下方为草稿产品列表，支持按导入来源筛选、编辑/删除，以及勾选任意 1~1000 款草稿点击「打包提交审核」生成新提审批次。
  - **`待审核`（提审批次列表表格）**：1 行 = 1 个在途提审批次（批次号、批次名称与来源、产品数量、当前节点与进度、提交时间、操作：`详情`、`撤回整批`）；点击「详情」从右侧抽屉打开批次审批详情。
  - **`已驳回`（提审批次列表表格）**：进入与退出条件明确为——**仅展示包含至少 1 款“当前 `approval_status == 'rejected'` 且 `latest_approval_batch_id == 该批次.id`”产品的提审批次**（1 行 = 1 个批次，展示批次号、名称与来源、当前仍处于驳回态的产品数、末次驳回原因摘要、时间、操作：`详情`、`重新提交`）。点击「详情」从右侧抽屉查看驳回原因、直接编辑整改；一旦批次内全部被驳回产品重新提交进了新批次（其 `latest_approval_batch_id` 指向新批次）或被删除，原旧批次自动从「已驳回」页签退出，不再永久滞留。

### 8.5 管理端实现要点

- **前端分层**：`src/api/workflow.ts` 封装审批流与审核接口；`src/stores/workflow.ts` 只维护「待我审核」计数，在侧边栏、审核工作台、产品管理提审 / 撤回 / 重提后主动刷新，**不轮询**。
- **错误码识别**：`ApiClientError` 携带后端 `detail.code` 与 `detail`：`TASK_ALREADY_HANDLED` 提示「已被他人处理」并刷新抽屉；提审失败时按 `detail.products` 列出具体产品与原因；`WORKFLOW_DEFINITION_MISSING` 提示联系企业管理员。
- **组件拆分**：`ProductList.vue`（5 页签）、`ApprovalBatchPanel.vue`（待审核 / 已驳回批次表）、`BatchDetailDrawer.vue`（发起人视角：进度、撤回、修改并勾选重提被驳回产品）、`ProductReviewList.vue` + `BatchReviewDrawer.vue`（审核人视角）、`WorkflowProgress.vue`（步骤条 + 时间轴，两种抽屉共用）、`tenant-admin/WorkflowConfig.vue`。
- **按钮显隐与后端守卫一致**：审核中产品对所有人、已审核产品对供应商隐藏编辑 / 删除 / 上传主图；编辑弹窗仅对已审核产品（运营方）显示上下架切换；按钮依据接口返回的 `can_review`、`can_withdraw` 渲染，不在前端重算。
- **导入**：导入请求上报 `source_filename`；结果页展示导入批次号并提供「去草稿提交审核」入口。

---

## 9. 验收矩阵与演进路线

### 9.1 核心验收用例

1. **存量与下游安全**：存量 `active` 与 `discontinued` 产品均回填为 `approved`；数据库 CHECK 约束拒绝写入 `status='active' AND approval_status<>'approved'`；SU 与选品检索传 `status=discontinued` 不会泄漏草稿/待审产品。
2. **草稿与按导入批次提交**：模板导入 5 款产品落 `draft` 并生成只读导入批次；导入 0 行成功不建空批次；点击导入批次「提交审核」生成 1 张不可变提审批次（启用流程进入 `pending`，关闭流程自动免审直通上架）。
3. **已上架供应商只读**：已上架/已下架产品供应商调 `PATCH`/`DELETE`/`image`/`sku` 均返回 `409 PRODUCT_APPROVED_SUPPLIER_READONLY`；运营方（`material:write`）可直接编辑与上下架。
4. **多级串行与部分审核通过**：2 级流程下，第 1 级驳回 1 款、通过 4 款 → 1 款立即变为 `rejected` 出现在「已驳回」批次列表，4 款流转第 2 级；第 2 级终审通过（且若有 1 款刚过期则自动单条驳回）→ 剩余未过期产品自动上架，实例终态为 `partially_approved`。
5. **自审、并发与转交**：同一人提交并审批命中节点允许通过；并发触发「通过」与「撤回」因锁定 `workflow_instances` 行仅 1 个成功；`tenant-admin` 可在审批流配置页转交在途批次。

### 9.2 后续演进路线

- **Phase 1（已完成）**：落地上述通用 `workflow` 引擎、`material` 批次审批全链路与管理端 3 页面。实例行锁的并发互斥已用本地 Postgres 手工脚本验证（审批持锁期间撤回阻塞、释放后返回 409），仓库暂无 Postgres 门控测试，未纳入自动化。
- **Phase 1.5（供应商独立流程与指定审批人，待评审）**：见第 10 章。
- **Phase 2（通知与治理）**：复用 `domains/outbox` 推送站内待办消息/企微邮件提醒，按需补充审批超时提醒与按组织范围（`identity_organizations`）隔离审核人视野。
- **Phase 3（横向扩展）**：直接复用无业务耦合的 `workflow` 引擎接入供应商入驻、价目表、算量单审批，按需再增加条件路由或会签能力。

---

## 10. 增量设计：供应商独立审批流程与节点指定审批人（已实施）

> 状态：2026-12-04 评审通过并实施完成：后端、迁移与 API 契约（契约包 0.50.0）与管理端配置页均已合入。本章是在第 1~9 章已实施基线上的增量；全部实施后，有效结论回写到对应章节，本章删除。

### 10.1 背景与目标

运营方按人分工对接供应商：不同供应商提交的产品需要由不同的运营人员审核，部分供应商还需要与默认流程不同的审核层级。基线只有「每个租户每个业务一条流程、节点按角色派发」，无法满足。

本增量提供两项能力：

1. **默认流程 + 供应商独立流程**：在默认审批流程之外，可按供应商新建独立审批流程；有独立流程的供应商按独立流程审核，其余走默认流程。
2. **节点先选角色、再选人**：所有流程的每个节点都必须选择审核角色，并可在该角色成员中再指定 1~N 名审批人；不指定人员时该角色全部成员均可审批。

不做：对接人关联表、按产品品牌或品类拆分流程、供应商流程单独免审、并行会签。

### 10.2 业务规则

| 编号 | 规则项 | 定稿口径 |
| --- | --- | --- |
| S1 | 流程构成 | 每个租户每个 `biz_type` 有且只有 1 条**默认流程**（基线已有，不可删除），以及 0~N 条**供应商独立流程**（每个供应商最多 1 条）。 |
| S2 | 流程匹配 | 按**提交方**匹配：批次 `source_party_id` 非空（供应商自己提交）且该供应商有生效的独立流程时，走独立流程；否则走默认流程。运营方提交的批次（`source_party_id` 为空，含代建、代导入供应商品牌的产品）一律走默认流程，不按产品所属品牌拆分。 |
| S3 | 节点审批人 | 节点必须选择 1 个审核角色（规则同基线 §6.2 第 2 条）；可选再指定该角色下的 1~20 名审批人。未指定人员 = 该角色全部成员可审批；指定后 = 仅被指定的人可审批，同级仍为或签（任一人通过即流转）。 |
| S4 | 角色是权限边界 | 审批人必须同时满足「当前仍持有该节点角色」与「未指定人员，或本人在指定名单中」；被移出角色的人即使仍在名单中也不能审批。 |
| S5 | 指定人员失效兜底 | 某节点指定的人员全部失效（离职、成员停用、被移出该角色）时，该节点自动放开给整个角色审批，不拦截提交、不卡住在途批次；配置列表与在途监控标出「指定人员已失效」提醒管理员处理。 |
| S6 | 免审总开关 | 默认流程的 `enabled` 即本业务的**总开关**：关闭后全部提交（含有独立流程的供应商）自动免审上架，独立流程配置保留但不生效。供应商独立流程本身不提供免审开关；删除独立流程即回到默认流程。 |
| S7 | 版本与在途隔离 | 每条流程独立维护 `version`；提交时把匹配到的流程、节点链和指定人员固化到实例快照，之后修改或删除流程不影响在途批次。 |
| S8 | 供应商失效 | 供应商被停用或删除时，其独立流程不再参与匹配（S2 视为无独立流程），配置列表标出「供应商已停用」；供应商恢复后独立流程自动恢复生效。 |

### 10.3 流程匹配与派发

```mermaid
flowchart TD
    A["提交审核（material 域）"] --> B{"默认流程 enabled？"}
    B -- 否 --> Z["自动免审上架（基线逻辑）"]
    B -- 是 --> C{"source_party_id 非空<br/>且该供应商有生效的独立流程？"}
    C -- 是 --> D["使用供应商独立流程"]
    C -- 否 --> E["使用默认流程"]
    D --> F["快照节点链 + 指定人员<br/>创建第 1 级任务（角色 + 指定人员）"]
    E --> F
```

- `workflow` 域保持零物料依赖：`start_instance` 新增可选参数 `scope=(scope_type, scope_id)`，由 `material` 域传入 `("brand_party", source_party_id)`；`workflow` 域按 S2 规则查找流程，供应商是否有效通过处理器可选钩子判断（见 10.4）。
- 默认流程缺失时仍按基线 Fail-Closed 返回 `503 WORKFLOW_DEFINITION_MISSING`（即使存在供应商独立流程）。
- 每级任务创建时，把该节点的 `approver_role_id` 写入 `workflow_tasks.assignee_role_id`，把指定人员写入 `workflow_task_assignees`；未指定人员则不写。

### 10.4 数据模型变更

1. **`workflow_definitions` 增量列**（保持零业务外键）：

   | 字段名 | 类型 | 约束 | 说明 |
   | --- | --- | --- | --- |
   | `scope_type` | `String(32)` | `NULL` | 流程适用范围类型，当前仅 `brand_party`；为空表示默认流程 |
   | `scope_id` | `String(36)` | `NULL` | 适用对象 ID（如供应商 ID），无跨域外键 |

   - `CHECK ((scope_type IS NULL) = (scope_id IS NULL))`；
   - 原唯一索引 `uq_workflow_definitions_tenant_biz` 拆为两条：
     - `uq_workflow_definitions_default (tenant_id, biz_type) WHERE scope_id IS NULL AND deleted_at IS NULL`；
     - `uq_workflow_definitions_scope (tenant_id, biz_type, scope_type, scope_id) WHERE scope_id IS NOT NULL AND deleted_at IS NULL`。
   - 供应商流程的 `enabled` 固定为 `true`，不参与免审判断（S6）。

2. **新表 `workflow_definition_node_approvers`**（节点指定审批人）：
   - `node_id`（FK → `workflow_definition_nodes.id`）、`identity_user_id`（FK → `identity_users.id`）；
   - 唯一索引：`(node_id, identity_user_id) WHERE deleted_at IS NULL`；
   - 保存流程时随节点一起软删重建（与基线节点版本化方式一致）。

3. **新表 `workflow_task_assignees`**（任务指定审批人）：
   - `task_id`（FK → `workflow_tasks.id`）、`identity_user_id`（FK → `identity_users.id`）；
   - 唯一索引：`(task_id, identity_user_id) WHERE deleted_at IS NULL`；索引：`(tenant_id, identity_user_id)`；
   - 无记录 = 该任务对整个角色开放。

4. **`workflow_actions` 增量列**：`detail_json`（`JSON`, `NULL`），用于转交流水记录转交前后的角色与指定人员快照，时间轴据此展示「由 A 转交给 B（指定 张三、李四）」。

5. **实例快照**：`payload_snapshot_json` 增加 `scope`（`{type, id, name}`，默认流程为 `null`）与 `nodes[].approver_user_ids`、`nodes[].approver_user_names`。

6. **处理器可选钩子**（经 `optional_hook` 查找，未实现的 `biz_type` 不支持供应商流程，创建时返回 `400 WORKFLOW_SCOPE_UNSUPPORTED`）：
   - `scope_options(db, tenant_id)`：返回可选供应商列表（`id`、`name`、`status`），由 `MaterialProductBatchHandler` 读取 `brand_parties`；
   - `scope_is_active(db, tenant_id, scope_type, scope_id)`：供 S2 / S8 判断供应商是否有效。

7. **迁移与回滚**：
   - 迁移只加列、加表、替换唯一索引，存量流程自动成为默认流程（`scope_id` 为空），无需回填；
   - 回滚时先把全部供应商流程软删除（`deleted_at = now()`），再恢复原唯一索引并删除新增列和表；在途实例按快照继续流转，但回滚后其指定人员限制失效、退回按角色审批。回滚会丢失供应商流程与指定人员配置，需在发布说明中注明。

### 10.5 鉴权与运行时判定

对任务 T（角色 R，指定人员集合 A），当前用户 U 可审批的条件：

1. 基线条件不变：U 未绑定供应商账号、持有 `material:product:review`、当前有效角色包含 R；
2. 计算有效指定人员 `valid(A)` = A 中仍为本租户启用成员且仍持有 R 的人；
3. `A` 为空或 `valid(A)` 为空（S5 兜底）时，满足第 1 条即可审批；否则还要求 `U ∈ valid(A)`。

上述判定在以下 4 处统一使用同一实现，不得只在前端隐藏：

- `GET /api/v1/workflows/tasks` 的「待我审核」过滤与 Tab 计数（在基线 `pending_clause` 上追加 `NOT EXISTS 有效指定人员 OR EXISTS 指定人员 = U` 条件）；
- 侧边栏待办数（复用同一查询）；
- 实例详情与列表中的 `can_review`；
- `approve` / `reject` / `batch-action` 执行时的 `_authorize_review`（不满足返回 `403 WORKFLOW_TASK_NOT_ASSIGNED`）。

任务对外暴露派发方式 `assignee_mode`：`role`（整个角色）、`users`（指定人员）、`fallback`（指定人员已全部失效，已放开给整个角色）。

### 10.6 API 契约变更

| 方法与路径 | 变更 | 说明 |
| --- | --- | --- |
| `GET /api/v1/workflows/definitions?biz_type=` | 新增 | 流程列表：`master_enabled`（默认流程开关）与 `items[]`（`id`、`scope`（`null` 或 `{type, id, name, status}`）、`version`、`node_count`、`in_flight_count`、`updated_at`、`issues[]`，如「供应商已停用」「第 N 级指定人员已失效」） |
| `GET /api/v1/workflows/definitions/scope-options?biz_type=` | 新增 | 可新建独立流程的供应商列表（`id`、`name`、`status`、`has_definition`） |
| `GET /api/v1/workflows/definitions/{definition_id}` | 替换原 `GET /definitions/{biz_type}` | 不存在或已删除返回 `404 WORKFLOW_DEFINITION_NOT_FOUND`；返回基线字段 + `scope`、`master_enabled`；`nodes[]` 增加 `approver_users[]`（`id`、`name`、`valid`）；`available_roles[]` 增加 `members[]`（该角色下可被指定的在职成员 `id`、`name`） |
| `POST /api/v1/workflows/definitions` | 新增 | 新建供应商独立流程：`biz_type`、`scope_type`（`brand_party`）、`scope_id`、`nodes[]`；同一供应商重复创建返回 `409 WORKFLOW_SCOPE_DUPLICATE`，供应商不存在或已停用返回 `400 WORKFLOW_SCOPE_INVALID` |
| `PUT /api/v1/workflows/definitions/{definition_id}` | 替换原 `PUT /definitions/{biz_type}` | 入参：`enabled?`（仅默认流程可传；供应商流程传 `false` 返回 `400 WORKFLOW_SCOPE_SWITCH_UNSUPPORTED`）、`nodes: [{name, approver_role_id, approver_user_ids: []}]`；版本号 +1 |
| `DELETE /api/v1/workflows/definitions/{definition_id}` | 新增 | 删除供应商独立流程（软删除，在途批次不受影响），返回最新流程列表；默认流程返回 `400 WORKFLOW_DEFAULT_UNDELETABLE` |
| `POST /api/v1/workflows/tasks/{task_id}/reassign` | 入参扩展 | `assignee_role_id`、`assignee_user_ids?: []`、`comment`；角色与人员均不变时返回 `400 REASSIGN_NO_CHANGE`（替换原 `REASSIGN_SAME_ROLE`，同角色换人允许转交） |
| `GET /tasks`、`GET /instances/{id}`、`GET /instances/in-flight` | 响应扩展 | 当前任务增加 `assignee_mode`、`current_assignee_user_names[]`；`steps[]` 增加指定人员；在途列表增加 `definition_scope_name`（默认流程为空） |

**指定人员校验**（保存流程与转交共用）：每个节点最多 20 人，重复的人员自动去重；每人必须是本租户启用成员、当前持有该节点角色、未绑定供应商账号，否则返回 `400 WORKFLOW_APPROVER_INVALID` 并在 `detail.users` 列出不合规人员及原因。

**破坏性变更与兼容策略**：

- 删除 `GET/PUT /api/v1/workflows/definitions/{biz_type}`、错误码 `REASSIGN_SAME_ROLE` 改为 `REASSIGN_NO_CHANGE`，属于破坏性变更；
- 影响范围：上述接口目前只有管理端「审批流配置」页面调用，小程序独立仓库 `wangjia-sh-app` 不涉及审批流配置（实施前需在该仓库确认无引用）；
- 兼容策略：与管理端改造同一版本干净切换，不保留旧路径；执行 OpenAPI 导出、重新生成 `@tonycc/api-client` 并运行漂移检查，契约包版本按破坏性变更升级。

### 10.7 管理端交互（扩展 §8.2 审批流配置页）

- **流程选择**：「产品上架审批流」面板左侧为流程列表：置顶「默认流程」，其下为各供应商独立流程（显示供应商名称、节点数、在途数，存在 `issues` 时标红并在悬停时说明）；顶部提供供应商名称搜索与「新建供应商流程」按钮。右侧为选中流程的流程图编辑器（沿用 §8.2 的点击节点编辑交互）。
- **总开关**：启用开关只在默认流程上显示，文案为「启用审批流（关闭后全部提交自动免审上架，含供应商独立流程）」；总开关关闭时，供应商流程只读并提示「总开关已关闭，当前全部免审」。
- **新建供应商流程**：弹窗选择供应商（已有独立流程或已停用的供应商不可选），默认勾选「复制默认流程的节点」；确认后打开该流程编辑。供应商流程右上角提供「删除流程」，二次确认说明「删除后该供应商的新提交回到默认流程，在途批次不受影响」。
- **节点配置框**：在「审核角色」下方新增「审核人员」多选（可搜索），候选项为所选角色下的在职成员，占位文案「不选则该角色全部成员可审批」；切换角色时清空已选人员；已失效人员以红色标签展示并阻止保存，提示移除。
- **流程图节点卡片**：副标题显示「项目运营 · 全部 2 人」或「项目运营 · 指定 张三、李四」（超过 2 人显示「指定 张三等 3 人」）。
- **在途批次监控与转交**：列表新增「适用流程」列（默认流程 / 供应商名称），「当前节点」列展示派发方式；`fallback` 状态标出「指定人员已失效」。转交弹窗在接收角色下方增加可选的「指定人员」多选，规则同节点配置。
- **产品审核工作台**：「节点与状态」列在角色后展示指定人员（如「运营审核（项目运营 · 指定 张三等 2 人）」），只有可审批的人看到「进入批次审核 / 整批通过 / 整批驳回」，依据接口返回的 `can_review` 渲染。

### 10.8 验收用例

1. **流程匹配**：供应商 A 有独立 2 级流程、供应商 B 没有：A 提交走 2 级独立流程，B 提交走默认流程，运营方代 A 导入的产品走默认流程。
2. **指定人员**：节点指定张三、李四：两人在「待我审核」中可见并可审批，同角色的王五不可见，直接调用审批接口返回 `403 WORKFLOW_TASK_NOT_ASSIGNED`；侧边栏待办数与列表一致。
3. **角色边界**：张三被移出该角色后，即使仍在指定名单中也看不到、不能审批该任务。
4. **失效兜底**：指定人员全部离职后，在途任务 `assignee_mode` 变为 `fallback`，该角色全部成员可审批；配置列表与在途监控显示「指定人员已失效」。
5. **总开关**：关闭默认流程开关后，供应商 A 提交也自动免审上架；重新开启后 A 恢复走独立流程。
6. **在途隔离**：A 的批次在审期间修改或删除 A 的独立流程，原批次按快照继续流转；之后的新提交按新配置或默认流程。
7. **供应商停用**：供应商 A 停用后其独立流程不参与匹配，恢复后自动生效。
8. **转交换人**：同角色内把指定人员从张三改为李四可转交成功；角色与人员都不变返回 `REASSIGN_NO_CHANGE`。
9. **校验拦截**：指定不在该角色内的成员、已停用成员或绑定供应商的账号，保存与转交均返回 `WORKFLOW_APPROVER_INVALID`；同一供应商重复新建返回 `WORKFLOW_SCOPE_DUPLICATE`；删除默认流程返回 `WORKFLOW_DEFAULT_UNDELETABLE`。

### 10.9 上下游影响

- **后端**：`workflow` 域（模型、迁移、`DefinitionService`、`start_instance`、`_authorize_review`、任务列表与详情查询、转交）；`material` 域（`submit` 传入 `scope`、实现 `scope_options` / `scope_is_active` 钩子）；`identity` 域只读角色成员，不改结构。
- **契约**：按 10.6 导出 OpenAPI、重新生成 api-client、漂移检查；同步更新相关 pytest。
- **管理端**：`api/workflow.ts`、`tenant-admin/WorkflowConfig.vue`（流程列表、新建 / 删除、人员多选、转交扩展）、`ProductReviewList.vue` 与审批抽屉的节点展示；`validate-ui-contract` 校验锚点按需补充。
- **不受影响**：产品状态机、提审批次结构、`material` 写入口拦截矩阵、权限码与导航均不变。
