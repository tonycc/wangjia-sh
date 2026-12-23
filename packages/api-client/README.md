# @tonycc/api-client

AI 装修渲染平台的版本化 API 契约包。包内只包含：

- `openapi.json`：由 FastAPI 后端导出的 OpenAPI 契约。
- `src/generated/schema.d.ts`：由 `openapi-typescript` 生成的 TypeScript 类型。

不包含任何密钥、后端实现或运行时逻辑；消费方应以 `import type` 方式引用。

## 0.62.0 本地候选合同（C 端网站人机验证配置，未发布）

新增 `GET /api/v1/plan-web/auth/captcha`，返回人机验证的公开 `app_id`，本地环境为空。纯新增接口。

## 0.61.0 本地候选合同（C 端网站户型与方案，未发布）

- 新增 `/api/v1/plan-web/floorplans/*`、`layout-seeds/{structure_snapshot_id}` 与 `furniture-catalog`：搜索、导入户型，读取运营布局和家具目录。导入不接收户型摘要，响应不含 `raw_snapshot_url`
- 新增 `/api/v1/plan-web/plans` 与 `/plans/{plan_id}`：保存、打开和删除用户方案。保存时带 `expected_version`，不一致返回 `409 PLAN_VERSION_CONFLICT`；内容相同的重试返回当前版本
- 错误正文均为 `{ code, message }`，`message` 可直接展示；`429` 和名额已满的 `503` 带 `Retry-After`
- 纯新增接口，小程序和管理端不受影响

## 0.60.0 本地候选合同（C 端网站账号与登录，未发布）

- 新增 `/api/v1/plan-web/auth/*` 与 `/api/v1/plan-web/me`：手机号验证码登录、退出和注销。会话只写入 `HttpOnly` Cookie，响应中不返回 token；`PLAN_WEB_ENABLED` 关闭时整组返回 `404`
- 新增 `POST /api/v1/admin/users/search`，服务端分页和搜索，关键字放在正文中；`GET /api/v1/admin/users` 标记为弃用，保留一个版本
- **破坏性**：`GET /api/v1/admin/users/{user_id}` 的 `openid` 可空，网站注册的用户没有微信身份。只有管理端使用
- 小程序接口不变

## 0.59.0 本地候选合同（3D 家具目录返回更换后的类别，未发布）

`PlanFurniture3DAssetCatalogItem` 新增可选字段 `replace_category`：家具更换为该 3D 资产后所属的编辑器类别，`null` 表示没有对应类别，不能用于更换。出图与 `POST /api/v1/plan-furniture-models` 对 `asset:<id>` 指定的资产校验类别，与家具类别不符时改为自动挑选。纯新增可选响应字段，旧客户端不受影响。本版本尚未发布。

## 0.55.0 本地候选合同（内置 29 类 2D 家具同步入库，未发布）

- `PlanFurnitureItemView` 与 `PlanFurnitureCatalogItem` 新增 `source_kind`（`builtin` / `custom`）；`PlanFurnitureItemView` 新增 `has_custom_image`。内置家具默认使用参数化矢量线稿，其 `image_url` / `image_object_path` / `image_content_hash` / `image_byte_size` / `image_width_px` / `image_height_px` 为可选可空字段，运营上传图片覆盖后填充，清空可恢复默认线稿。
- `GET /api/v1/admin/plan-furniture` 新增可选查询参数 `source_kind`；内置 29 类自动幂等入库（含 `rug` 地毯），禁止删除（`409 PLAN_FURNITURE_BUILTIN_UNDELETABLE`）与修改类别（`409 PLAN_FURNITURE_BUILTIN_CATEGORY_LOCKED`）。
- 小程序端 `GET /api/v1/plan-furniture-catalog` 返回全部已发布的内置与自定义 2D 家具，未覆盖图片的内置项 `image_url` 为 `null`，小程序沿用内置参数化符号。本版本尚未发布。

## 0.54.0 本地候选合同（后台 2D 家具库、3D 显式绑定与小程序 2D 目录，未发布）

- 新增管理端 2D 家具库接口（`/api/v1/admin/plan-furniture`，租户隔离 + `render` 模块 + `design_asset:*` 权限）：列表查询、类别字典（`/categories`）、已发布画布目录（`/published-catalog`）、透明 PNG/WebP 图片上传预处理（`/image-uploads`）、创建/编辑/发布/下线/软删除。
- 新增 C 端小程序只读目录接口 `GET /api/v1/plan-furniture-catalog`（需用户登录，按当前小程序租户返回已发布自定义 2D 家具，含 `preset_id`、`resize_mode` 与 768px 透明 WebP 签名 URL）。
- `PlanFurnitureModelItem` 新增可选字段 `preset_id`（`custom:PF-*` 命中时优先钉定关联的已发布 3D 资产，未关联或下架时平滑回退自动匹配）。纯新增路径与可选字段，旧请求与小程序旧版本不受影响。本版本尚未发布。

## 0.53.0 本地候选合同（运营户型布局种子支持空间名称覆盖，未发布）

- `PlanLayoutSeed`（`GET/PUT /api/v1/ops/plan-layouts/{structure_snapshot_id}` 与 `GET /api/v1/plan-layout-seeds/{structure_snapshot_id}`）新增可选字段 `rooms`（`Record<string, PlanRoomOverride> | null`，含 `name` 与 `type`），用于持久化运营端调整后的空间名称与用途（如将卧室改为书房）。
- C 端 `GET /api/v1/plan-layout-seeds/{structure_snapshot_id}` 未改名时不输出 `rooms` 键，纯新增可选字段，旧数据与小程序旧版本不受影响。本版本尚未发布。

## 0.52.0 本地候选合同（菜单管理与一级菜单排序，未发布）

- `NavigationResponse`（`GET/PUT /api/v1/identity/tenants/{tenant_id}/navigation`）新增可选字段 `group_order`（一级菜单排序列表），且 `entries` 按生效的一级菜单顺序返回；`UpdateNavigationRequest` 新增可选字段 `group_order`（不传保留既有顺序，传空数组 `[]` 恢复系统默认顺序）。
- 非法分组键返回 `400 UNKNOWN_NAVIGATION_GROUP`，重复分组键返回 `400 INVALID_NAVIGATION_GROUP_ORDER`。
- 纯新增可选字段，旧请求与小程序端不受影响。本版本尚未发布。

## 0.51.0 本地候选合同（产品编辑支持更新价格，未发布）

- `ProductUpdate`（`PATCH /api/v1/supply/materials/products/{product_id}`）新增可选字段 `price`（非负十进制，最多两位小数，可为 `null`）：传数值时更新或补建该产品自动生成的初始价目表价格；运营管理员显式传 `null` 清空初始价格，供应商传 `null` 返回 `422 PRICE_REQUIRED`。
- 纯新增可选请求字段，旧请求与小程序端不受影响。本版本尚未发布。

## 0.50.0 本地候选合同（供应商独立审批流程与节点指定审批人，未发布，含破坏性变更）

- **破坏性变更**：删除 `GET/PUT /api/v1/workflows/definitions/{biz_type}`，改为 `GET /api/v1/workflows/definitions`（流程列表与 `master_enabled` 免审总开关）、`GET /api/v1/workflows/definitions/scope-options`（可配置独立流程的供应商）、`POST /api/v1/workflows/definitions`（新建供应商独立流程）、`GET/PUT/DELETE /api/v1/workflows/definitions/{definition_id}`。
- **破坏性变更**：转交错误码 `REASSIGN_SAME_ROLE` 改为 `REASSIGN_NO_CHANGE`（同角色更换指定人员允许转交）。
- `WorkflowNodeInput` 与 `ReassignTaskRequest` 新增可选 `approver_user_ids` / `assignee_user_ids`（在审核角色内指定审批人，最多 20 人）；`UpdateWorkflowDefinitionRequest.enabled` 改为可选（仅默认流程可修改）。
- `WorkflowDefinitionResponse` 新增 `master_enabled`、`scope`；节点新增 `approver_users`；可选角色新增 `members`。
- `WorkflowInstanceSummary` 新增 `assignee_mode`（`role`/`users`/`fallback`）、`current_assignee_user_names`、`definition_scope_name`；节点进度与待办新增指定人员；操作流水新增 `detail`。
- 新增错误码：`403 WORKFLOW_TASK_NOT_ASSIGNED`、`404 WORKFLOW_DEFINITION_NOT_FOUND`、`400 WORKFLOW_APPROVER_INVALID`（`detail.users` 列出不合规人员）、`409 WORKFLOW_SCOPE_DUPLICATE`、`400 WORKFLOW_SCOPE_INVALID`、`400 WORKFLOW_SCOPE_UNSUPPORTED`、`400 WORKFLOW_SCOPE_SWITCH_UNSUPPORTED`、`400 WORKFLOW_DEFAULT_UNDELETABLE`。
- 仅管理端审批流配置使用这些接口，小程序当前消费的用户端接口未变。本版本尚未发布。

## 0.49.0 本地候选合同（产品上架审批：草稿、导入批次与按批次提审，未发布）

- **状态语义变更**：`POST /api/v1/supply/materials/products` 与 `POST /api/v1/supply/materials/products/import` 新建的产品不再直接上架，统一返回 `approval_status = "draft"`、`status = "discontinued"`，需按批次提交审核、审批通过后才变为 `approved` + `active`。依赖「创建即可检索」的调用方需改为提审流程。
- `ProductResponse` 新增 `approval_status`（`draft`/`pending`/`approved`/`rejected`）、`import_batch_id`、`latest_approval_batch_id`、`latest_reject_reason`；`GET /api/v1/supply/materials/products` 新增查询参数 `approval_status`、`import_batch_id`。
- `ProductImportRequest` 新增可选 `source_filename`；`ProductImportResponse` 新增 `import_batch_id`、`import_batch_no`（0 行成功时为 `null`）。批量设类目、批量传图结果行新增可选 `error_code`。
- 新增 `GET /api/v1/supply/materials/import-batches`、`GET /api/v1/supply/materials/approval-batches`、`POST /api/v1/supply/materials/approval-batches/submit`。
- `GET /api/v1/workflows/tasks` 新增查询参数 `source_kind`、`source_party_id`。
- 产品写入口新增 `409 PRODUCT_UNDER_REVIEW`、`409 PRODUCT_APPROVED_SUPPLIER_READONLY`、`409 PRODUCT_NOT_APPROVED`、`409 PRODUCT_EXPIRED_CANNOT_LIST`；选品、SU 检索与 SKU 详情只返回已审核产品。
- 小程序当前消费的用户端接口未变。本版本尚未发布。

## 0.48.0 本地候选合同（工作流审批引擎接口，未发布）

- 新增审批流配置接口（需 `workflow:config:manage`）：`GET/PUT /api/v1/workflows/definitions/{biz_type}`，返回节点、可选审核角色（含有效成员数、是否具备审核权限、是否供应商角色）与在途数量；`GET /api/v1/workflows/instances/in-flight` 在途审批单监控；`POST /api/v1/workflows/tasks/{task_id}/reassign` 管理员转交。
- 新增审核接口：`GET /api/v1/workflows/tasks`（`tab=pending|handled|all` 与 Tab 计数）、`GET /api/v1/workflows/instances/{instance_id}`（节点进度、操作时间轴与明细）、`POST /api/v1/workflows/tasks/{task_id}/approve`（可携带 `rejected_items` 部分驳回）、`POST /api/v1/workflows/tasks/{task_id}/reject`、`POST /api/v1/workflows/tasks/batch-action`、`POST /api/v1/workflows/instances/{instance_id}/withdraw`。
- 纯新增路径，旧接口的请求和响应不变；小程序当前消费的用户端接口未变。本版本尚未发布。

## 0.47.0 本地候选合同（SU 插件项目接口、目录上级字段、算量契约完善与去重标志，未发布）

- `ProjectProductResponse`（`GET /api/v1/supply/projects/{project_id}/products` 及新增的插件项目产品接口）新增可选字段 `category_id`、`category_parent_id` 与 `category_parent_name`，用于区分不同一级目录下的同名二级目录。
- 新增专门面向 `su-plugin` 客户端的只读项目接口：`GET /api/v1/su/projects`、`GET /api/v1/su/projects/{project_id}`、`GET /api/v1/su/projects/{project_id}/products`（强校验 `client_id=su-plugin` 与 `project:read` 权限，按数据范围过滤）。
- `POST /api/v1/su/quantities`（及失败重试接口）响应正式声明 `SuQuantityIngestResponse`，在原有 `sheet_id`、`model_version_id` 基础上新增 `deduplicated` 布尔标志，明确区分新建与幂等重放；命中幂等重放时会合并更新同步记录展示元数据（`su_plugin_version`、`file_size_kb`、`design_id`、`design_name`、`checksum`、`extras`）。
- `SuQuantityPayload` 补齐单次推送条目上限（单次最多 5000 个组件、单组件最多 5000 面/5000 部品、总条目上限 50000）与编码字段长度/字符集校验（禁止控制字符与首尾空白，且同模型内 `face.code`、`part.code` 不可重复）；`SuQuantityComponent` 新增可选字段 `parent_code`、`strategy`、`confidence`。
- 纯新增路径与可选字段，旧客户端与小程序消费的用户端接口不受影响。本版本尚未发布。

## 0.44.0 本地候选合同（SU 算量推送补充同步记录元数据，未发布）

`POST /api/v1/su/quantities` 的请求体 `SuQuantityPayload` 增加 6 个可选字段：`su_plugin_version`（插件版本，最长 64 字符）、`design_id`（SU 设计 ID，最长 128 字符）、`design_name`（设计名称，最长 256 字符）、`file_size_kb`（模型文件大小 KB，非负整数）、`checksum`（模型校验值，最长 256 字符）和 `extras`（键值对，值可为任意 JSON，读取时统一转为字符串）。此前这些字段未在 schema 中声明，插件即使发送也会被丢弃，同步记录 `payload` 中对应值恒为空（`design_name` 回退为项目名）；现在会随原始 payload 保存并在同步记录中返回。纯新增可选请求字段，旧插件不发送时行为不变；但插件若此前发送了超长或类型不符的值（例如负数或小数 `file_size_kb`），现在会返回 `422`。管理端已按这些响应字段展示，无需改动；小程序当前消费的用户端接口未变。本版本尚未发布。

## 0.43.0 本地候选合同（SU 物料查询返回产品型号，未发布）

`GET /api/v1/su/materials`（以及同结构的 `GET /api/v1/supply/materials`）响应中 `items[].product` 增加可选字段 `model`（产品型号，可为 `null`）；`keyword` 查询额外匹配产品编码和产品型号。设计供应商（`design-supplier`）调用 `GET /api/v1/su/materials` 可查询本租户全库物料，产品供应商仍只看到自有品牌和产品。纯新增可选响应字段，旧请求和旧客户端不受影响；小程序当前消费的用户端接口未变。本版本尚未发布。

## 0.42.0 本地候选合同（算量直接下载导出与组件详情扩展，未发布）

新增 `POST /api/v1/supply/quantities/{sheet_id}/exports/download`，支持按 `QuantityExportCreate` 参数直接生成并下载算量导出文件（项目运营导出受价格可见性守卫约束）。算量组件与同步记录组件响应新增可选字段 `primary_image_url`、`spec`、`model`，同步记录组件响应额外新增 `unit_price`、`subtotal`。纯新增路径与可选字段，旧请求和旧客户端不受影响；管理端已同步，小程序当前消费的用户端接口未变。本版本尚未发布。

## 0.41.0 本地候选合同（项目关联设计供应商，未发布）

项目创建、更新和查询增加可选 `design_supplier_id`。不传则不关联；传 `null` 会清除已有关联。该值必须是本租户未删除的设计供应商，产品供应商返回 `422 INVALID_PROJECT`。响应增加 `design_supplier_id` 和 `design_supplier_name`。新增 `GET /api/v1/supply/projects/design-suppliers`（需 `project:read`），返回本租户设计供应商的 `id`、`name`、`status`，供新建和编辑项目时选择。旧请求仍可使用。管理端项目列表展示并可维护该关联；小程序当前消费的用户端接口未变。本版本尚未发布。

## 0.40.0 本地候选合同（供应商内部账号，未发布）

新增 `GET /api/v1/supply/my-brand-party` 和 `POST /api/v1/supply/my-brand-party/accounts`，以及同路径下账号的启用、停用和重置密码。供应商账号响应增加 `is_admin`。每家供应商只有创建时的第一个登录账号是管理员。该账号登录后才获得 `brand_party:account:own:manage`，这个权限不能写入角色。接口只操作当前管理员所属的供应商。员工调用返回 `403 NOT_SUPPLIER_ADMIN`；停用或重置自己的账号返回 `409 CANNOT_MANAGE_SELF`；账号未绑定可用供应商返回 `403 OWN_PARTY_UNBOUND`。新员工沿用该供应商的产品或设计角色，仍从「供应商」入口登录，但不能管理内部账号。管理端增加「内部账号」页面，只对管理员显示。本版本尚未发布。

## 0.39.0 本地候选合同（供应商分类，未发布）

供应商创建、更新和查询增加 `supplier_category`（`product` 产品供应商 / `design` 设计供应商）。创建时不传则默认为产品供应商；列表可用同名查询参数筛选。已有供应商在数据库迁移后归为产品供应商。响应增加该字段，旧客户端可忽略。用户列表和 `GET /api/v1/identity/me` 的 `organization_name` 对供应商登录账号返回其供应商名称；未绑定供应商、也未分配组织的成员仍为 `null`。产品供应商的登录账号使用锁定的 `brand-party` 角色。设计供应商使用独立的系统角色 `design-supplier`，初始权限与 `brand-party` 相同，可以按租户单独调整，不会改到产品供应商。分类变更时，登录账号在这两个系统角色之间切换，不改绑租户里名为「设计师」的自定义角色。设计供应商仍从「供应商」入口登录。`POST /api/v1/auth/login` 增加可选 `entry_role`（`tenant-admin`、`project-ops`、`brand-party`）。账号已有企业管理员、项目运营、产品供应商或设计供应商角色时，入口必须匹配；设计供应商匹配供应商入口。否则返回 403 `ROLE_MISMATCH`。只有自定义角色的账号不传或传任一入口都可以登录。不传该字段时行为与以前相同。管理端新建、列表和详情已同步；小程序当前消费的用户端接口未变。本版本尚未发布。

## 0.38.0 本地候选合同（当前用户所属公司，未发布）

`GET /api/v1/identity/me` 增加可选字段 `organization_name`。成员标记为总公司时返回当前租户名称；成员挂在分公司或项目公司时返回该组织名称；未分配所属公司或平台身份时为 `null`。旧请求不变，未识别该字段的客户端可忽略。管理端顶栏据此展示公司名称；小程序当前消费的用户端接口未变。本版本尚未发布。

## 0.37.0 本地候选合同（租户角色权限覆盖与移出成员，未发布）

既有 `PATCH /api/v1/identity/tenants/{tenant_id}/roles/{role_id}` 对预设角色 `project-ops` 与 `brand-party` 改为写入本租户权限覆盖，不修改全局 `role_permissions` 模板。该租户未保存覆盖时，成员仍使用全局模板。`platform-admin` 与 `tenant-admin`，以及修改任意系统角色的名称或描述，仍返回 `403 SYSTEM_ROLE_IMMUTABLE`。供应商覆盖必须正好是 `material:read` 与 `material:own:write`，否则返回 `403 SYSTEM_ROLE_PERMISSION_LOCKED`。请求和响应结构不变。

新增 `DELETE /api/v1/identity/tenants/{tenant_id}/memberships/{member_id}`（需 `tenant:member:manage`）。成功返回 204，把成员移出当前租户并撤销该成员在本租户的会话；统一身份保留，之后可以重新邀请。删除当前登录账号返回 `409 CANNOT_DELETE_SELF`；移出后不再有租户管理员时返回 `409 LAST_TENANT_ADMIN_REQUIRED`。管理端已同步调用；小程序当前消费的用户端接口未变。本版本尚未发布。

## 0.36.0 本地候选合同（客服工单，未发布）

新增登录用户自己的客服工单：`POST/GET /api/v1/support/tickets`、`GET /api/v1/support/tickets/{ticket_id}`、`POST /api/v1/support/tickets/{ticket_id}/messages`。创建请求为 `subject`（1–80 字）和 `body`（1–2000 字）。工单摘要包含 `id`、`subject`、`status`（`pending` 待回复 / `replied` 已回复 / `closed` 已关闭）、`submitter_user_id`、`submitter_display_name`、`roles`（提交时的 `{code, name}` 列表）、`created_at`、`updated_at`。详情在摘要上增加 `messages`：`id`、`author_kind`（`user` / `staff`）、`author_display_name`、`body`、`created_at`。补充消息的请求体只有 `body`；工单已关闭时再补充返回 409，错误体为 `{code, message}`。

新增运营工单（需 `support:reply`，只返回当前租户）：`GET /api/v1/admin/support/tickets`（可选查询 `status`、`role_code`）、`GET /api/v1/admin/support/tickets/{ticket_id}`、`POST /api/v1/admin/support/tickets/{ticket_id}/replies`（请求体 `body`，成功后状态为 `replied`）、`POST /api/v1/admin/support/tickets/{ticket_id}/close`（状态变为 `closed`）。用户在 `replied` 工单上补充后，状态回到 `pending`。纯新增路径，旧接口的请求和响应不变。管理端已同步调用；小程序当前消费的用户端接口未变。本版本尚未发布。

## 0.35.0 本地候选合同（组织架构与项目运营数据范围，未发布）

新增租户基础信息 `GET/PATCH /api/v1/identity/tenants/{tenant_id}/profile`。新增组织 `GET/POST /api/v1/identity/tenants/{tenant_id}/organizations` 与 `PATCH /api/v1/identity/tenants/{tenant_id}/organizations/{organization_id}`。成员、邀请和项目的请求增加可选 `headquarters`、`organization_id`，响应增加 `headquarters`、`organization_id`、`organization_name`。不传这些字段时，非项目运营调用方的行为与以前相同；项目运营创建项目必须选择所属公司。系统角色代码 `ops-admin` 在服务端改为 `project-ops`，不改变既有路径的请求和响应结构。管理端已同步调用新契约；小程序当前消费的用户端接口未变。本版本尚未发布。

## 0.34.0 本地候选合同（供应商在库与使用分析，未发布）

供应商资料增加 `stock_status`（`in_stock` 在库 / `not_in_stock` 未入库）和 `is_annual_standard`（是否年度标单位）。创建时这两个字段可选，不传则默认在库、不是年度标单位。新增 `GET /api/v1/supply/brand-parties/{party_id}/analysis`：按该供应商的型号统计项目选用次数和最新算量数量，并给出使用占比。旧请求仍可使用，响应只增加字段。本版本尚未发布。

## 0.33.0 本地候选合同（按供应商筛选目录，未发布）

品牌和产品列表增加可选查询参数 `brand_party_id`：`GET /api/v1/supply/materials/brands` 与 `GET /api/v1/supply/materials/products`。管理员可只查看某一个供应商的品牌和产品；不传时结果与以前相同。供应商账号仍然只能看到自己的目录，传入其他供应商 ID 也不会扩大范围。纯新增查询参数，旧请求和响应不变。本版本尚未发布。

## 0.32.0 本地候选合同（供应商管理，未发布）

新增供应商管理接口：`GET/POST /api/v1/supply/brand-parties`、`GET/PATCH /api/v1/supply/brand-parties/{party_id}`，以及供应商启用、停用、登录账号增删启停和重置密码。这些接口需要 `brand_party:manage`。纯新增路径，旧接口的请求和响应不变。本版本尚未发布。

## 0.31.0 本地候选合同（运营户型布局，未发布）

新增运营端户型检索与布局读写：`GET /api/v1/ops/floorplans/search`、`POST /api/v1/ops/floorplans/{plan_id}/snapshots`，以及 `GET/PUT /api/v1/ops/plan-layouts/{structure_snapshot_id}`（需运营身份与 `ops:plan_layout:write`）。新增 C 端只读 `GET /api/v1/plan-layout-seeds/{structure_snapshot_id}`（需微信登录）：结构匹配时返回运营已保存的布局种子，无种子或结构不匹配时 404，小程序首次组布局时优先用该种子，再对空房间跑算法默认布局。纯新增，旧接口不变；小程序精确消费本地 `vendor/tonycc-api-client-0.31.0.tgz`，不发布 registry。

## 0.30.0 本地候选合同（IAM 手机号登录与物料主图，未发布）

后台登录请求改用 `account`（邮箱或手机号），服务端过渡期仍接受旧请求键 `username`，但用户名值不再可登录。新建 IAM 用户及租户用户时，邮箱与手机号至少提供一项，手机号全局唯一；响应不再返回用户名，邮箱允许为空并增加手机号。已有账号邀请支持邮箱或手机号。已有账号的邮箱和会话不迁移，旧用户名仅作为数据库遗留字段保留，不能用于登录。管理端已同步调用新契约；小程序当前消费的用户端接口未变。数据库回滚前须先处理手机号单独注册的账号，否则迁移会拒绝回滚。本版本尚未发布。

物料产品新增主图读写：`PUT/DELETE /api/v1/supply/materials/products/{product_id}/image`（需物料写权限），产品响应增加可选 `primary_image_url`。纯新增字段与路径；旧客户端可忽略。

租户用户管理新增 `POST /api/v1/identity/tenants/{tenant_id}/memberships/{member_id}/reset-password`。需 `tenant:member:manage` 权限，且目标账号仅属于当前租户、没有平台角色；共享身份由平台管理员使用新增的 `POST /api/v1/identity/users/{user_id}/reset-password`（需 `platform:user:manage`）处理。两者成功后均更新密码、撤销该账号全部会话和刷新令牌；审计只记录目标用户 ID，不记录密码。这些接口仅用于管理端，小程序既有接口未变。

租户用户编辑新增 `PUT /api/v1/identity/tenants/{tenant_id}/memberships/{member_id}`，一次提交邮箱、手机号、显示名称及角色。仅当前租户独有且没有平台角色的账号可更改统一身份资料；共享账号仍可更改本租户角色。邮箱或手机号至少保留一项，重复账号返回冲突错误。此接口仅用于管理端，小程序既有接口未变。

平台用户编辑的既有 `PATCH /api/v1/identity/users/{user_id}` 增加可选 `email` 和 `phone` 字段，平台管理员可维护跨租户统一身份的登录账号。显式传 `null` 可清空其中一项，但必须保留至少一个登录标识。

## 0.29.0 本地候选合同（租户已有账号邀请与成员状态，未发布）

新增 `POST /api/v1/identity/tenants/{tenant_id}/memberships/invite`，租户管理员可按邮箱把已有的正常账号加入当前租户，并指定初始角色；不会修改该账号的密码或个人资料。成员响应新增可选 `identity_status`，供管理端同时判断全局账号与租户成员状态。原有新建账号、成员查询和角色绑定接口保持兼容；小程序现有精确版本无需升级。本版本尚未发布。

## 0.28.0 本地候选合同（结果页风格家具模型，未发布）

新增 `POST /api/v1/plan-furniture-models`（需微信登录，只读、不扣额）：提交所选风格 `style_template_id` 与方案家具列表（`key`、编辑器类别 `category_id`、宽深高毫米、可选房间类型 `room_type`，1–200 项），逐项返回 `PlanFurnitureModel`。选型规则与 `/plan-render-jobs` 出图绑定一致：所选风格的资产优先，其次未绑定风格的通用资产，只绑定其他风格的资产不选，并复用比例校验与排序。`resolved` 时给出资产 ID、小程序轻量预览 `preview_lod2` 的 `content_hash`、短时签名 `url`（有效期见 `url_expires_in_seconds`，不得持久化）、`byte_size` 与 `default_orientation_deg`；没有比例合格的资产时为 `unavailable`，小程序保留参数化模型。小程序只在效果图结果页的视角缩略图中使用，户型编辑器的 3D 视图不加载真实模型。纯新增，旧接口不变；小程序精确消费本地 `vendor/tonycc-api-client-0.28.0.tgz`，不发布 registry。

## 0.27.0 本地候选合同（删除云端方案同步，未发布）

删除方案文档云端读写接口：`GET /api/v1/users/me/plan-documents`、`GET /api/v1/floorplans/{plan_id}/plan-document`、`PUT/DELETE /api/v1/plan-documents/{instance_id}`，以及 `SavePlanDocument`、`PlanWriteResult`、`PlanDocumentResult`、`PlanDocumentListItem`、`PlanDocumentError(Detail)` 模型。小程序只在本机保存方案，`PlanDocument` 等文档结构仍随 `/plan-render-jobs`、`/plan-render-cameras` 请求携带，不变。破坏性变更仅影响已停用的同步接口；小程序精确消费本地 `vendor/tonycc-api-client-0.27.0.tgz`，不发布 registry。

## 0.26.0 本地候选合同（换个角度，未发布）

`POST /api/v1/plan-render-cameras` 请求新增可选 `candidate_count`（1–4，缺省 1），响应每个房间新增 `candidates`：按自动取景得分排序、站位相距 ≥1.5 m 或视线朝向相差 ≥45° 的候选机位，第一个即 `camera`；眼高、注视高度与视场角沿用自动取景参数。小程序「换个角度」选中候选后将其作为 `/plan-render-jobs` 的 `camera` 提交。均为新增，旧字段不变；小程序精确消费本地 `vendor/tonycc-api-client-0.26.0.tgz`，不发布 registry。

## 0.25.0 本地候选合同（房间机位预览，未发布）

新增 `POST /api/v1/plan-render-cameras`：提交户型方案文档与可选的房间 ID 列表（缺省为全部房间），逐房间返回服务端自动取景的机位（`PlanRenderCamera`，文档世界毫米），与 `/plan-render-jobs` 不传 `camera` 时使用的机位一致；不建单、不扣额。单个房间无法取景时 `camera` 为空并给出 `error_code`（如 `document_room_missing`、`document_room_unrenderable`、`no_safe_camera`），不影响其余房间。小程序据此在本机绘制各房间视角缩略图。纯新增，旧接口不变；小程序精确消费本地 `vendor/tonycc-api-client-0.25.0.tgz`，不发布 registry。

## 0.24.0 本地候选合同（方案效果图，未发布）

新增 `POST /api/v1/plan-render-jobs`：提交户型方案文档、房间 ID、风格与可选机位，为单个房间建一个效果图任务（扣 1 次额度，支持 `Idempotency-Key`），响应沿用 `RenderJob`。机位缺省时服务端自动取景。错误响应 `detail` 为 `{code, message}`，稳定错误码见平台计划 RENDER-DOC §5.1。`RenderScene` 新增可选字段 `plan_room_id`，供小程序把任务映射回编辑器房间。均为新增，旧接口不变；小程序精确消费本地 `vendor/tonycc-api-client-0.24.0.tgz`，不发布 registry。

## 0.23.0 本地候选合同（户型导入修复，未发布）

户型搜索、小区搜索和地区列表统一要求微信用户登录，匿名请求返回 401；请求与响应字段不变。小程序先切换为携带登录凭证，并传递所选户型摘要，再开启服务端鉴权；旧匿名客户端须更新。管理端没有调用这些 C 端检索接口。小程序精确消费本地 `vendor/tonycc-api-client-0.23.0.tgz`，本次不发布 registry。

结构缓存采用 24 小时刷新和无效结构拒绝策略，不改写既有快照；公共来源结构的读取仍要求登录，私有编辑正文仍由方案文档归属校验保护。

## 0.22.0 本地候选合同（M3，未发布）

删除旧布局 GET/PUT、改墙、render-bindings/prepare、预览产物及渲染建单接口和专用 schema；结构快照不再返回改墙谱系字段。方案文档、户型导入、历史任务读取/列表/重试/额度退回保持可用。此版本为破坏性升级，旧客户端不能与清理后的服务端混用。

小程序先停止旧接口调用，再随平台切换；管理端同步删除谱系展示。小程序精确消费本地 `vendor/tonycc-api-client-0.22.0.tgz`。契约从后端导出并通过生成脚本产生类型，未发布 registry。发布和生产迁移仍单独确认。

## 使用方式

微信小程序等外部消费方在 `devDependencies` 中固定**精确版本**：

```json
{
  "devDependencies": {
    "@tonycc/api-client": "0.5.0"
  }
}
```

```ts
import type { components, paths } from "@tonycc/api-client";
```

约束：

- 禁止使用 `*`、`latest` 或浮动版本范围。
- 仅使用 `import type`，本包不提供运行时导出。
- 包发布在 GitHub Packages（`npm.pkg.github.com`）。安装方必须是已在包设置中获得
  包级 Read 授权的账号（仅有 PAT scope 而无包级授权会 403），并使用其个人
  `read:packages` 凭据通过环境变量 `CONTRACT_PACKAGE_READ_TOKEN` 注入；CI 使用
  workflow 内置短期 `GITHUB_TOKEN`（需在包设置中授予对应仓库 Actions 读取权限）。

## 消费端 registry 配置

`@tonycc` scope 默认会请求 npmjs.org，消费仓库必须将 scope 映射到 GitHub
Packages。将本包根目录的 `.npmrc.example` 复制为消费仓库根目录的 `.npmrc`：

```ini
@tonycc:registry=https://npm.pkg.github.com
//npm.pkg.github.com/:_authToken=${CONTRACT_PACKAGE_READ_TOKEN}
```

- `.npmrc` 模板不含明文凭据，可以提交；Token 通过环境变量
  `CONTRACT_PACKAGE_READ_TOKEN` 注入。
- 本地开发：开发者在 shell 环境或本地未跟踪的配置中导出该变量。
- CI：将 Token 配置为最小权限只读 Secret，并在 workflow 中注入环境变量。
- 配置完成后，`npm ci` 才能解析该私有包；独立仓库的隔离验证必须覆盖这一点。

## 版本升级规则

遵循 semver，版本一经发布不可覆盖、不可删除。破坏性判定与递增档位按当前所处
版本线区分：

- **补丁（patch）**：文档、注释或不改变类型的元数据修正。**不承载任何契约变更**。
- **0.x 版本线（开发期）**：删除字段、修改字段名/类型、改变状态语义、新增必填
  字段、既有枚举值集合的任何增删等**破坏性契约变更递增 minor**（0.x 视为开发期，
  minor 即可承载破坏性，无需升 major）。
- **>=1.0.0 稳定版**：上述破坏性变更必须递增 **major**；向后兼容变更（新增接口、
  新增可选字段）递增 minor。

响应枚举扩展同样视为破坏性变更：小程序端以穷举 `Record` 映射状态，旧版本收到
新增枚举值会得到未定义文案；只有在客户端建立明确的未知值兜底与开放枚举契约后，
才可经评审按 minor 处理。

破坏性变更必须先完成服务端兼容（同时支持线上版与待发布版小程序契约），
再发布新版本；旧版本只有在确认不再有受支持客户端消费后才能停止维护。

任何 `openapi.json` 或 `src/generated/` 的变更都必须同步递增 `package.json`
的 `version`（CI 的 `check:version-bump` 会强制检查，按上述 0.x / 稳定版规则判定）。

## 发布流程

1. 按生成流程更新契约（禁止手工编辑 `src/generated/*`）：

   ```sh
   (cd apps/api && uv run python scripts/export_openapi.py)
   npm --workspace packages/api-client run generate
   ```

2. 递增 `packages/api-client/package.json` 的 `version`，并在本文件变更记录中
   新增对应条目。
3. 本地验证：`typecheck`、`check:openapi-drift`、`check:contents`。
4. 合并到 `main` 后，由发布负责人创建 tag：`contract-v<version>`
   （例如 `contract-v0.1.0`），触发 `contract-package-publish.yml` 发布。
   发布安全约束：
   - tag 指向的提交必须已合入受保护的 `main`，workflow 会校验祖先关系，
     防止未审查分支通过 tag 获得发布权限；
   - 发布 job 使用受保护 Environment `contract-release`，需在仓库 Settings →
     Environments 中配置 required reviewers（发布管理员）后才可运行；
   - 仓库应通过 Rulesets 限制 `contract-v*` tag 的创建权限（仅发布管理员）。
5. 发布凭据使用受保护 CI Secret `CONTRACT_PACKAGE_PUBLISH_TOKEN`
   （缺省时回退到 workflow 内置 `GITHUB_TOKEN`），不在仓库或 `.npmrc`
   中保存明文凭据。

## 更早版本

0.22.0 之前（旧布局求解、prepare 绑定、整户渲染、云端方案等）的变更记录已删除，需要时查 Git 历史。
