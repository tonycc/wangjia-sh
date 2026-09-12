# 微信小程序api-integration文档

本文面向微信小程序项目（独立仓库 `wangjia-sh-app`），说明小程序如何接入本平台的身份认证、户型、布局、渲染和场景资产接口。

本仓库只包含平台侧 API 与契约包，不包含小程序源码。小程序侧需要自行完成 `wx.login`、相机交互、3D 加载、token 存储、失败重试和 UI 提示。

> 契约权威来源：FastAPI 暴露的 OpenAPI schema（`packages/api-client/openapi.json`）与生成的 TypeScript 类型（`@tonycc/api-client`）。本文是对接流程说明，字段级定义以 OpenAPI 为准；如有冲突以 OpenAPI 为准。

## 1. 接入方式

### 1.1 API Base URL

| 环境 | Base URL |
| --- | --- |
| 生产（trial/release） | `https://gzzyai.com` |
| 本地联调 | `http://127.0.0.1:8001`（本仓库 `npm run start:local`） |

小程序请求按路径拼接，例如：

```text
https://gzzyai.com/../development/api-integration/v1/auth/wechat-login
https://gzzyai.com/../development/api-integration/v1/render-jobs
```

小程序 `request` 合法域名需在小程序后台配置生产域名；本地联调可在开发者工具勾选"不校验合法域名"。

### 1.2 认证模型

小程序 C 端使用**会话 token（JWT）**，与管理端/SU 插件的租户 token 不同：

- 登录后得到 `session_token`，有效期默认 7 天（服务端 `wechat_session_token_expire_minutes`）。
- 之后所有 C 端请求通过 HTTP 头携带：

```http
Authorization: Bearer <session_token>
```

- 该 token 的 `subject_scope` 为 `wechat`，只能访问 C 端接口，不能访问 `/../development/api-integration/v1/admin/*` 管理端接口。
- 小程序端建议把 `session_token` 存入 `wx.setStorageSync`（加密存储），不要写入普通日志。
- 登录失效（401）时重新走 `wx.login` 换新的 `session_token`，无独立 refresh 接口。

## 2. 接口总览

按主流程分组（均为 C 端，需 `Authorization` 头）：

| 阶段 | 方法 | 接口 | 用途 |
| --- | --- | --- | --- |
| 登录 | `POST` | `/../development/api-integration/v1/auth/wechat-login` | 微信登录，得 `session_token` |
| 登录 | `POST` | `/../development/api-integration/v1/users/me/phone/wechat` | 绑定手机号（微信手机号授权 code） |
| 登录 | `POST` | `/../development/api-integration/v1/auth/consumer-logout` | 退出登录 |
| 额度 | `GET` | `/../development/api-integration/v1/quotas/me/today` | 查询当日渲染额度 |
| 户型 | `GET` | `/../development/api-integration/v1/floorplans/areas` | 省/市区域目录（选城市） |
| 户型 | `GET` | `/../development/api-integration/v1/floorplans/communities/search` | 按城市 + 关键词搜索小区 |
| 户型 | `GET` | `/../development/api-integration/v1/floorplans/search` | 按城市 + 关键词搜索户型（分页，返回 `total` + `items`） |
| 户型 | `POST` | `/../development/api-integration/v1/floorplans/{plan_id}/snapshots` | 基于户型创建结构快照 |
| 结构 | `GET` | `/../development/api-integration/v1/structure-snapshots/{snapshot_id}` | 获取结构快照 |
| 结构 | `GET` | `/../development/api-integration/v1/structure-snapshots/{snapshot_id}/wall-edit-capabilities` | 查询墙体可编辑能力 |
| 结构 | `POST` | `/../development/api-integration/v1/structure-snapshots/{snapshot_id}/wall-edits` | 提交墙体编辑 |
| 布局 | `GET` | `/../development/api-integration/v1/structure-snapshots/{snapshot_id}/layout` | 获取布局快照 |
| 布局 | `PUT` | `/../development/api-integration/v1/structure-snapshots/{snapshot_id}/layout` | 保存布局（家具摆放覆盖） |
| 风格 | `GET` | `/../development/api-integration/v1/style-templates` | 风格模板列表（含 `cover_image_url`） |
| 绑定准备 | `POST` | `/../development/api-integration/v1/structure-snapshots/{snapshot_id}/render-bindings/prepare` | 选风格后 prepare，拿 `binding_preparation_token` |
| 渲染 | `POST` | `/../development/api-integration/v1/render-jobs` | 创建渲染任务（必填 prepare token） |
| 渲染 | `GET` | `/../development/api-integration/v1/render-jobs/{job_id}` | 查询渲染任务/结果 |
| 渲染 | `GET` | `/../development/api-integration/v1/users/me/render-jobs` | 我的渲染任务列表 |
| 渲染 | `POST` | `/../development/api-integration/v1/render-jobs/{job_id}/scenes/{scene_id}/retry` | 失败场景重试 |
| 场景资产 | `POST` | `/../development/api-integration/v1/structure-snapshots/{snapshot_id}/preview-artifact` | 免费 3D 预览（不建任务、不扣额度、不触发 AI） |
| 场景资产 | `PUT` | `/../development/api-integration/v1/render-jobs/{job_id}/scenes/{scene_id}/preview-artifact` | 渲染场景 3D 资产（需已建渲染任务） |
| 线索 | `POST` | `/../development/api-integration/v1/leads` | 提交咨询线索 |

> 运维探活 `GET /healthz`、`GET /readyz` 无需鉴权，可用于联调前自检。

## 3. 调用流程

```mermaid
sequenceDiagram
  participant MP as 小程序
  participant API as 平台 API

  MP->>API: POST /auth/wechat-login(wx.login code)
  API-->>MP: session_token + phone_bound
  MP->>API: POST /users/me/phone/wechat(手机号 code，可选)
  MP->>API: GET /floorplans/areas
  API-->>MP: 省/市目录
  MP->>API: GET /floorplans/communities/search(area_id, keyword)
  API-->>MP: 小区列表
  MP->>API: GET /floorplans/search(community_id, area_id, start, num)
  API-->>MP: { total, start, num, items[] }
  MP->>API: POST /floorplans/{plan_id}/snapshots
  API-->>MP: snapshot_id
  MP->>API: GET /structure-snapshots/{snapshot_id}（确认结构/空间）
  MP->>API: GET+PUT .../layout（确认/调整家具布局）
  MP->>API: GET /style-templates（选风格）
  MP->>API: POST .../structure-snapshots/{snapshot_id}/preview-artifact(room_id)
  API-->>MP: glb_url + manifest(家具 preview_lod 签名 URL，免费预览)
  MP->>MP: 3D 空间内漫游/摆放，确定最终相机
  MP->>API: POST .../render-bindings/prepare(style+rooms)
  API-->>MP: binding_preparation_token + slot_bindings 预览
  MP->>API: POST /render-jobs(plan+style+rooms+cameras+token)
  API-->>MP: render job（逐空间状态）
  MP->>API: GET /render-jobs/{job_id}（轮询结果）
  API-->>MP: scenes[].image_url（AI 效果图签名 URL）
```

> **api-client ≥ 0.8.0**：户型搜索与渲染提交均以本版为准。字段级定义以 `@tonycc/api-client` OpenAPI 为准。
>
> **户型搜索响应（破坏性变更，0.8.0）**：`GET /floorplans/search` 不再返回 `FloorPlanSearchResult[]`，改为 `FloorPlanSearchResponse`（含 `total`、`start`、`num`、`items`）。TypeScript 类型见 `FloorPlanSearchResponse`。
>
> **渲染提交（自 0.7.0）**：必须先 prepare。禁止省略 `binding_preparation_token`，禁止回传逐 slot `asset_bindings` / 旧 `binding_token`。

## 4. 登录与手机号

### 4.1 微信登录

```http
POST /../development/api-integration/v1/auth/wechat-login
Content-Type: application/json
```

请求体（`code` 来自 `wx.login`）：

```json
{ "code": "login-code-001" }
```

成功响应：

```json
{
  "user_id": "user-id",
  "session_token": "<jwt>",
  "phone_bound": false
}
```

`phone_bound=false` 表示该用户尚未绑定手机号，小程序应引导用户完成手机号授权。

### 4.2 绑定手机号

```http
POST /../development/api-integration/v1/users/me/phone/wechat
Authorization: Bearer <session_token>
Content-Type: application/json
```

请求体（`code` 来自微信手机号快速验证组件 `getPhoneNumber`）：

```json
{ "code": "phone-code-001" }
```

成功响应为当前用户：

```json
{ "id": "user-id", "openid": "openid", "phone": "13800000000" }
```

### 4.3 退出登录

```http
POST /../development/api-integration/v1/auth/consumer-logout
Authorization: Bearer <session_token>
```

成功返回 `204 No Content`。小程序应同时清除本地缓存的 `session_token`。

## 5. 户型、结构与布局

### 5.1 搜索户型并创建快照

#### 5.1.1 选城市与小区

```http
GET /../development/api-integration/v1/floorplans/areas
Authorization: Bearer <session_token>
```

```http
GET /../development/api-integration/v1/floorplans/communities/search?area_id=<城市区域ID>&keyword=<小区关键词>
Authorization: Bearer <session_token>
```

- `area_id`：来自 `/floorplans/areas` 中目标城市的 `id`（例如佛山市 `294`）。
- `keyword`：小区名关键词，至少 2 个字符。
- 响应为小区数组，每项含 `community_id`、`name`、`city_name` 等；用户选定一条后进入户型列表。

#### 5.1.2 搜索户型（分页）

```http
GET /../development/api-integration/v1/floorplans/search?community_id=<小区ID>&area_id=<城市区域ID>&keyword=<关键词>&start=0&num=20
Authorization: Bearer <session_token>
```

用户从小区列表选定后，**必须携带 `community_id` 与 `area_id`**。后端会解析小区名称，并按**城市 + 关键词**向酷家乐搜索（与酷家乐平台一致），**不会**再用 `community_id` 精确限定结果。

可选筛选：`spec_type`（房型）、`area_type`（面积段）。分页参数：`start`（默认 0）、`num`（默认 20）。翻页时递增 `start`（例如第二页 `start=20`），`num` 保持不变。

响应示例：

```json
{
  "total": 3770,
  "start": 0,
  "num": 20,
  "items": [
    {
      "plan_id": "3FO3XO0QPN1B",
      "city": "佛山市",
      "community_name": "保利天汇",
      "name": "保利天汇4室2厅1厨2卫",
      "area_square_meters": 194.0,
      "room_summary": "4室2厅1厨2卫",
      "thumbnail_url": "https://...",
      "community_id": "3FO4KHPMNXQY",
      "province": "广东省",
      "source": "kujiale"
    }
  ]
}
```

小程序对接要点：

- 展示「共 N 个户型」时使用响应中的 **`total`**，不要只用 `items.length`。
- 列表渲染读取 **`items`**，不要假设响应体本身是数组。
- 支持上拉/load-more 时，用 `start + num < total` 判断是否还有下一页。

#### 5.1.3 创建结构快照

```http
POST /../development/api-integration/v1/floorplans/{plan_id}/snapshots
Authorization: Bearer <session_token>
```

返回 `snapshot_id`，后续结构确认、墙体编辑、布局、渲染均围绕该快照进行。

### 5.2 结构确认与墙体编辑

- `GET /../development/api-integration/v1/structure-snapshots/{snapshot_id}`：获取结构快照（墙体、门窗、空间）。
- `GET .../wall-edit-capabilities`：查询当前快照支持的墙体编辑能力，再决定是否展示编辑入口。
- `POST .../wall-edits`：提交墙体编辑，后端返回派生后的新快照。

### 5.3 布局（家具摆放）

```http
GET /../development/api-integration/v1/structure-snapshots/{snapshot_id}/layout
PUT /../development/api-integration/v1/structure-snapshots/{snapshot_id}/layout
Authorization: Bearer <session_token>
```

`GET` 返回当前布局（含家具摆放覆盖），`PUT` 保存用户在布局确认页的调整。渲染时若绑定 `structure_snapshot_id`，出图严格使用该快照，不会静默取最新值。

部分布局为显式 opt-in 能力：

- 默认 `GET` 不传 `allow_partial`（等价于 `false`）。任一有效房间求解失败时仍返回
  422/503，与旧小程序语义一致。
- 只有已实现部分布局提示和阻断逻辑的新客户端，才可请求
  `GET .../layout?allow_partial=true`。响应中 `rooms` 仅含成功房间，必须同时消费
  `failed_rooms`，不得将子集当作完整布局。
- 部分成功只隔离 `LAYOUT_SOLVER_INFEASIBLE`；模型无效、终态校验失败、超时
  或所有房间无解仍返回错误。`PUT .../layout` 不支持部分成功，只有整户
  求解成功才会提交覆盖。

**layout 内容绑定（只读展示，不能当渲染凭证）**：layout 响应可能携带每个 `slot_id` 的内容绑定（资产身份 / 预览 LOD）。当前小程序户型布局页 **2D 彩平不消费 `plan_2d`**，改为使用仓库内固定品类俯视 PNG；内容绑定仅供布局/预览展示。

口径说明：

- layout 绑定在**用户未选风格**时也可能给出（不做风格过滤），**不代表最终渲染绑定**。
- **正式渲染必须走 §6 prepare**；不得把 layout 绑定、manifest 或任何逐 slot hash/token 当作 `CreateRenderJob` 入参。
- 风格感知的最终绑定以 prepare 返回的 `slot_bindings`（含签名 `preview_lod_url`）为准。

## 6. 渲染任务（prepare → create）

自 `@tonycc/api-client` **0.7.0** 起，渲染提交为两步强制流程：先 prepare 拿到短期 token，再 create。prepare 不建任务、不扣额度。

### 6.1 准备渲染绑定（必选）

用户选定风格与待渲房间后调用：

```http
POST /../development/api-integration/v1/structure-snapshots/{snapshot_id}/render-bindings/prepare
Authorization: Bearer <session_token>
Content-Type: application/json
```

请求体：

```json
{
  "style_template_id": "style-template-id",
  "structure_room_ids": ["room-1", "room-2"]
}
```

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `style_template_id` | string | 是 | 已启用风格模板 ID |
| `structure_room_ids` | string[] | 否 | `null`/省略=整户可渲房间；非空=只 prepare 这些房间（去空白后不可重复；无效 ID → 422） |

成功响应示例：

```json
{
  "binding_preparation_token": "bnd2.<preparation_id>.<hmac>",
  "expires_at": "2026-08-25T04:00:00+00:00",
  "structure_snapshot_id": "snapshot-id",
  "layout_revision": 3,
  "style_template_id": "style-template-id",
  "slot_bindings": [
    {
      "slot_id": "sofa-1",
      "room_id": "room-1",
      "status": "resolved",
      "reason_code": null,
      "design_asset_id": "asset-id",
      "design_asset_code": "SOFA-001",
      "preview_lod_url": "https://<signed-url>"
    }
  ]
}
```

| 字段 | 说明 |
| --- | --- |
| `binding_preparation_token` | 单个 binding-set token；**原样**提交给 create，禁止拆解或本地改写 |
| `expires_at` | 过期时间；过期后必须重新 prepare |
| `structure_snapshot_id` / `layout_revision` / `style_template_id` | prepare 实际钉定的上下文（供 UI 展示） |
| `slot_bindings` | 客户端安全预览：含签名 LOD URL，**不含**内部 hash/path；不可回传作提交真值 |

常见错误：

| HTTP | 典型 `detail.code` / 场景 | 小程序处理 |
| --- | --- | --- |
| `404` | 快照/风格不存在 | 回到选风格/选户型 |
| `409` | `binding_prepare_context_changed`（并发改布局/结构） | 提示后**自动重新 prepare 一次** |
| `422` | 房间无效/重复、风格停用、覆盖不全等 | 展示文案，修正选择后再 prepare |

### 6.2 创建渲染任务（必填 token）

```http
POST /../development/api-integration/v1/render-jobs
Authorization: Bearer <session_token>
Content-Type: application/json
```

请求体：

```json
{
  "plan_id": "floorplan-id",
  "style_template_id": "style-template-id",
  "structure_snapshot_id": "snapshot-id",
  "structure_room_ids": ["room-1", "room-2"],
  "binding_preparation_token": "bnd2.<preparation_id>.<hmac>",
  "room_name_overrides": [],
  "room_cameras": [
    {
      "room_id": "room-1",
      "camera_viewport": { "...": "CameraViewportContractV2" }
    }
  ]
}
```

字段说明：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `plan_id` | string | 是 | 户型 ID |
| `style_template_id` | string | 是 | 必须与 prepare 时一致 |
| `binding_preparation_token` | string | **是** | §6.1 返回值；缺字段 → 422 |
| `structure_snapshot_id` | string | 建议有 | 应与 prepare 路径上的快照一致 |
| `structure_room_ids` | string[] | 否 | 应与 prepare 所选房间一致；为空=整户 |
| `room_cameras` | array | 是* | 每个待渲房间提交完整用户相机 `CameraViewportContractV2` |
| `room_name_overrides` | array | 否 | 空间名称覆盖 |

\* 所见即所得机位：每个待渲房间必须有相机。

约束：

- `structure_room_ids` 与 `room_cameras[].room_id` 内均不允许重复。
- **禁止**提交 `asset_bindings`、逐 slot `binding_token` 或内部 hash。
- token 过期、已消费、风格/结构/房间/布局/solver/产物漂移 → **422**；应重新 prepare 再提交（可自动重试一次并提示用户）。

### 6.3 查询渲染结果

```http
GET /../development/api-integration/v1/render-jobs/{job_id}
Authorization: Bearer <session_token>
```

响应包含 `scenes` 列表，每个场景含 `status`、`image_url`（AI 效果图签名 URL）、`completed_scene_count`/`failed_scene_count` 等。小程序用轮询方式跟踪进度；失败场景可调用 `POST /../development/api-integration/v1/render-jobs/{job_id}/scenes/{scene_id}/retry` 重试。

### 6.4 小程序仓升级清单（→ 0.8.0）

在 `wangjia-sh-app`：

1. `devDependencies` 固定 `"@tonycc/api-client": "0.8.0"`（禁止 `^`/`~`/`*`）。
2. 按 [api-client 变更记录](../../packages/api-client/README.md) 与生成类型修编译错误。
3. 渲染主链路改为：**选风格/房间 → prepare → create（带 token）**。
4. 删除对 `CreateRenderJobRequest.asset_bindings`、layout/manifest `binding_token` 的提交依赖。
5. 风格列表可展示 `cover_image_url`（全局封面）。
6. 户型搜索改为消费 `FloorPlanSearchResponse`（`total`/`start`/`num`/`items`），选小区后按 `area_id` + 关键词搜索。
7. 本地类型检查 + 开发者工具：多房间、全 unresolved、改布局后 409 重 prepare、token 过期重 prepare、style 切换。

## 7. 场景 3D 资产（manifest 与签名 URL）

这是小程序加载"带家具 3D 预览"的核心契约。

### 7.1 免费预览（推荐入口，不建任务、不扣额度、不触发 AI）

```http
POST /../development/api-integration/v1/structure-snapshots/{structure_snapshot_id}/preview-artifact
Authorization: Bearer <session_token>
Content-Type: application/json
```

请求体：

```json
{ "room_id": "structure_room_id" }
```

直接由结构快照 + 已保存布局编译指定房间的 3D preview artifact，**不创建渲染任务、不扣当日额度、不启动 AI 出图**。适用于布局确认后、正式出图前的纯 3D 漫游预览。响应结构与 §7.2 的 `CompiledPreviewArtifactResponse` 完全一致（含 `glb_url`、`manifest`、`reused`）。

- 幂等：布局/结构未变时按内容 hash 复用已编译产物（`reused=true`）；布局或墙体变更后自动重编译。
- `room_id` 必须是该快照内的 `structure_room_id`，否则 `404`；快照归属其他用户时同样 `404`。

### 7.2 渲染路径预览（已建渲染任务后）

```http
PUT /../development/api-integration/v1/render-jobs/{job_id}/scenes/{scene_id}/preview-artifact
Authorization: Bearer <session_token>
```

服务端幂等编译（或复用）该渲染场景的 preview artifact，返回：

```json
{
  "artifact_id": "artifact-id",
  "artifact_kind": "preview",
  "compiler_version": "scene-compiler-v7",
  "glb_url": "https://<signed-url>",
  "glb_byte_size": 1234567,
  "glb_content_hash": "<sha256>",
  "manifest": { "schema_version": 1, "...": "..." },
  "reused": true
}
```

> 两个入口返回同一响应模型；区别仅在触发方式。免费预览基于 `structure_snapshot_id + room_id`，渲染路径基于已存在的 `job_id + scene_id`（渲染场景已绑定冻结 spec）。

### 7.3 URL 使用规则（重要）

- `glb_url`：整场景合并后的 GLB，**已是限时签名 URL**，可直接 `wx.downloadFile` / XRFrame 加载。
- `manifest.furniture_bindings[].preview_lod.uri` / `render_lod.uri`：单个家具的 LOD GLB，**同样已在出参边界翻译为签名 URL**，可直接加载。
- 这些签名 URL **有时效**，过期后需重新调用预览接口获取新 URL；小程序**不要持久缓存 URL 本身**，应缓存内容 hash（`glb_content_hash`、`preview_lod.content_hash`）用于判断是否要重新下载内容。
- 数据库 manifest 只存 `storage://` 内部句柄，签名 URL 不持久化，因此每次进入 3D 预览都应取一次最新 artifact。

### 7.4 manifest 关键结构

`manifest`（`PreviewManifestV1`，`schema_version=1`）关键字段：

| 字段 | 说明 |
| --- | --- |
| `compiler_version` / `geometry_rules_version` / `asset_match_rules_version` / `glb_writer_version` | 编译器与规则版本，用于一致性判断 |
| `glb_content_hash` / `glb_byte_size` | 整场景 GLB 内容 hash 与体积 |
| `furniture_bindings[]` | 家具绑定列表，`status=resolved/unresolved`；`resolved` 时含 `preview_lod`、`render_lod` |
| `furniture_bindings[].preview_lod` | 移动预览 LOD：`uri`（签名 URL）、`content_hash`、`byte_size`、`format` |
| `furniture_bindings[].render_lod` | 兼容别名，出参与 `preview_lod` / `preview_lod1` 同源；**不是** `canonical` 大文件 |
| `furniture_bindings[].preview_lod1` | 标准移动预览 LOD（≡ `preview_lod`，显式语义字段，0.2.0 起） |
| `furniture_bindings[].preview_lod2` | 轻量移动预览 LOD（体积更小，可选；资产缺失该产物时为 `null`） |
| `furniture_bindings[].plan_2d` | 2D 俯视贴图 `webp`（可选；资产缺失该产物时为 `null`） |
| `nodes[]` | 场景节点（墙体/门窗/家具）世界坐标（毫米）与朝向 |
| `camera` | 场景相机 |
| `issues[]` | 编译告警/错误（如 `asset_not_ready`、`furniture_unresolved`） |

小程序应优先用 `preview_lod2` 铺场/远景，近景或选中对象用 `preview_lod`/`preview_lod1`。兼容字段 `render_lod` 与 `preview_lod1` 指向同一文件，不再下发内部母版 `canonical`。`unresolved` 的家具不加载。

**降级约定**：3D 预览在 `unresolved` 或缺少 `preview_lod*` 时用体块占位，不加载远程 GLB。2D 彩平使用固定品类 PNG，缺图才色块，**不绘制** `plan_2d`。

**`preview_lod` 与三产物的关系**：`preview_lod1` ≡ `preview_lod` ≡ 出参 `render_lod`（同一标准移动 LOD）；`preview_lod2` 是更轻的独立产物；`plan_2d` 仅存量只读。内部 `canonical` 不出现在 C 端响应里。

### 7.4.1 真实家具 LOD 朝向（必读）

布局 `orientation_deg` 与资产 GLB 正面轴**不是同一约定**：

| 来源 | 约定 |
| --- | --- |
| layout / SceneSpec `orientation_deg` | `0°` = 平面 **+X**，逆时针为正（靠墙家具正面朝房间内） |
| 设计资产 canonical GLB | 正面 = **+Z**（`canonical_forward_axis="+Z"`，Y-up） |
| 体块占位简模（无 LOD） | 局部 front=**+X**，可直接 `yaw = orientation_deg` |

后端语义图光栅化（世界系 plan +Y → world +Z，**不取反**）：

```text
# 组合顺序（非均匀 footprint 缩放时必须拆分）
T @ R_layout(90 - orientation_deg) @ S @ R_default(default_orientation_deg)
```

均匀缩放下等价于单角：

```text
yaw_deg = 90 - orientation_deg + (default_orientation_deg ?? 0)
```

`default_orientation_deg` 已写入 prepare `slot_bindings`、冻结 SceneSpec
`furniture_instances`，并由 `placement_matrix` 按上式叠加到 AI silhouette/normal 控制图。
小程序加载 `preview_lod` 时仍须自行叠加同一偏移（见下式），与服务端控制图对齐。

小程序 Three 场景（`toThreePoint` 将平面 +Y **取反**为 Three -Z）必须用：

```text
yaw_deg = 90 + orientation_deg + (default_orientation_deg ?? 0)
```

两套公式差一个符号；把服务端 `90 - ori` 原样用在小程序上，靠墙沙发会背朝房间、座椅朝墙（差 180°）。
少做 `90°` 换算时则整体再偏约 90°（如衣柜伸进房间中央）。

### 7.5 家具摆放错乱自动排查（联调 / UAT）

后端提供默认只读脚本，对比 **layout → 已有 preview manifest →（可选）已冻结 SceneSpec**，输出 JSON findings，无需手抄坐标：

```sh
cd apps/api
uv run python scripts/diagnose_furniture_placement.py \
  --snapshot-id <structure_snapshot_id> \
  --room-id <structure_room_id> \
  --style-template-id <style_id> \
  --job-id <render_job_id> \
  --fail-on-warning
```

默认不调用 `ensure`/编译。若需主动重建缺失 preview（会写库与对象存储），追加 `--refresh-preview`。

常见 finding 含义：

| code | 含义 | 处理建议 |
| --- | --- | --- |
| `override_stale` | 结构变更致用户拖位覆盖失效，服务端已回退求解器布局 | 小程序勿再展示旧拖位；提示用户重新摆家具 |
| `layout_manifest_position_mismatch` | GET layout 与 preview manifest `nodes[]` 世界坐标不一致 | 查服务端编译链路；客户端勿二次变换坐标 |
| `default_orientation_deg_required` | 资产模型朝向与 slot 默认朝向不一致 | 加载 `preview_lod` 时须叠加 `default_orientation_deg`（与 prepare / 控制图一致） |
| `layout_revision_mismatch` / `structure_hash_mismatch` | 冻结 SceneSpec 与当前 layout 不同步 | 布局变更后须 **重新 prepare** 再 create |
| `prepare_failed` | prepare 本身失败（缺资产等） | 按 `error_code` 处理，勿强行提交 create |

`--fail-on-warning` 适合 CI/脚本门禁；人工排查时可省略，仅看 JSON 报告。

## 8. api-client 版本与契约消费

- 小程序通过版本化包 `@tonycc/api-client` 获取 TypeScript 类型，**固定精确版本**（禁止 `*`、`latest`、浮动范围）。
- 与当前 `main` 联调/UAT 时应对齐 **`0.8.0`**；安装与 registry 配置见 [packages/api-client/README.md](../../packages/api-client/README.md)。
- 关键破坏性变更摘要：
  - **0.6.0**：新增 prepare；`binding_preparation_token` 可选（兼容超集）。
  - **0.7.0**：`binding_preparation_token` **必填**；删除提交侧 `asset_bindings` / 旧 `binding_token`；风格封面以 `cover_image_url` 为准。
  - **0.8.0**：户型搜索响应改为 `{ total, start, num, items }`；选小区后按 `area_id` + 关键词搜索。
- 字段级定义以 OpenAPI / 生成类型为准；本文是流程说明，冲突时以 OpenAPI 为准。
- 小程序**不要**自行拼 COS 对象键、`storage://` 句柄；一律使用响应里给出的签名 URL 字段。

## 9. 错误处理建议

| HTTP 状态 | 典型场景 | 小程序处理建议 |
| --- | --- | --- |
| `401` | session_token 缺失/过期/被撤销 | 清除本地 token，重新 `wx.login` 走登录 |
| `403` | 访问了无权限资源（如管理端接口） | 检查是否误用 `/admin/*`；C 端不出现则为异常 |
| `404` | 快照/任务/场景/风格不存在 | 回到上一步重新获取，提示用户 |
| `409` | prepare 上下文并发变化（`binding_prepare_context_changed`） | 自动重新 prepare 一次并提示；仍失败则回到布局确认 |
| `422` | 缺 token / token 过期或漂移 / 请求体校验失败 | prepare 相关：重新 prepare 再提交；其它：展示文案，不盲重试 |
| `429` | 额度/限流 | 提示当日额度不足或稍后重试 |
| `5xx` | 服务异常 | 有限次数重试并保留现场 |

## 10. 当前实现边界

- 本文描述的接口以后端路由与 OpenAPI schema 为准；逐字段定义见 `packages/api-client/openapi.json`。
- 渲染提交唯一凭证是 prepare 签发的 `binding_preparation_token`；layout/manifest 内容绑定仅供展示。
- 渲染结果图、场景 GLB、家具 LOD、prepare `preview_lod_url` 均通过签名 URL 访问，小程序不直连对象存储。
- 小程序完全移除本地家具模型/贴图映射，仅依赖服务端签名 URL；未就绪资产用色块兜底（§5.3 / §7.4）。
- 逐空间渲染以 `room_cameras` 提交的完整相机为真源；系统不再提供系统最佳视角或 2D 机位双轨。
- 小程序首屏场景模型总下载量目标不超过 8 MiB（硬上限 10–12 MiB），真机指标验收在小程序仓库侧进行。
