# SU 算量插件api-integration文档

本文面向 SketchUp（SU）算量插件项目，说明插件如何接入本平台的身份认证与智能算量 v2 推送接口。

当前仓库只包含平台侧 API、管理端和智能算量领域实现，不包含 SU 插件本体源码。插件侧需要自行完成 SketchUp 模型解析、payload 组装、token 安全存储、失败重试和 UI 提示。

## 1. 接入方式

### 1.1 生产地址

生产环境应使用 HTTPS 域名作为 API Base URL：

```text
https://<PRODUCTION_DOMAIN>
```

插件调用时按路径拼接：

```text
https://<PRODUCTION_DOMAIN>/api/v1/auth/login
https://<PRODUCTION_DOMAIN>/api/v1/auth/refresh
https://<PRODUCTION_DOMAIN>/api/v1/su/projects
https://<PRODUCTION_DOMAIN>/api/v1/su/materials
https://<PRODUCTION_DOMAIN>/api/v1/su/quantities
```

不要在正式环境让插件直连容器端口、内网端口或 `127.0.0.1:8000`。生产部署中 API 容器只监听宿主机本地端口，公网入口由 Nginx 通过 `80/443` 反向代理。

临时联调可以使用服务器公网 IP，例如：

```text
http://<SERVER_IP>/api/v1/su/quantities
```

但只要涉及真实账号、真实项目或正式发布，必须切换为 HTTPS 域名。

### 1.2 客户端标识

SU 插件固定使用：

```text
client_id = su-plugin
```

平台侧已 seed 该客户端，显示名为 `SketchUp 算量插件`。算量推送接口会强校验 JWT 中的 `client_id` 必须等于 `su-plugin`。

### 1.3 权限要求

调用 `POST /api/v1/su/quantities`（及失败重试接口）必须同时满足：

- access token 有效；
- token 中的 `client_id` 为 `su-plugin`；
- 当前 subject 属于租户上下文；
- 当前租户启用了 `project` 模块；
- 当前 subject 具备 `quantity:ingest` 权限（`project-ops` 与 `design-supplier` 预设角色默认已包含）；
- 推送的 `project.code` 在当前账号的可见项目范围内：
  - 总公司运营 / 租户管理员可推送本租户全部项目；
  - 分公司项目运营仅可推送本组织及下级组织项目；
  - 设计供应商账号仅可推送已关联到本设计供应商的项目。是否属于设计供应商以账号是否绑定到设计供应商为准，不依赖角色编码：只配自定义角色（如「设计师」）的绑定账号同样受限；绑定的账号或设计供应商停用后不可推送任何项目；
  - 未绑定设计供应商的 `design-supplier` 角色账号不可推送任何项目；
  - 未绑定设计供应商、且未归属总公司或有效组织的非管理员自定义角色账号，同样默认无可见项目范围，查询项目返回空列表、推送返回 `403 PROJECT_SCOPE_DENIED`；
  - 越权推送会返回 `403 PROJECT_SCOPE_DENIED`。

如果用户能登录但推送返回 `403 PERMISSION_DENIED`，通常说明该用户所在租户角色没有绑定 `quantity:ingest`。

调用 `GET /api/v1/su/materials` 必须同时满足：

- access token 有效；
- token 中的 `client_id` 为 `su-plugin`；
- 当前 subject 属于租户上下文；
- 当前租户启用了 `material` 模块；
- 当前 subject 具备物料目录读取权限之一（`material:read`、`material:write`、`material:own:write`、`material:product:manage`、`material:brand:manage`）。

数据范围说明：

- 租户运营人员与设计供应商（`design-supplier`）调用 `GET /api/v1/su/materials` 可查询当前租户全库物料；
- 产品供应商（`brand-party`，具备 `material:own:write` 且无 `material:write`）仅可查询归属于本供应商的品牌和产品；若未绑定有效供应商账号，会返回 `403 CATALOG_SCOPE_DENIED`。

### 1.4 接口总览

SU 插件项目按接入优先级分为以下接口：

| 优先级 | 方法 | 接口 | 用途 | 插件是否建议接入 |
| --- | --- | --- | --- | --- |
| 必接 | `POST` | `/api/v1/auth/login` | 插件登录，获取 access token 和 refresh token | 是 |
| 必接 | `POST` | `/api/v1/su/quantities` | 推送 SU v2 算量数据 | 是 |
| 建议 | `POST` | `/api/v1/auth/refresh` | access token 过期后续期 | 是 |
| 建议 | `POST` | `/api/v1/auth/logout` | 插件主动退出登录 | 是 |
| 建议 | `GET` | `/api/v1/identity/me` | 登录后检查当前账号、租户和权限 | 是 |
| 建议 | `GET` | `/api/v1/su/projects` | 查询当前账号可见的项目列表 | 是 |
| 建议 | `GET` | `/api/v1/su/projects/{project_id}` | 查询单个项目详情 | 按插件 UI 需要 |
| 建议 | `GET` | `/api/v1/su/projects/{project_id}/products` | 查询项目可选产品列表（含 `category_id` 与上级目录名） | 是 |
| 建议 | `GET` | `/api/v1/su/materials` | 查询供应链产品/SKU 信息、产品编码和 SKU 编码 | 是 |
| 可选 | `GET` | `/api/v1/identity/me/sessions` | 查看当前用户所有会话，辅助排查多端登录 | 按插件 UI 需要 |
| 可选 | `POST` | `/api/v1/su/quantities/failures/{failure_id}/retry` | 使用平台侧失败记录 ID 重放失败推送 | 通常不作为首期必接 |

以下管理端算量接口不建议 SU 插件首期直接接入，除非产品明确要求插件内展示平台算量单详情、运营版本、导出或材料匹配：

| 方法 | 接口 | 说明 |
| --- | --- | --- |
| `GET` | `/api/v1/supply/quantities` | 算量单列表，管理端使用 |
| `GET` | `/api/v1/supply/quantities/{sheet_id}` | 算量单详情，管理端使用 |
| `GET` | `/api/v1/supply/quantities/sync-records` | 同步记录列表，支持项目编号/设计名称和状态筛选，并返回同步设计师账号 |
| `GET` | `/api/v1/supply/quantities/sync-records/{record_id}` | 同步记录详情、同步设计师账号及已保存的组件、面、部品数据 |
| `GET` | `/api/v1/supply/quantities/{sheet_id}/sync-failures` | 同步失败记录列表，管理端使用 |
| `POST` | `/api/v1/supply/quantities/{sheet_id}/sync-failures/{failure_id}/retry` | 管理端按算量单重试失败记录 |
| `POST` | `/api/v1/supply/quantities/{sheet_id}/operation-versions` | 创建运营版本 |
| `PATCH` | `/api/v1/supply/quantities/{sheet_id}/operation-versions/{operation_version_id}/parts/{part_id}` | 匹配 SKU 或调整部品 |
| `GET` | `/api/v1/supply/quantities/{sheet_id}/compare` | 版本对比 |
| `GET` | `/api/v1/supply/quantities/{sheet_id}/exports` | 导出记录 |
| `POST` | `/api/v1/supply/quantities/{sheet_id}/exports` | 创建导出任务 |

## 2. 调用流程

```mermaid
sequenceDiagram
  participant Plugin as SU 插件
  participant API as 平台 API
  participant DB as 平台数据库

  Plugin->>API: POST /api/v1/auth/login(client_id=su-plugin)
  API-->>Plugin: access_token + refresh_token
  Plugin->>Plugin: 安全保存 refresh_token
  Plugin->>API: POST /api/v1/su/quantities(Bearer access_token)
  API->>DB: 创建/复用算量单和模型版本
  API-->>Plugin: sheet_id + model_version_id
  Plugin->>API: POST /api/v1/auth/refresh(refresh_token)
  API-->>Plugin: 新 access_token + 新 refresh_token
```

插件建议实现以下状态机：

1. 未登录：展示账号、密码、租户选择入口。
2. 已登录：内存持有 access token，系统安全存储持有 refresh token。
3. 推送中：禁用重复提交，同一模型版本固定使用同一个 `idempotency_key`。
4. token 过期：调用 refresh，成功后重试原请求一次。
5. 权限或租户错误：停止自动重试，提示用户联系管理员。
6. 网络或 429：指数退避后有限次数重试。

## 3. 登录与会话

### 3.1 登录

```http
POST /api/v1/auth/login
Content-Type: application/json
```

请求体：

```json
{
  "account": "designer@example.com",
  "password": "password",
  "client_id": "su-plugin",
  "tenant_id": "tenant-id"
}
```

字段说明：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `account` | string | 是 | 平台登录账号（支持邮箱、手机号或旧用户名；后端兼容旧插件继续传 `username`） |
| `password` | string | 是 | 平台账号密码 |
| `client_id` | string | 是 | 固定传 `su-plugin` |
| `tenant_id` | string | 否 | 单租户用户可不传；多租户用户应传目标租户 ID |

成功响应：

```json
{
  "access_token": "<jwt>",
  "refresh_token": "<opaque-refresh-token>",
  "expires_in": 3600,
  "subject": {
    "identity_user_id": "user-id",
    "tenant_id": "tenant-id",
    "membership_id": "membership-id",
    "subject_scope": "tenant",
    "client_id": "su-plugin",
    "roles": ["role-code"],
    "permissions": ["quantity:ingest"]
  }
}
```

多租户用户未传 `tenant_id` 时，后端可能返回：

```json
{
  "code": "TENANT_SELECTION_REQUIRED",
  "message": "Please select a tenant",
  "available_tenants": [
    {
      "tenant_id": "tenant-id",
      "tenant_name": "租户名称",
      "roles": []
    }
  ]
}
```

插件应展示租户列表，让用户选择后重新调用登录接口，并带上选中的 `tenant_id`。

### 3.2 刷新 token

```http
POST /api/v1/auth/refresh
Content-Type: application/json
```

请求体：

```json
{
  "refresh_token": "<current-refresh-token>"
}
```

成功响应结构与登录一致。refresh token 是轮换使用的，插件必须用新响应里的 `refresh_token` 覆盖本地旧值。

### 3.3 登出

```http
POST /api/v1/auth/logout
Authorization: Bearer <access_token>
```

成功时返回 `204 No Content`。插件登出后应清除内存中的 access token 和系统安全存储中的 refresh token。

### 3.4 当前登录信息

```http
GET /api/v1/identity/me
Authorization: Bearer <access_token>
```

该接口用于插件登录后自检当前账号、租户和权限。插件建议在登录成功后调用一次，确认响应中的 `client_id` 为 `su-plugin`，且 `permissions` 包含 `quantity:ingest`。如果不包含，应提示用户联系管理员授权。

### 3.5 当前用户会话列表

```http
GET /api/v1/identity/me/sessions
Authorization: Bearer <access_token>
```

该接口用于查看当前用户的会话列表，可辅助排查同一账号在管理端、SU 插件等多个客户端的登录情况。插件首期如果没有“登录设备管理”界面，可以不接。

## 4. SU 算量推送

### 4.1 接口

```http
POST /api/v1/su/quantities
Authorization: Bearer <access_token>
Content-Type: application/json
```

成功响应：

```json
{
  "sheet_id": "quantity-sheet-id",
  "model_version_id": "quantity-model-version-id",
  "deduplicated": false
}
```

- 首次创建新模型版本时返回 `"deduplicated": false`；
- 命中已有 `idempotency_key` 幂等去重时返回 `"deduplicated": true`，且会合并更新同步记录中非空的展示元数据（`su_plugin_version`、`file_size_kb`、`design_id`、`design_name`、`checksum`、`extras`），但不修改算量主体数据。

### 4.2 失败记录重试接口

```http
POST /api/v1/su/quantities/failures/{failure_id}/retry
Authorization: Bearer <access_token>
```

该接口用于按平台侧失败记录 ID 重放失败 payload，鉴权要求与 `POST /api/v1/su/quantities` 一致。

首期插件通常不必依赖该接口，因为插件在本地已经持有原始 payload 时，可以直接用同一个 `idempotency_key` 重新调用 `POST /api/v1/su/quantities`。只有当插件 UI 能拿到平台返回或管理端提供的 `failure_id` 时，才需要接入本接口。

### 4.3 Payload 顶层结构

当前有效 payload 顶层结构如下：

```json
{
  "protocol_version": 2,
  "idempotency_key": "su-XM-001-model-guid-v1",
  "project": {
    "code": "XM-001",
    "name": "样板房"
  },
  "model_key": "sketchup-model-guid",
  "source_version": "2026-07-27T10:30:00+08:00",
  "model_version_no": "V1.0",
  "update_content": "首次同步模型算量数据",
  "su_plugin_version": "wangjia-su/1.4.2",
  "design_id": "su-design-001",
  "design_name": "样板房客厅方案",
  "file_size_kb": 2048,
  "checksum": "sha256:...",
  "extras": {},
  "components": []
}
```

字段说明：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `protocol_version` | integer | 是 | 固定传 `2` |
| `idempotency_key` | string | 是 | 幂等键；同一次模型版本重复推送必须保持一致 |
| `project.code` | string | 是 | 平台项目编号；同一编号会归入同一算量单 |
| `project.name` | string | 是 | 项目名称；首次创建算量单时使用 |
| `model_key` | string | 是 | SU 模型唯一标识 |
| `source_version` | string | 是 | 插件侧模型来源版本或内容摘要，用于幂等和版本识别；不是页面展示的用户填写版本号 |
| `model_version_no` | string | 否 | 用户在插件推送窗口填写的模型版本号，最长 64 个字符；旧插件未发送时后端保存为空 |
| `update_content` | string | 否 | 用户在插件推送窗口填写的本次更新内容，最长 2000 个字符；旧插件未发送时后端保存为空 |
| `su_plugin_version` | string | 否 | SU 插件版本号，最长 64 个字符；用于同步记录展示和问题排查，旧插件未发送时同步记录返回空字符串 |
| `design_id` | string | 否 | SU 侧设计 ID，最长 128 个字符；用于同步记录展示，旧插件未发送时同步记录返回空字符串 |
| `design_name` | string | 否 | 设计名称，最长 256 个字符；未发送时同步记录回退为项目名称 |
| `file_size_kb` | integer | 否 | 模型文件大小（KB），非负整数；未发送时同步记录返回 `null` |
| `checksum` | string | 否 | 模型文件校验值，最长 256 个字符；仅用于展示和排查，不参与幂等判断 |
| `extras` | object | 否 | 其他扩展键值对；值可为任意 JSON，同步记录中统一转为字符串返回 |
| `components` | array | 是 | 组件列表，可以为空数组 |

插件应在用户点击推送后、正式发送请求前展示模型版本号和更新内容输入项，并将用户填写的值放在 payload 顶层。平台内部自动生成的 `version_no` 是算量单内的服务端顺序号，与插件填写的 `model_version_no` 不是同一个字段。

同步记录响应中的 `designer_account` 由后端根据本次 SU 插件登录账号自动保存和返回，不需要插件在 payload 中重复传递；历史记录没有该快照时返回空值。

幂等与推送限制规则：

- 同一租户下，`idempotency_key` 已存在时，后端返回已有 `sheet_id`、`model_version_id` 和 `"deduplicated": true`，不会重复创建模型版本，但会合并更新本次携带的非空展示元数据（如新版 `su_plugin_version`、`file_size_kb`）。
- 新的 `idempotency_key` 会创建新的只读模型版本，返回 `"deduplicated": false`。
- 同一 `project.code` 会复用已有算量单。
- 如果模型版本号或更新内容发生变化，插件应将变化纳入业务内容摘要并生成新的 `source_version` 和 `idempotency_key`；否则后端会按幂等规则返回旧记录。
- **单次推送上限与拆分策略**：暂不支持分片/拆分上传（模型版本需原子生效）。单次推送上限为：最多 `5000` 个组件、单组件最多 `5000` 个面 / `5000` 个部品、总条目（组件 + 面 + 部品）最多 `50000`；超出需由插件合并同类项或按模型拆分 `model_key`。
- **编码字段长度与字符集**：`project.code` 与 `source_version` 最长 64 字符，`idempotency_key`、`model_key`、`component.code`、`parent_code`、`face.code`、`part.code` 最长 128 字符。所有编码字段不得包含首尾空白或 ASCII 控制字符（推荐使用字母、数字及 `-_.:/`），同一模型内 `component.code`、`face.code`、`part.code` 各自不可重复。

### 4.4 Component 结构

```json
{
  "code": "cabinet-1",
  "parent_code": "room-kitchen",
  "name": "橱柜",
  "component_type": "cabinet",
  "quantity_tag": "面积+个数",
  "strategy": "face_area",
  "confidence": 0.95,
  "project_product_id": "project-product-uuid",
  "faces": [],
  "parts": []
}
```

字段说明：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | string | 是 | 组件稳定编码（最长 128 字符）；同一次 payload 内不可重复 |
| `parent_code` | string | 否 | 父组件编码（最长 128 字符）；若传入，必须指向本次 payload 中存在的另一个组件 `code`，且不可自引用或形成环 |
| `name` | string | 是 | 组件名称 |
| `component_type` | string | 是 | 组件类型，例如 `cabinet`、`wall`、`floor` |
| `quantity_tag` | string | 否 | 组件计量方式；同一组件只传一个标签，组合计量（例如 `面积+个数`）作为一个整体传递 |
| `strategy` | string | 否 | 算量策略标识（最长 64 字符），如 `face_area`、`volume`、`count` |
| `confidence` | decimal | 否 | 算量置信度，范围 `[0, 1]`，最多保留 4 位小数 |
| `project_product_id` | string | 否 | 项目产品库中的项目产品 ID（`ProjectProduct.id`），也兼容直接传租户物料库的产品 ID（`product.id`）；未选择产品时不发送 |
| `faces` | array | 否 | 面级明细，默认空数组，单组件上限 5000 |
| `parts` | array | 否 | 部品清单，默认空数组，单组件上限 5000 |

如果发送 `project_product_id`，后端会先按 `project.code` 对应项目的项目产品 ID 匹配；若未命中且该项目存在，会继续尝试按当前租户有效物料库产品 ID（`product.id`）解析并自动建立/复用项目产品关联。若均无法匹配或关联产品已删除/停用，返回 HTTP `422`，错误码为 `INVALID_PROJECT_PRODUCT`。

### 4.5 Face 结构

```json
{
  "code": "face-1",
  "area_m2": 2.5
}
```

字段说明：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | string | 是 | 面稳定编码 |
| `material_tag` | string | 否 | 材料标签；未发送时后端保存为 `未指定材质`，不会自动匹配 SKU |
| `area_m2` | decimal | 是 | 面面积，单位平方米 |

### 4.6 Part 结构

```json
{
  "code": "part-1",
  "name": "地柜",
  "quantity": 1,
  "unit": "套"
}
```

字段说明：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `code` | string | 是 | 部品稳定编码 |
| `name` | string | 是 | 部品名称 |
| `quantity` | decimal | 是 | 算量结果 |
| `unit` | string | 是 | 单位，例如 `套`、`件`、`m`、`m2` |
| `material_tag` | string | 否 | 材料标签；未发送时优先使用部品名称，否则保存为 `未指定材质` |

### 4.7 完整示例

```json
{
  "protocol_version": 2,
  "idempotency_key": "su-XM-001-model-001-v001",
  "project": {
    "code": "XM-001",
    "name": "样板房"
  },
  "model_key": "model-001",
  "source_version": "v001",
  "model_version_no": "V1.0",
  "update_content": "新增卫生间产品关联",
  "su_plugin_version": "wangjia-su/1.4.2",
  "design_id": "su-design-001",
  "components": [
    {
      "code": "cabinet-1",
      "name": "橱柜",
      "component_type": "cabinet",
      "quantity_tag": "面积+个数",
      "project_product_id": "project-product-uuid",
      "faces": [
        {
          "code": "face-1",
          "area_m2": 2.5
        }
      ],
      "parts": [
        {
          "code": "part-1",
          "name": "地柜",
          "quantity": 1,
          "unit": "套"
        }
      ]
    }
  ]
}
```

## 5. 项目与供应链产品查询

### 5.0 项目与项目产品查询（SU 插件专用接口）

插件应优先使用以下专门面向 `su-plugin` 的只读接口（强校验 `client_id=su-plugin`、`project` 模块与 `project:read` 权限，并按账号数据范围过滤），不要直接依赖管理端 `/api/v1/supply/projects*` 路径：

```http
GET /api/v1/su/projects?keyword=
GET /api/v1/su/projects/{project_id}
GET /api/v1/su/projects/{project_id}/products?keyword=
Authorization: Bearer <access_token>
```

其中 `GET /api/v1/su/projects/{project_id}/products` 返回的每条产品记录包含：

- `category_id`：当前类目 ID（无类目时为 `null`）；
- `category_parent_id`：上级目录 ID（一级目录或无类目时为 `null`）；
- `category_parent_name`：上级目录名称（一级目录或无类目时为空字符串 `""`）；
- `category_name`：当前目录名称。

插件可结合 `category_id` 或 `category_parent_name + category_name` 准确区分不同一级目录下的同名二级目录。

### 5.1 供应链产品查询接口

```http
GET /api/v1/su/materials
Authorization: Bearer <access_token>
```

该接口供 SU 插件查询当前租户供应链产品和 SKU 信息，用于在插件内选择、校验或展示产品编码、SKU 编码、产品名称、规格、单位、品牌和分类路径。

### 5.2 查询参数

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| --- | --- | --- | --- | --- |
| `keyword` | string | 否 | - | 匹配 SKU 编码、SKU 名称、产品编码、产品名称、产品型号、品牌名称 |
| `category_id` | string | 否 | - | 按分类筛选 |
| `brand_id` | string | 否 | - | 按品牌筛选 |
| `status` | string | 否 | `active` | 按 SKU 状态筛选；默认只查 active SKU |
| `page` | integer | 否 | `1` | 页码，从 1 开始 |
| `page_size` | integer | 否 | `20` | 每页数量，最大 100 |

### 5.3 响应示例

```json
{
  "total": 1,
  "page": 1,
  "page_size": 20,
  "items": [
    {
      "sku_id": "sku-id",
      "code": "SKU-SU-001",
      "name": "白橡木饰面板 18mm",
      "product": {
        "id": "product-id",
        "name": "白橡木饰面板",
        "code": "PROD-SU-001",
        "model": "BX-18MM-PRO"
      },
      "brand": {
        "id": "brand-id",
        "name": "示例品牌"
      },
      "category_path": [
        {
          "id": "category-id",
          "name": "板材"
        }
      ],
      "spec": "1220x2440x18mm",
      "unit": "piece",
      "primary_image_url": null,
      "status": "active"
    }
  ]
}
```

插件侧通常优先使用：

- `items[].code`：SKU 编码；
- `items[].product.id`：产品 ID（可直接作为算量组件的 `project_product_id` 推送）；
- `items[].product.code`、`items[].product.model`：产品编码与产品型号（`model` 可为 `null`）；
- `items[].name` 和 `items[].product.name`：展示名称；
- `items[].spec`、`items[].unit`：规格与单位；
- `items[].brand`、`items[].category_path`：辅助筛选和展示（注意：无品牌产品 `brand` 为 `null`，暂未设类目的导入产品 `category_path` 为 `[]`，插件解析时需做判空）。

## 6. curl 联调示例

### 6.1 登录

```sh
BASE_URL="https://<PRODUCTION_DOMAIN>"

curl -sS \
  -H "Content-Type: application/json" \
  -d '{
    "account": "designer@example.com",
    "password": "password",
    "client_id": "su-plugin",
    "tenant_id": "tenant-id"
  }' \
  "$BASE_URL/api/v1/auth/login"
```

### 6.2 查询供应链产品/SKU

```sh
BASE_URL="https://<PRODUCTION_DOMAIN>"
ACCESS_TOKEN="<access_token>"

curl -sS \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  "$BASE_URL/api/v1/su/materials?keyword=SKU-SU&page=1&page_size=20"
```

### 6.3 推送

```sh
BASE_URL="https://<PRODUCTION_DOMAIN>"
ACCESS_TOKEN="<access_token>"

curl -sS \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -d '{
    "protocol_version": 2,
    "idempotency_key": "su-XM-001-model-001-v001",
    "project": {
      "code": "XM-001",
      "name": "样板房"
    },
    "model_key": "model-001",
    "source_version": "v001",
    "components": []
  }' \
  "$BASE_URL/api/v1/su/quantities"
```

## 7. Ruby 插件调用骨架

以下示例只展示 HTTP 调用骨架。生产插件还需要补充密码输入 UI、租户选择 UI、系统安全存储、日志脱敏和重试策略。

```ruby
require "json"
require "net/http"
require "uri"

module WangjiaSuClient
  BASE_URL = "https://<PRODUCTION_DOMAIN>"

  def self.post_json(path, body, access_token: nil)
    uri = URI("#{BASE_URL}#{path}")
    request = Net::HTTP::Post.new(uri)
    request["Content-Type"] = "application/json"
    request["Authorization"] = "Bearer #{access_token}" if access_token
    request.body = JSON.generate(body)

    response = Net::HTTP.start(
      uri.hostname,
      uri.port,
      use_ssl: uri.scheme == "https",
      open_timeout: 10,
      read_timeout: 120
    ) do |http|
      http.request(request)
    end

    parsed_body = response.body.nil? || response.body.empty? ? nil : JSON.parse(response.body)
    [response.code.to_i, parsed_body]
  end

  def self.login(account:, password:, tenant_id: nil)
    body = {
      account: account,
      password: password,
      client_id: "su-plugin"
    }
    body[:tenant_id] = tenant_id if tenant_id

    status, result = post_json("/api/v1/auth/login", body)
    raise "登录失败: #{status} #{result}" unless status == 200

    result
  end

  def self.push_quantities(access_token:, payload:)
    status, result = post_json(
      "/api/v1/su/quantities",
      payload,
      access_token: access_token
    )
    raise "算量推送失败: #{status} #{result}" unless status == 200

    result
  end
end
```

## 8. 错误处理建议

| HTTP 状态 | 典型 code | 插件处理建议 |
| --- | --- | --- |
| `400` | `TENANT_SELECTION_REQUIRED` | 展示租户选择，带 `tenant_id` 重新登录 |
| `401` | `AUTH_INVALID` 或 token 错误 | 尝试 refresh；refresh 失败则回到登录 |
| `403` | `WRONG_CLIENT` | 检查登录时是否传了 `client_id=su-plugin` |
| `403` | `PERMISSION_DENIED` | 提示用户缺少 `quantity:ingest` 或物料目录读取权限，联系管理员授权 |
| `403` | `MODULE_DISABLED` | 提示租户未启用 `project` 或 `material` 模块 |
| `403` | `PROJECT_SCOPE_DENIED` | 提示当前账号无权向该 `project.code` 推送算量（需确认项目所属公司或关联设计供应商） |
| `403` | `CATALOG_SCOPE_DENIED` | 提示供应商账号未绑定可用供应商，无法查询物料 |
| `422` | `INVALID_PROJECT_PRODUCT` | 停止重试，提示所选 `project_product_id` 无效或已停用，刷新物料后重试 |
| `422` | `INVALID_QUANTITY_PAYLOAD` | 停止重试，展示 payload 校验错误并记录本地日志 |
| `429` | `RATE_LIMITED` 或 Nginx 限流 | 指数退避后重试 |
| `413` | - | payload 超过网关限制，拆分模型或减少单次推送体积 |
| `5xx` | - | 网络或服务异常，有限次数重试并保留本地失败记录 |

注意：FastAPI schema 层校验失败时也会返回 `422`，这类错误可能不会写入平台失败记录。插件侧仍应保留本地失败 payload 摘要，便于排查。

## 9. 插件侧实现要求

### 9.1 Token 存储

- access token：建议只保存在内存中。
- refresh token：必须放入系统级安全存储。
  - Windows：Credential Manager。
  - macOS：Keychain。
  - Linux：libsecret 或桌面环境提供的安全凭据存储。
- 不要把 token、密码、完整 payload 写入普通日志。

### 9.2 幂等键生成

建议格式：

```text
su-<project_code>-<model_guid>-<source_version>
```

如果插件支持手动重试，同一次模型版本必须复用同一个 `idempotency_key`。

如果用户修改了模型并重新计算，应生成新的 `source_version` 和新的 `idempotency_key`。

如果用户只修改模型版本号或更新内容，也应生成新的 `source_version` 和新的 `idempotency_key`，确保管理端同步记录保留本次填写的元数据。

### 9.3 编码稳定性

插件应尽量保证以下编码稳定：

- `project.code`：使用平台项目编号，不要使用项目名称代替。
- `model_key`：同一个 SU 模型保持不变。
- `component.code`：同一个组件跨推送尽量保持不变。
- `face.code`：同一个面跨推送尽量保持不变。
- `part.code`：同一个部品跨推送尽量保持不变。

编码越稳定，平台后续版本对比、材料匹配继承和运营复核越可靠。

### 9.4 数值格式

- 面积使用平方米，字段为 `area_m2`。
- 数量使用数字，不要传带单位的字符串。
- 单位单独放入 `unit`。
- decimal 可以用 JSON number，例如 `2.5`，也可以由插件内部按固定精度计算后输出。

### 9.5 超时与重试

推荐：

- 登录接口超时：10 秒。
- 推送接口读取超时：120 秒。
- 429、网络超时、连接失败：指数退避重试 2 到 3 次。
- 401：先 refresh，再重试原请求一次。
- 403、422：不要自动重试，提示用户或记录本地错误。

## 10. 平台侧联调检查清单

插件联调前，平台管理员需要确认：

- 生产域名 HTTPS 可访问：`GET /healthz` 和 `GET /readyz` 通过。
- 目标租户状态 active。
- 目标租户启用了 `project`（算量推送）和 `material`（物料查询）模块。
- 插件使用者账号状态 active。
- 插件使用者是目标租户 active member。
- 插件使用者绑定的租户角色包含 `quantity:ingest` 和物料目录读取权限（如 `material:read`）。
- 若为分公司运营或设计供应商账号，目标项目已归属其可见组织或关联到该设计供应商。
- 插件使用 `client_id=su-plugin` 登录。
- 插件推送的 `project.code` 与平台项目编号一致。

## 11. 当前实现边界

当前后端实际接收的 SU payload 以 `apps/api/app/domains/quantity/su_schemas.py` 为准。历史 SU v1 quote 协议已删除，不再支持以下入口或结构：

- `/api/v1/su/quotes`
- `/api/v1/supply/quotes`
- 旧 BoM 数组式 payload
- 旧 quote 域表和响应模型

文档中如需扩展设计师、楼栋、空间范围、插件版本、SU 版本等字段，应先同步更新后端 schema、OpenAPI、API client 和 SU 插件契约，再进入联调。
