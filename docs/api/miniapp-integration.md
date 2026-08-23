# 微信小程序接口对接文档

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
https://gzzyai.com/api/v1/auth/wechat-login
https://gzzyai.com/api/v1/render-jobs
```

小程序 `request` 合法域名需在小程序后台配置生产域名；本地联调可在开发者工具勾选"不校验合法域名"。

### 1.2 认证模型

小程序 C 端使用**会话 token（JWT）**，与管理端/SU 插件的租户 token 不同：

- 登录后得到 `session_token`，有效期默认 7 天（服务端 `wechat_session_token_expire_minutes`）。
- 之后所有 C 端请求通过 HTTP 头携带：

```http
Authorization: Bearer <session_token>
```

- 该 token 的 `subject_scope` 为 `wechat`，只能访问 C 端接口，不能访问 `/api/v1/admin/*` 管理端接口。
- 小程序端建议把 `session_token` 存入 `wx.setStorageSync`（加密存储），不要写入普通日志。
- 登录失效（401）时重新走 `wx.login` 换新的 `session_token`，无独立 refresh 接口。

## 2. 接口总览

按主流程分组（均为 C 端，需 `Authorization` 头）：

| 阶段 | 方法 | 接口 | 用途 |
| --- | --- | --- | --- |
| 登录 | `POST` | `/api/v1/auth/wechat-login` | 微信登录，得 `session_token` |
| 登录 | `POST` | `/api/v1/users/me/phone/wechat` | 绑定手机号（微信手机号授权 code） |
| 登录 | `POST` | `/api/v1/auth/consumer-logout` | 退出登录 |
| 额度 | `GET` | `/api/v1/quotas/me/today` | 查询当日渲染额度 |
| 户型 | `GET` | `/api/v1/floorplans/search` | 搜索酷家乐户型 |
| 户型 | `GET` | `/api/v1/floorplans/areas` | 户型区域目录 |
| 户型 | `POST` | `/api/v1/floorplans/{plan_id}/snapshots` | 基于户型创建结构快照 |
| 结构 | `GET` | `/api/v1/structure-snapshots/{snapshot_id}` | 获取结构快照 |
| 结构 | `GET` | `/api/v1/structure-snapshots/{snapshot_id}/wall-edit-capabilities` | 查询墙体可编辑能力 |
| 结构 | `POST` | `/api/v1/structure-snapshots/{snapshot_id}/wall-edits` | 提交墙体编辑 |
| 布局 | `GET` | `/api/v1/structure-snapshots/{snapshot_id}/layout` | 获取布局快照 |
| 布局 | `PUT` | `/api/v1/structure-snapshots/{snapshot_id}/layout` | 保存布局（家具摆放覆盖） |
| 风格 | `GET` | `/api/v1/style-templates` | 风格模板列表 |
| 渲染 | `POST` | `/api/v1/render-jobs` | 创建渲染任务（逐空间） |
| 渲染 | `GET` | `/api/v1/render-jobs/{job_id}` | 查询渲染任务/结果 |
| 渲染 | `GET` | `/api/v1/users/me/render-jobs` | 我的渲染任务列表 |
| 渲染 | `POST` | `/api/v1/render-jobs/{job_id}/scenes/{scene_id}/retry` | 失败场景重试 |
| 场景资产 | `POST` | `/api/v1/structure-snapshots/{snapshot_id}/preview-artifact` | 免费 3D 预览（不建任务、不扣额度、不触发 AI） |
| 场景资产 | `PUT` | `/api/v1/render-jobs/{job_id}/scenes/{scene_id}/preview-artifact` | 渲染场景 3D 资产（需已建渲染任务） |
| 线索 | `POST` | `/api/v1/leads` | 提交咨询线索 |

> 运维探活 `GET /healthz`、`GET /readyz` 无需鉴权，可用于联调前自检。

## 3. 调用流程

```mermaid
sequenceDiagram
  participant MP as 小程序
  participant API as 平台 API

  MP->>API: POST /auth/wechat-login(wx.login code)
  API-->>MP: session_token + phone_bound
  MP->>API: POST /users/me/phone/wechat(手机号 code，可选)
  MP->>API: GET /floorplans/search(关键词)
  API-->>MP: 户型列表
  MP->>API: POST /floorplans/{plan_id}/snapshots
  API-->>MP: snapshot_id
  MP->>API: GET /structure-snapshots/{snapshot_id}（确认结构/空间）
  MP->>API: GET+PUT .../layout（确认/调整家具布局）
  MP->>API: GET /style-templates（选风格）
  MP->>API: POST .../structure-snapshots/{snapshot_id}/preview-artifact(room_id)
  API-->>MP: glb_url + manifest(家具 preview_lod 签名 URL，免费预览)
  MP->>MP: 3D 空间内漫游/摆放，确定最终相机
  MP->>API: POST /render-jobs(plan_id+style+room_cameras)
  API-->>MP: render job（逐空间状态）
  MP->>API: GET /render-jobs/{job_id}（轮询结果）
  API-->>MP: scenes[].image_url（AI 效果图签名 URL）
```

## 4. 登录与手机号

### 4.1 微信登录

```http
POST /api/v1/auth/wechat-login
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
POST /api/v1/users/me/phone/wechat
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
POST /api/v1/auth/consumer-logout
Authorization: Bearer <session_token>
```

成功返回 `204 No Content`。小程序应同时清除本地缓存的 `session_token`。

## 5. 户型、结构与布局

### 5.1 搜索户型并创建快照

```http
GET /api/v1/floorplans/search?keyword=<关键词>
Authorization: Bearer <session_token>
```

从结果中选定 `plan_id` 后创建结构快照：

```http
POST /api/v1/floorplans/{plan_id}/snapshots
Authorization: Bearer <session_token>
```

返回 `snapshot_id`，后续结构确认、墙体编辑、布局、渲染均围绕该快照进行。

### 5.2 结构确认与墙体编辑

- `GET /api/v1/structure-snapshots/{snapshot_id}`：获取结构快照（墙体、门窗、空间）。
- `GET .../wall-edit-capabilities`：查询当前快照支持的墙体编辑能力，再决定是否展示编辑入口。
- `POST .../wall-edits`：提交墙体编辑，后端返回派生后的新快照。

### 5.3 布局（家具摆放）

```http
GET /api/v1/structure-snapshots/{snapshot_id}/layout
PUT /api/v1/structure-snapshots/{snapshot_id}/layout
Authorization: Bearer <session_token>
```

`GET` 返回当前布局（含家具摆放覆盖），`PUT` 保存用户在布局确认页的调整。渲染时若绑定 `structure_snapshot_id`，出图严格使用该快照，不会静默取最新值。

**按件资产绑定（`asset_bindings[]`）**：layout 响应额外携带每个 `slot_id` 的资产绑定。当前小程序户型布局页 **2D 彩平不消费 `plan_2d`**，改为使用仓库内固定品类俯视 PNG；`asset_bindings` 仍下发，供 3D 预览与后续扩展：

| 字段 | 说明 |
| --- | --- |
| `asset_bindings[].slot_id` | 家具稳定 ID，与 `rooms[].items[].slot_id` 对应 |
| `asset_bindings[].status` | `resolved` / `unresolved`（无匹配资产时） |
| `asset_bindings[].plan_2d` | 2D 俯视贴图（`webp`），`uri` 为签名 URL；资产缺失该产物时为 `null` |
| `asset_bindings[].preview_lod2` | 轻量 3D 缩略 LOD（可选），资产缺失时为 `null` |
| `asset_bindings[].design_asset_id` / `content_version` | 命中的资产与版本，`unresolved` 时为 `null` |

口径说明：layout 绑定在**用户未选风格**时也会给出（此时不做风格过滤，仅按 slot + 房间类型 + 就绪资产匹配），**不代表最终 3D 编译结果**；最终以 §7 的 manifest 为准，两者允许偏差。户型布局页 2D 家具图使用固定品类 PNG，缺图才色块；`unresolved` 不影响 2D 品类图标。

## 6. 渲染任务

### 6.1 创建渲染任务（逐空间）

```http
POST /api/v1/render-jobs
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
| `style_template_id` | string | 是 | 风格模板 ID（来自 `GET /style-templates`） |
| `structure_snapshot_id` | string | 否 | 绑定布局确认页快照；有值时出图必须用该快照 |
| `structure_room_ids` | string[] | 否 | 逐空间渲染：为空=整户所有房间；非空=只渲这些 `structure_room_id` |
| `room_cameras` | array | 否 | 所见即所得机位：每个待渲房间必须提交完整用户相机 `CameraViewportContractV2` |
| `room_name_overrides` | array | 否 | 空间名称覆盖 |

约束：`structure_room_ids` 与 `room_cameras[].room_id` 内均不允许重复。

### 6.2 查询渲染结果

```http
GET /api/v1/render-jobs/{job_id}
Authorization: Bearer <session_token>
```

响应包含 `scenes` 列表，每个场景含 `status`、`image_url`（AI 效果图签名 URL）、`completed_scene_count`/`failed_scene_count` 等。小程序用轮询方式跟踪进度；失败场景可调用 `POST /api/v1/render-jobs/{job_id}/scenes/{scene_id}/retry` 重试。

## 7. 场景 3D 资产（manifest 与签名 URL）

这是小程序加载"带家具 3D 预览"的核心契约。

### 7.1 免费预览（推荐入口，不建任务、不扣额度、不触发 AI）

```http
POST /api/v1/structure-snapshots/{structure_snapshot_id}/preview-artifact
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
PUT /api/v1/render-jobs/{job_id}/scenes/{scene_id}/preview-artifact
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

## 8. 契约包版本对齐

- 小程序通过版本化包 `@tonycc/api-client`（当前 `0.3.0`）获取 TypeScript 类型，固定使用精确版本。
- `0.2.0 → 0.3.0` 为破坏性（0.x 阶段 minor 即 breaking）：删除的是**管理端运维契约**的 `DesignAssetVersionView.lods` 响应字段与 `DesignAssetLodView` 类型（该字段本就面向管理端，非小程序 manifest）。小程序 manifest 侧的 `preview_lod`/`render_lod` 兼容别名在 0.3.0 内**仍保留且语义不变**，旧版小程序不受本次删除影响。
- 平台对 API request/response/枚举/状态机的破坏性变更（删字段、改名、改类型、改枚举、改状态流转）会先发新版契约包并保留兼容窗口；小程序升级到新版前，平台对线上当前版与待发布版维持向后兼容。
- 小程序**不要**自行拼接口路径以外的内部结构（如 COS 对象键、`storage://` 句柄），一律使用响应里给出的字段。

## 9. 错误处理建议

| HTTP 状态 | 典型场景 | 小程序处理建议 |
| --- | --- | --- |
| `401` | session_token 缺失/过期/被撤销 | 清除本地 token，重新 `wx.login` 走登录 |
| `403` | 访问了无权限资源（如管理端接口） | 检查是否误用 `/admin/*`；C 端不出现则为异常 |
| `404` | 快照/任务/场景不存在 | 回到上一步重新获取，提示用户 |
| `422` | 请求体校验失败 / 编译失败（`asset_not_ready` 等） | 展示错误信息，不自动重试 |
| `429` | 额度/限流 | 提示当日额度不足或稍后重试 |
| `5xx` | 服务异常 | 有限次数重试并保留现场 |

## 10. 当前实现边界

- 本文描述的接口以后端路由与 OpenAPI schema 为准；逐字段定义见 `packages/api-client/openapi.json`。
- 渲染结果图、场景 GLB、家具 LOD、layout `asset_bindings` 的 `plan_2d`/`preview_lod2` 均通过签名 URL 访问，小程序不直连对象存储。
- 小程序完全移除本地家具模型/贴图映射，仅依赖服务端签名 URL；未就绪资产用色块兜底（§5.3 / §7.4）。
- 逐空间渲染以 `room_cameras` 提交的完整相机为真源；系统不再提供系统最佳视角或 2D 机位双轨。
- 小程序首屏场景模型总下载量目标不超过 8 MiB（硬上限 10–12 MiB），真机指标验收在小程序仓库侧进行。
