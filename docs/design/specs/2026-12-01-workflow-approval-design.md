# 工作流审核模块设计（产品上架审批）

- 日期：2026-12-01（2026-12-02 升级支持按模板导入批次一次性提交与审核）
- 状态：设计定稿（待评审后进入实施）
- 适用范围：后端 `apps/api/app/domains/workflow/`、`apps/api/app/domains/material/`、`apps/api/app/domains/identity/`，以及管理端 `apps/admin-web/`
- 关联规格：
  - [供应链能力扩展设计](2026-06-05-supply-chain-extension-design.md)
  - [管理端 Web 全局设计规范](2026-06-28-admin-list-page-style-spec.md)
- 交互原型：[产品上架工作流审核原型](../prototypes/2026-12-01-workflow-product-approval.html)

---

## 1. 背景与设计目标

当前系统已具备多租户 IAM 角色体系、供应商主体（`brand_parties`）以及物料产品库（单条创建与 Excel/ZIP 批量导入），但产品新建或编辑后即直接以 `status = "active"` 进入全链路（项目选品、智能算量、SketchUp 插件检索），缺少运营方的准入审核闸门。

本设计引入独立、轻量、可配置的**工作流审核模块（`workflow` 域）**，首期完整支撑**产品上架与变更重审**场景，同时为后续扩展供应商入驻、价格表变更、算量单审批等业务预留统一底座。

### 核心目标

1. **审核准入闭环**：所有新建、批量导入或编辑后的产品均先落草稿，经租户配置的审批链全部通过后方可上架并进入下游全链路。
2. **下游零侵入**：保留 `MaterialProduct.status == "active"` 配合有效期校验的既有下游查询口径，项目、算量、SU 插件无需修改查询逻辑。
3. **可配置且不过度设计**：首期支持租户按角色自由编排 1~N 级串行或签审批流，兼容系统角色（如 `project-ops`）与租户自定义角色，避免重型 BPMN 复杂度。
4. **兼顾批量作业效率**：适配单次最多 1000 行的 Excel/ZIP 模板导入，支持**按导入批次打包为 1 张批次审批单一次性提交与审核**，同时支持审核人在批次抽屉内整批一键通过、整批驳回或剔除个别异常品后其余通过。

---

## 2. 已确认的业务规则基线

| 编号 | 规则项 | 定稿口径 |
| --- | --- | --- |
| R1 | 上传初始状态 | 新建与批量导入产品均**先存为草稿**（`approval_status = "draft"`, `status = "discontinued"`），供应商或录入人补图、核对价格与有效期后再手动单条或按批次一次性提交审核。 |
| R2 | 编辑产品机制（方案 A） | 允许编辑任意草稿、已驳回及已上架产品；**编辑已上架产品保存后，自动转为草稿并暂时下架**（`approval_status = "draft"`, `status = "discontinued"`），确认后需重新提交审核通过方可恢复上架。 |
| R3 | 审批流形态 | 首期仅支持 **1~N 级按角色串行审批（同级或签）**，任一命中角色的有效成员通过即流转至下一节点；不做条件路由、并行会签与动态脚本节点。 |
| R4 | 适用对象 | **全员统一走审批流程**：不仅限于产品供应商，项目运营方及租户内部人员新建、导入、编辑产品也遵循同一套草稿 → 提交审核 → 审核通过上架的流程。 |
| R5 | 按批次提交与审核 | 通过模板导入的一批次产品支持**按批次一次性打包提交为 1 张批次审批单**（在审核工作台仅占 1 行）；审核人可直接**整批通过 / 整批驳回**，也可在批次详情抽屉中**标记驳回个别异常产品、其余一键通过**继续流转下一级或自动上架。 |

---

## 3. 架构分层与领域边界

新增独立领域目录 `apps/api/app/domains/workflow/`，与 `material` 域通过清晰的边界解耦：

```mermaid
flowchart LR
    UI["管理端 Web (admin-web)<br/>审批流配置 / 产品审核 / 产品管理"]
    WF["workflow 域<br/>定义配置 · 实例流转 · 待办任务 · 审计流水"]
    MAT["material 域<br/>产品/SKU/价格维护 · 提审守卫 · 上架回调"]
    IAM["identity 域<br/>租户 · 角色 · 成员权限校验"]
    DOWN["下游全链路<br/>projects · quantity · SU 检索"]

    UI --> WF
    UI --> MAT
    MAT -->|"发起/撤回审批"| WF
    WF -->|"同事务终态回调 (WorkflowTargetHandler)"| MAT
    WF -->|"角色与成员鉴权"| IAM
    MAT -->|"仅 status=active 且未过期可见"| DOWN
```

### 职责划分

- **`workflow` 域**：
  - 维护租户级流程模板与版本号（`workflow_definitions`、`workflow_definition_nodes`）；
  - 驱动审批实例（`workflow_instances`）、待办任务（`workflow_tasks`）状态流转与不可变审计日志（`workflow_actions`）；
  - 负责角色鉴权、并发锁控制、防自审校验、管理员转交；
  - 通过注册表 `WorkflowTargetHandler`（按 `biz_type` 分发）向业务域回调 `on_approved`、`on_rejected`、`on_withdrawn`，**不直接操作 `materials_*` 表**。
- **`material` 域**：
  - 维护产品聚合根（产品主表、SKU、价格表、标签、主图）的创建、编辑与提审前置校验；
  - 在 `approval_status == "pending"` 期间锁定全部写入口；
  - 实现 `MaterialProductListingHandler` 回调，在审批终态同事务更新 `approval_status` 与 `status`。
- **事务一致性**：工作流任务状态变更、实例终态推进与业务域回调执行在**同一个 SQLAlchemy 数据库事务**内提交，确保不出现“审批已通过但产品未上架”的脏状态。

---

## 4. 产品生命周期与状态机

### 4.1 双字段状态解耦

在 `materials_products` 表中保留现有 `status`（`ProductStatus = Literal["active", "discontinued"]`），新增 `approval_status`（`ProductApprovalStatus = Literal["draft", "pending", "approved", "rejected"]`）与 `latest_workflow_instance_id`。

| 业务展示状态 | `approval_status` | `status` | 下游可见性（项目/算量/SU） | 允许操作 |
| --- | --- | --- | --- | --- |
| 草稿 | `draft` | `discontinued` | 不可见 | 编辑、补图、删除、提交审核 |
| 待审核 | `pending` | `discontinued` | 不可见 | 查看进度、撤回（发起人）、通过/驳回（当前节点审核角色）；**锁定全部编辑** |
| 已驳回 | `rejected` | `discontinued` | 不可见 | 查看驳回原因、编辑、删除、重新提交审核 |
| 已上架 | `approved` | `active` | **可见**（配合 `valid_until` 未过期） | 手动下架；编辑（二次确认后触发方案 A 转草稿暂下架） |
| 已下架 | `approved` | `discontinued` | 不可见 | 直接恢复上架（未编辑且未过期）；编辑（转为 `draft` 需重审） |

> **UI 展示原则**：在产品管理列表中，当 `approval_status` 为 `draft` / `pending` / `rejected` 时，主状态列统一直接呈现「草稿」「待审核」「已驳回」，避免同时暴露底层 `discontinued` 造成理解混淆；仅当 `approval_status == "approved"` 时展示「已上架」或「已下架」。

### 4.2 状态流转图

```mermaid
stateDiagram-v2
    [*] --> 草稿: 单条新建 / Excel批量导入
    草稿 --> 待审核: 提交审核 (单条/批量)
    待审核 --> 草稿: 发起人撤回 (withdraw)
    待审核 --> 已驳回: 任一节点驳回 (reject, 必填原因)
    已驳回 --> 待审核: 修改后重新提交 (resubmit)
    待审核 --> 已上架: 终审节点通过 (approve → status=active)
    已上架 --> 已下架: 手动下架 (status=discontinued, 保留 approved)
    已下架 --> 已上架: 未改内容直接恢复上架 (校验未过期)
    已上架 --> 草稿: 方案A 编辑内容保存 (自动下架转草稿)
    已下架 --> 草稿: 方案A 编辑内容保存 (转草稿重审)
```

### 4.3 方案 A 编辑触发与写入口拦截矩阵

为防止通过子资源接口或批量接口绕过审核，产品聚合根下的全部写入口按产品当前状态统一收口：

| 写入接口 / 动作 | `draft` / `rejected` | `pending`（待审核） | `approved`（已上架 / 已下架） |
| --- | --- | --- | --- |
| `PATCH /materials/products/{id}`（改基础信息/类目/标签/有效期） | 直接保存 | **拦截 `409 PRODUCT_UNDER_REVIEW`** | 保存并同事务置 `approval_status="draft"`, `status="discontinued"` |
| `POST / DELETE /materials/products/{id}/primary-image`（换/删主图） | 直接保存 | **拦截 `409 PRODUCT_UNDER_REVIEW`** | 保存并同事务置 `approval_status="draft"`, `status="discontinued"` |
| `POST / PATCH / DELETE` 产品下 `MaterialSku` 及关联价格项 | 直接保存 | **拦截 `409 PRODUCT_UNDER_REVIEW`** | 保存并同事务置 `approval_status="draft"`, `status="discontinued"` |
| `POST /materials/products/batch-category`（批量设类目） | 直接保存 | 跳过并在结果明细标记失败原因 | 仅允许在显式传 `allow_reset_approved=true` 时生效（生效后转草稿下架）；默认跳过并返回提示 |
| `POST /materials/products/batch-images`（批量补图） | 直接保存 | 跳过并在结果明细标记失败原因 | 同上，默认跳过已审核产品，避免误下架线上爆款 |
| 手动上下架接口 `PATCH /materials/products/{id}/status` | **拦截 `409 PRODUCT_NOT_APPROVED`** | **拦截 `409 PRODUCT_UNDER_REVIEW`** | `approved` 状态下允许在 `active` 与 `discontinued` 间切换（上架时校验未过期） |

> **历史算量单保护**：已上架产品因编辑触发暂下架后，仅影响新项目选品与 SU 检索；已落库的项目物料清单与算量单保留原记录快照，不受影响。

### 4.4 存量数据迁移策略

执行数据库迁移脚本时，按以下规则一次性回填既有 `materials_products` 记录：
- `status == "active"` 且 `deleted_at IS NULL` → `approval_status = "approved"`
- `status == "discontinued"` 且 `deleted_at IS NULL` → `approval_status = "draft"`
- 已软删除记录 → `approval_status = "draft"`

---

## 5. 数据模型设计

所有新增工作流表均继承 `TenantScopedBase`（自带 `id`、`tenant_id`、`created_at`、`updated_at`、`created_by`、`updated_by`、`deleted_at`）。

### 5.1 `materials_products` 增量字段

| 字段名 | 类型 | 约束 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `approval_status` | `String(16)` | `NOT NULL`, default `'draft'` | 审核状态：`draft` / `pending` / `approved` / `rejected` |
| `latest_workflow_instance_id` | `String(36)` | `NULL`, FK → `workflow_instances.id` | 最近一次审批实例 ID，用于关联进度与驳回原因 |
| `import_batch_id` | `String(36)` | `NULL` | 批量导入生成的批次号，便于按批查看与一键批量提审 |

索引：
- `ix_products_tenant_approval (tenant_id, approval_status)`
- `ix_products_tenant_batch (tenant_id, import_batch_id)`

### 5.2 `workflow_definitions`（审批流定义表）

| 字段名 | 类型 | 约束 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `biz_type` | `String(64)` | `NOT NULL` | 业务类型，首期为 `material_product_listing` |
| `name` | `String(128)` | `NOT NULL` | 流程名称，如“产品上架审批” |
| `description` | `Text` | `NULL` | 流程说明 |
| `version` | `Integer` | `NOT NULL`, default `1` | 配置版本号；每次节点或规则修改递增 |
| `enabled` | `Boolean` | `NOT NULL`, default `True` | 是否启用；首期启用态至少需配置 1 个有效节点 |
| `allow_self_approval` | `Boolean` | `NOT NULL`, default `False` | 是否允许发起人审批自己提交的单据（小团队/单运营租户兜底） |

约束：
- 部分唯一索引 `uq_workflow_definitions_tenant_biz (tenant_id, biz_type) WHERE deleted_at IS NULL`

### 5.3 `workflow_definition_nodes`（流程节点模板表）

| 字段名 | 类型 | 约束 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `definition_id` | `String(36)` | `NOT NULL`, FK → `workflow_definitions.id` | 所属流程定义 |
| `step_order` | `Integer` | `NOT NULL` | 串行节点序号，从 `1` 开始连续递增 |
| `name` | `String(64)` | `NOT NULL` | 节点名称，如“运营初审”“集采复审” |
| `approver_role_id` | `String(36)` | `NOT NULL`, FK → `roles.id` | 审核角色 ID（可为系统角色或本租户自定义角色） |

约束：
- `uq_workflow_def_nodes_step (definition_id, step_order) WHERE deleted_at IS NULL`
- `CheckConstraint("step_order >= 1")`

### 5.4 `workflow_instances`（审批实例表）

单品提审与批次提审统一映射为 1 条 `workflow_instances` 记录，通过 `target_type` 区分单品还是批次，具体包含的产品清单由 §5.5 `workflow_instance_items` 承载：

| 字段名 | 类型 | 约束 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `definition_id` | `String(36)` | `NOT NULL`, FK → `workflow_definitions.id` | 关联流程定义 |
| `definition_version` | `Integer` | `NOT NULL` | 提审瞬间固化的流程版本号 |
| `biz_type` | `String(64)` | `NOT NULL` | 业务类型（`material_product_listing`） |
| `target_type` | `String(64)` | `NOT NULL` | 目标类型：`material_product`（单品）或 `material_import_batch`（导入批次） |
| `target_id` | `String(36)` | `NOT NULL` | 单品为 `product_id`，批次为 `import_batch_id`（若为手动多选打包则为新生成的 `batch_id`） |
| `batch_id` | `String(36)` | `NULL` | 批次号（批次提审时与 `target_id` 一致；单品提审可记录其原导入批次号） |
| `source_party_id` | `String(36)` | `NULL`, FK → `brand_parties.id` | 发起产品所属供应商 ID（运营自建无供应商时为空） |
| `title` | `String(255)` | `NOT NULL` | 实例标题，单品如“诺贝尔瓷砖 - 雅士白抛釉砖”，批次如“诺贝尔瓷砖 模板导入批次 BATCH-xxx（共 45 款）” |
| `item_count` | `Integer` | `NOT NULL`, default `1` | 本次提审包含的产品总数 |
| `pending_item_count` | `Integer` | `NOT NULL`, default `1` | 当前仍在审的产品数（初审部分剔除后动态递减） |
| `approved_item_count` | `Integer` | `NOT NULL`, default `0` | 终审已通过上架的产品数 |
| `rejected_item_count` | `Integer` | `NOT NULL`, default `0` | 审批过程中被剔除/驳回的产品数 |
| `status` | `String(16)` | `NOT NULL`, default `'pending'` | `pending` / `approved`（全部或部分通过终审） / `rejected`（整批驳回或全部明细被剔除） / `withdrawn` / `cancelled` |
| `current_step_order` | `Integer` | `NOT NULL`, default `1` | 当前停留的节点序号 |
| `total_steps` | `Integer` | `NOT NULL` | 总节点数（提交时固化） |
| `applicant_id` | `String(36)` | `NOT NULL`, FK → `identity_users.id` | 提审人用户 ID |
| `submitted_at` | `DateTime(tz)` | `NOT NULL` | 提交时间 |
| `completed_at` | `DateTime(tz)` | `NULL` | 终态时间（通过/驳回/撤回） |
| `reject_reason` | `Text` | `NULL` | 整批驳回或单品驳回原因摘要 |
| `payload_snapshot_json` | `JSON` | `NOT NULL` | 提审瞬间节点链快照与批次元数据（导入文件名、品牌摘要等） |

索引：
- `ix_workflow_instances_tenant_status (tenant_id, status, submitted_at)`
- `ix_workflow_instances_tenant_batch (tenant_id, batch_id)`
- `ix_workflow_instances_tenant_party (tenant_id, source_party_id)`

### 5.5 `workflow_instance_items`（审批实例明细表）

承载每张审批单所覆盖的 1~N 款产品及其独立审核结果，支撑“整批提交、整批审批、个别剔除驳回”：

| 字段名 | 类型 | 约束 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `instance_id` | `String(36)` | `NOT NULL`, FK → `workflow_instances.id` | 所属审批实例 |
| `product_id` | `String(36)` | `NOT NULL`, FK → `materials_products.id` | 关联产品 ID |
| `item_status` | `String(16)` | `NOT NULL`, default `'pending'` | `pending`（在审） / `approved`（终审通过已上架） / `rejected`（驳回/剔除） / `withdrawn`（随单撤回） |
| `reject_reason` | `Text` | `NULL` | 该产品被驳回或剔除的具体原因 |
| `handled_step_order` | `Integer` | `NULL` | 终态判定发生的节点序号（如第 1 级剔除或第 2 级终审通过） |
| `handled_by` | `String(36)` | `NULL`, FK → `identity_users.id` | 判定人 |
| `handled_at` | `DateTime(tz)` | `NULL` | 判定时间 |
| `product_snapshot_json` | `JSON` | `NOT NULL` | 提审瞬间该产品的名称、型号、品牌、规格、单价、有效期、主图快照 |

约束与索引：
- **防同一产品重复在途**：部分唯一索引 `uq_workflow_instance_items_active_product (tenant_id, product_id) WHERE item_status = 'pending' AND deleted_at IS NULL`（从数据库层保证同一产品同时只能处于 1 张单品或批次在途审批单内）
- `uq_workflow_instance_items_inst_prod (instance_id, product_id)`
- `ix_workflow_instance_items_inst_status (instance_id, item_status)`

### 5.6 `workflow_tasks`（待办任务表）

| 字段名 | 类型 | 约束 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `instance_id` | `String(36)` | `NOT NULL`, FK → `workflow_instances.id` | 所属审批实例 |
| `step_order` | `Integer` | `NOT NULL` | 节点序号 |
| `node_name` | `String(64)` | `NOT NULL` | 节点名称快照 |
| `assignee_role_id` | `String(36)` | `NOT NULL`, FK → `roles.id` | 当前节点审核角色 ID（可经管理员转交更新） |
| `status` | `String(16)` | `NOT NULL`, default `'pending'` | `pending` / `approved` / `rejected` / `cancelled` |
| `handled_by` | `String(36)` | `NULL`, FK → `identity_users.id` | 实际审批人 |
| `handled_at` | `DateTime(tz)` | `NULL` | 审批完成时间 |
| `comment` | `Text` | `NULL` | 审批意见（通过选填，驳回必填） |

索引：
- `ix_workflow_tasks_role_status (tenant_id, assignee_role_id, status, created_at)`
- `ix_workflow_tasks_handler (tenant_id, handled_by, handled_at)`
- `ix_workflow_tasks_instance (instance_id, step_order)`

### 5.7 `workflow_actions`（不可变审计流水表）

| 字段名 | 类型 | 约束 / 默认值 | 说明 |
| --- | --- | --- | --- |
| `instance_id` | `String(36)` | `NOT NULL`, FK → `workflow_instances.id` | 所属审批实例 |
| `task_id` | `String(36)` | `NULL`, FK → `workflow_tasks.id` | 对应节点任务（submit/withdraw 为空） |
| `action` | `String(32)` | `NOT NULL` | `submit` / `resubmit` / `approve` / `reject` / `withdraw` / `reassign` |
| `actor_id` | `String(36)` | `NOT NULL`, FK → `identity_users.id` | 操作人用户 ID |
| `actor_name_snapshot` | `String(128)` | `NOT NULL` | 操作人显示名快照 |
| `actor_role_snapshot` | `String(128)` | `NULL` | 操作时命中角色名快照 |
| `comment` | `Text` | `NULL` | 备注/审批意见/转交原因 |

### 5.8 默认初始化与配置版本号隔离

1. **租户默认种子**：在 `identity/seed.py` 及新建租户逻辑中，自动为租户创建 `biz_type = "material_product_listing"` 的默认流程，包含 1 个节点（`step_order = 1`, `name = "运营审核"`, `approver_role_id = <project-ops role id>`），`enabled = True`, `allow_self_approval = False`。
2. **在途单据隔离**：提审创建 `workflow_instances` 时，将全部待走节点列表写入 `payload_snapshot_json.nodes` 并生成第 1 节点 `workflow_tasks`。后续管理员修改流程配置时递增 `definition.version`，新提交的申请走新流程，**已在途的审批实例按提交时固化的节点链继续走完**。

---

## 6. 权限模型、核心校验与防坑设计

### 6.1 新增权限码（注册至 `identity/seed.py`）

| 权限码 | 作用域 | 权限目录分组 | 所需模块 | 默认授权角色 | 说明 |
| --- | --- | --- | --- | --- | --- |
| `workflow:config:manage` | `tenant` | 系统设置 (`system`) | 公共基础权限 | `tenant-admin` | 配置租户审批流节点、角色绑定、自审开关及在途任务转交 |
| `material:product:review` | `tenant` | 物料中心 (`material`) | `material` | `project-ops` | 访问「产品审核」页面，查看并审批流转至本人所属角色的待办任务 |

> `apps/api/app/domains/identity/modules.py` 中 `required_modules_for_permission` 保持 `material:` 前缀对应 `material` 模块；`workflow:config:manage` 归属 `system`，不依赖额外模块开关。

### 6.2 审批鉴权与业务防线

1. **双保险鉴权**：
   - 执行 `approve` / `reject` 时，必须同时满足：① 当前主体拥有 `material:product:review` 权限；② 当前租户成员（`TenantMembership`）关联的有效角色集合包含 `task.assignee_role_id`。
2. **防自审与小团队兜底**：
   - 默认校验 `subject.identity_user_id != instance.applicant_id`，命中返回 `403 SELF_APPROVAL_NOT_ALLOWED`。
   - 若租户成员极少（如仅有 1 名运营），`tenant-admin` 可在审批流配置页开启 `allow_self_approval = True` 放行自审。
3. **角色有效性检查与防卡死转交**：
   - 保存流程配置时校验：至少保留 1 个节点；每个节点的 `approver_role_id` 必须是本租户可用角色（系统租户角色或本租户自定义角色），且该角色在本租户下**至少存在 1 名启用态成员**；若为 0 人直接阻止保存并提示分配成员。
   - 若审批流运行期间某角色成员全部停用或离职，`tenant-admin`（持 `workflow:config:manage`）可在审核列表“全部记录”中对卡住的 `pending` 任务执行 **转交（`reassign`）** 到其他有效角色，并记录 `workflow_actions`。
4. **并发防重**：
   - 同一角色多名运营同时审批同一待办时，服务端先对 `workflow_tasks` 行加行锁（`SELECT ... FOR UPDATE`），校验 `task.status == "pending"`，再推进下一节点或终审上架；后到的并发请求收到 `409 TASK_ALREADY_HANDLED`。
5. **有效期联动校验**：
   - 提审时若 `is_product_expired(product.valid_until)` 为真，拦截并返回 `400 PRODUCT_EXPIRED_CANNOT_SUBMIT`；
   - 终审节点点击“通过”时再次校验未过期，若审批期间已过期则阻止上架并提示驳回让供应商更新有效期。
6. **供应商数据隔离**：
   - 供应商账号（`resolve_catalog_owner` 返回 `owner_party_id`）只能对自己归属品牌下的产品及导入批次调用 `submit-review`、`batch-submit-review` 与 `withdraw`，且只能查看自己发起或归属本供应商的审批实例进度，不可越权访问他人实例。
7. **批次提交与部分剔除流转规则**：
   - **按批次提交**：调用批次提审时，将目标批次下所有状态为 `draft` / `rejected` 且未过期的产品打包为 **1 张批次审批单**（单次上限 1000 条，与模板导入上限对齐）；若批次中存在已过期产品，直接返回异常列表并拦截提交，避免带着过期品进审。
   - **多级审批中的部分剔除**：任意节点审批人执行“通过”时可附带个别需要驳回的产品及原因——被剔除的产品**立即**更新为 `item_status = "rejected"`、`product.approval_status = "rejected"`（发起人可立刻整改并重提），其余仍为 `pending` 的产品随同一批次实例继续流转至下一节点（下一级只需审剩余在审明细）；若终审节点通过，全部剩余 `pending` 产品同事务置 `approved` + `active` 上架；若所有明细均被剔除，则实例直接终态 `rejected`，不再流转后续节点。
   - **批次撤回**：发起人撤回在途批次实例时，仅将当前仍为 `pending` 的明细与对应产品退回 `draft`，此前节点已单独剔除驳回的产品保持 `rejected` 状态不受影响。

---

## 7. API 契约设计

所有接口归属 `/api/v1` 前缀，需租户级 JWT 鉴权，并纳入 OpenAPI 导出与 `@tonycc/api-client` 类型生成。

### 7.1 审批流配置接口（`workflow:config:manage`）

| 方法与路径 | 说明 | 核心请求 / 响应 |
| --- | --- | --- |
| `GET /api/v1/workflows/definitions/{biz_type}` | 获取流程定义与可选角色列表（含各角色当前有效人数） | 返回 `id`, `version`, `enabled`, `allow_self_approval`, `nodes[]`, `available_roles[]` |
| `PUT /api/v1/workflows/definitions/{biz_type}` | 更新流程节点与开关（版本号 +1） | 入参：`enabled`, `allow_self_approval`, `nodes: [{name, approver_role_id}]` |

### 7.2 提审与撤回接口（产品写权限 + 归属校验）

| 方法与路径 | 说明 | 核心请求 / 响应 |
| --- | --- | --- |
| `POST /api/v1/materials/products/{product_id}/submit-review` | 单条产品提交/重新提交审核 | 校验状态为 `draft`/`rejected` 且未过期；生成 1 张单品 `WorkflowInstanceResponse`（`target_type="material_product"`） |
| `POST /api/v1/materials/import-batches/{batch_id}/submit-review` | **按模板导入批次一次性提交审核** | 自动收集该导入批次下全部 `draft`/`rejected` 产品（也支持传入子集 `product_ids`）打包为 **1 张批次审批单**（`target_type="material_import_batch"`）；若有已过期等不合规产品返回明细错误列表并拦截 |
| `POST /api/v1/materials/products/batch-submit-review` | 勾选多款产品打包提交审核 | 入参：`product_ids: list[str]`（上限 1000）、`title?: str`；将勾选的合规产品打包为 **1 张批次审批单**提交，返回 `WorkflowInstanceResponse` |
| `POST /api/v1/workflows/instances/{instance_id}/withdraw` | 发起人撤回在途单品或整批审批 | 校验当前人为 `applicant_id` 且状态 `pending`；实例内所有仍在审产品退回 `draft` |

### 7.3 审核待办与审批动作接口（`material:product:review` / 转交需 `workflow:config:manage`）

| 方法与路径 | 说明 | 核心请求 / 响应 |
| --- | --- | --- |
| `GET /api/v1/workflows/tasks` | 审核工作台列表（每张单品/批次审批单占 1 行） | 查询参数：`tab=pending\|handled\|all`, `biz_type`, `target_type`, `source_party_id`, `batch_id`, `keyword`, `page`, `page_size`；返回 `item_count`、`pending_item_count`、`rejected_item_count` 及各 Tab 计数 |
| `GET /api/v1/workflows/instances/{instance_id}` | 审批实例详情（抽屉展示用） | 返回实例摘要、节点进度条、完整 `actions[]` 时间轴，以及 `items[]`（该审批单包含的 1~N 款产品快照、各自 `item_status` 与 `reject_reason`，批次单支持前端按关键字与状态筛选） |
| `POST /api/v1/workflows/tasks/{task_id}/approve` | 单品通过 / **整批通过** / **部分剔除后其余通过** | 入参：`comment?: str`, `rejected_items?: [{product_id, reason}]`；不传 `rejected_items` 时整批一次性通过并流转下一级或全量上架；传入 `rejected_items` 时同事务驳回指定产品、其余通过流转 |
| `POST /api/v1/workflows/tasks/{task_id}/reject` | 单品驳回 / **整批驳回** | 入参：`comment: str`（非空校验）；实例终态 `rejected`，当前全部仍在审产品统一置 `rejected` |
| `POST /api/v1/workflows/tasks/batch-action` | 勾选多张审批单批量通过/驳回 | 入参：`task_ids: list[str]`, `action: "approve"\|"reject"`, `comment?: str`（驳回必填）；逐单事务处理并返回 `succeeded[]` / `failed[]` |
| `POST /api/v1/workflows/tasks/{task_id}/reassign` | 管理员转交在途待办 | 入参：`assignee_role_id: str`, `comment: str` |

### 7.4 物料产品响应增量字段

`ProductResponse`（及列表项）新增只读字段：
- `approval_status: "draft" | "pending" | "approved" | "rejected"`
- `latest_workflow_instance_id: string | null`
- `current_approval_node_name: string | null`（`pending` 时透出当前卡在哪一级节点）
- `latest_reject_reason: string | null`（`rejected` 时透出末次驳回原因）
- `import_batch_id: string | null`

### 7.5 契约影响面

- 后端修改 `ProductResponse` 为向后兼容的**增量字段**（不删除、不改名既有字段）；
- 需执行 `uv run python scripts/export_openapi.py`、重新生成 `packages/api-client` 并运行 `npm run check:openapi-drift`；
- 小程序独立仓库 `wangjia-sh-app` 不受破坏性影响。

---

## 8. 管理端页面与交互设计

严格遵循 [管理端 Web 全局设计规范](2026-06-28-admin-list-page-style-spec.md)，复用 `SupplyLayout`、`styles.css` Token 与列表页骨架。完整可交互原型见：[产品上架工作流审核原型](../prototypes/2026-12-01-workflow-product-approval.html)。

### 8.1 左侧导航扩展（同步更新 `identity/navigation.py` 与 `SupplyLayout.vue`）

| 菜单分组 | 新增菜单项 | 路由路径 | 权限要求 | 说明 |
| --- | --- | --- | --- | --- |
| 物料中心 (`group:material`) | **产品审核** | `/supply/materials/reviews` | `material:product:review` | 紧邻「产品管理」下方，展示待我审核徽标计数 |
| 系统设置 (`group:system`) | **审批流配置** | `/supply/settings/workflows` | `workflow:config:manage` | 紧邻「角色管理」附近，配置租户审批链 |

### 8.2 页面 1：系统设置 → 审批流配置 (`/supply/settings/workflows`)

- **布局**：`.ops-page` + 顶部说明/错误提示 + `.content-panel` 流程卡片。
- **核心交互**：
  - 顶部栏展示流程名称（产品上架审批）、当前版本号（如 `v2`）、启用状态，以及「允许发起人自审」开关。
  - **节点编排区**：可视化串行步骤条（提交申请 → 第 1 级 → 第 2 级 → 自动上架），下方为可编辑节点列表：
    - 每行支持填写节点名称、下拉选择审核角色（自动显示该角色当前在职人数；0 人角色高亮红色警告）；
    - 支持上移、下移、删除节点（至少保留 1 级）与「新增审批节点」。
  - 点击「保存配置」弹出简要影响说明（“保存后生成新版本，已在途审批单仍按原流程完成”），保存成功刷新版本号。

### 8.3 页面 2：物料中心 → 产品审核 (`/supply/materials/reviews`)

- **布局**：严格按 `ListPage.template.vue` 骨架：
  - `.content-panel.filter-panel`：顶部 `.status-tabs`（`待我审核` / `我已审核` / `全部记录` 及实时计数）+ `.filter-bar`（关键词搜索、申请类型「全部 / 批次申请 / 单品申请」、供应商下拉筛选、导入批次筛选、查询/重置）。
  - 选中待办行时，在表格顶部出现紧凑批量工具栏（`已选 N 张审批单` + `批量通过` + `批量驳回`）。
  - **表格列**（每张单品或批次审批单仅占 **1 行**）：复选框（仅 `待我审核` 启用）、申请内容（单品显示缩略图+名称/型号；批次显示 `[批次 · 共 N 款]` 徽章、批次标题、批次号与代表产品摘要）、数量与价格/明细概要、供应商/提交人、当前节点与进度（如 `1/2 运营初审`，含已剔除计数提示）、提交时间、操作（`审核详情` / `整批通过`或`通过` / `整批驳回`或`驳回`；`tenant-admin` 在全部记录中额外可见「转交」）。
- **右侧审核抽屉（单品 `640px` / 批次 `760px`）**：
  - 顶部状态横幅 + 横向审批步骤进度条；
  - 单品申请展示产品资料快照卡片；**批次申请展示可搜索的产品明细列表**（缩略图、名称/型号、规格/单价、有效期、当前明细状态），当前节点审核人可在每行直接点击「标记驳回」并填写该产品的驳回原因（可随时取消标记）；
  - 完整审批记录时间轴（提交、各级整批/部分通过与驳回意见、转交记录与时间）；
  - 底部固定操作栏（仅当前节点有权限且非自审拦截时展示）：审批意见输入框、`整批驳回`（危险按钮，校验必填原因）、主按钮动态显示为 **`整批通过（全部 N 款）`** 或 **`提交结果（通过 X 款，驳回 Y 款）`**。

### 8.4 页面 3：物料中心 → 产品管理改造 (`/supply/materials/products`)

- **导入批次快捷提交横条**：模板批量导入完成或存在含草稿/已驳回产品的导入批次时，列表顶部提供按批次聚合的快捷操作条（展示批次号、可提审产品数，提供「查看该批次」与 **「按批次一次性提交审核」** 按钮，一键打包生成 1 张批次审批单）。
- **新增状态筛选**：状态下拉/Tab 支持按「全部 / 草稿 / 待审核 / 已驳回 / 已上架 / 已下架」筛选。
- **列表新增展示**：
  - 状态列按 §4.1 展示清晰色标标签；`pending` 显示当前节点名及所属批次申请提示；`rejected` 悬浮或下方一行小字展示驳回原因。
  - 支持多选草稿/已驳回产品点击顶部「打包提交审核（1 张批次单）」。
- **行操作与弹窗联动**：
  - `draft` / `rejected`：编辑、提交审核、删除；
  - `pending`：查看进度（打开所属单品或批次只读抽屉）、撤回（若归属批次单，明确提示“将撤回整批在途申请”）；隐藏/禁用编辑与删除；
  - `approved`（已上架）：编辑（打开编辑弹窗顶部显示黄色提示条，保存时二次确认“保存后将转为草稿并暂下架，需重新审核后上架”）、手动下架；
  - `approved`（已下架）：直接恢复上架、编辑（提示编辑后需重审）。

---

## 9. 验收矩阵与分阶段演进

### 9.1 核心验收用例

1. **草稿与全员提审**：供应商新建/批量导入、运营方新建产品后均落 `draft` + `discontinued`，下游项目选品与 SU 检索不可见。
2. **多级串行流转**：配置 2 级节点（项目运营 → 集采复审）后，第 1 级通过后产品仍为 `pending` + `discontinued`，任务自动进入第 2 级角色待办；第 2 级通过后产品自动变为 `approved` + `active`，下游立即可见。
3. **驳回与重提**：任意节点驳回必须填写原因，实例终态 `rejected`，发起人可见原因、编辑修改并重新提交后开启新审批实例，历史记录完整保留。
4. **方案 A 编辑重审**：编辑已上架产品（改基础信息/换主图/改 SKU/改价格）保存后自动变为 `draft` + `discontinued`，重新提审通过后恢复上架（不影响同批次其他已上架产品）。
5. **按批次一次性提交与整批/部分剔除审核**：模板导入 10 款产品先落草稿，点击「按批次一次性提交审核」生成 **1 张批次审批单**（审核工作台仅占 1 行）；第 1 级运营在批次抽屉内标记驳回 2 款、其余 8 款一键通过，被驳回 2 款立即退回 `rejected` 可整改重提，剩余 8 款流转第 2 级；第 2 级点击「整批通过（8 款）」后 8 款同时上架。
6. **并发与防自审**：两名同角色运营并发通过同一任务仅 1 人成功；关闭自审开关时发起人无法审批自己的单据；开启开关后允许审批；在途审批期间修改流程配置不影响已提交单据。

### 9.2 后续演进路线

- **Phase 1（本期范围）**：落地上述完整后端模型、API、OpenAPI 契约与管理端 3 个页面，完成产品上架与编辑重审闭环。
- **Phase 2（治理与通知增强）**：接入现有 `domains/outbox` 推送站内待办角标或企业微信/邮件提醒；支持审批超时提醒；按业务需要评估是否将方案 A 升级为“变更草稿先审后生效（字段级 Diff）”。
- **Phase 3（横向复用）**：直接复用 `workflow` 引擎接入供应商入驻审核、价目表审核、算量单审批等新 `biz_type`，届时按需补充条件路由或会签能力。
