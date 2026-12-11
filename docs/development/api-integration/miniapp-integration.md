# 微信小程序对接说明

本文面向微信小程序项目（独立仓库 `wangjia-sh-app`），说明小程序如何接入本平台的身份认证、户型导入、方案出图与渲染结果接口。

本仓库只包含平台侧 API 与契约包，不包含小程序源码。户型方案（墙体、门窗、空间、家具）由小程序在本机编辑和保存，平台不保存用户方案；出图时随请求提交方案文档。

> 契约权威来源：FastAPI 暴露的 OpenAPI schema（`packages/api-client/openapi.json`）与生成的 TypeScript 类型（`@tonycc/api-client`）。本文是流程说明，字段级定义以 OpenAPI 为准。

## 1. 接入方式

### 1.1 API Base URL

| 环境 | Base URL |
| --- | --- |
| 生产（trial/release） | `https://gzzyai.com` |
| 本地联调 | `http://127.0.0.1:8001`（本仓库 `npm run start:local`） |

小程序请求按路径拼接，例如：

```text
https://gzzyai.com/api/v1/auth/wechat-login
https://gzzyai.com/api/v1/plan-render-jobs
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

均为 C 端接口，除登录与应用配置外需 `Authorization` 头：

| 阶段 | 方法 | 接口 | 用途 |
| --- | --- | --- | --- |
| 配置 | `GET` | `/api/v1/app-config` | 读取小程序公开开关（无需鉴权），如 `consult_lead_enabled` |
| 登录 | `POST` | `/api/v1/auth/wechat-login` | 微信登录，得 `session_token` |
| 登录 | `POST` | `/api/v1/users/me/phone/wechat` | 绑定手机号（微信手机号授权 code） |
| 登录 | `POST` | `/api/v1/auth/consumer-logout` | 退出登录 |
| 额度 | `GET` | `/api/v1/quotas/me/today` | 查询当日渲染额度 |
| 户型 | `GET` | `/api/v1/floorplans/areas` | 省/市区域目录（选城市） |
| 户型 | `GET` | `/api/v1/floorplans/communities/search` | 按城市 + 关键词搜索小区 |
| 户型 | `GET` | `/api/v1/floorplans/search` | 搜索户型（分页，返回 `total` + `items`） |
| 户型 | `POST` | `/api/v1/floorplans/{plan_id}/snapshots` | 导入户型，创建结构快照 |
| 户型 | `GET` | `/api/v1/structure-snapshots/{snapshot_id}` | 获取结构快照（墙体、门窗、空间） |
| 户型 | `GET` | `/api/v1/plan-layout-seeds/{structure_snapshot_id}` | 读取运营已保存的布局种子（无种子或结构不匹配返回 404） |
| 风格 | `GET` | `/api/v1/style-templates` | 风格模板列表（含 `cover_image_url`） |
| 出图 | `POST` | `/api/v1/plan-render-cameras` | 按方案预览各房间自动机位与换角度候选（不建单、不扣额） |
| 出图 | `POST` | `/api/v1/plan-furniture-models` | 获取结果页视角缩略图所需的风格家具 `preview_lod2` 模型（只读、不扣额） |
| 出图 | `POST` | `/api/v1/plan-render-jobs` | 为单个房间建效果图任务（扣 1 次额度） |
| 结果 | `GET` | `/api/v1/render-jobs/{job_id}` | 查询任务与效果图 |
| 结果 | `GET` | `/api/v1/users/me/render-jobs` | 我的任务列表 |
| 结果 | `GET` | `/api/v1/users/me/render-jobs/space-summary` | 结果页恢复各房间最新任务 |
| 结果 | `POST` | `/api/v1/render-jobs/{job_id}/scenes/{scene_id}/retry` | 失败房间免费重试 |
| 结果 | `POST` | `/api/v1/render-jobs/{job_id}/quota-reversal` | 失败任务退还额度 |
| 线索 | `POST` | `/api/v1/leads` | 提交咨询线索（`consult_lead_enabled` 关闭时返回 `403`） |

> `GET /api/v1/app-config` 返回 `{"consult_lead_enabled": true}`，由管理端运行配置控制、默认开启；小程序据此显示或隐藏咨询入口。关闭后提交线索返回 `403`（「咨询预约功能暂未开放。」）。
>
> 本地联调可用 `POST /api/v1/auth/dev-login` 代替微信登录，仅 `local` 环境可用，其他环境返回 `404`。

> 运维探活 `GET /healthz`、`GET /readyz` 无需鉴权，可用于联调前自检。

## 3. 调用流程

```mermaid
sequenceDiagram
  participant MP as 小程序
  participant API as 平台 API

  MP->>API: POST /auth/wechat-login（wx.login code）
  API-->>MP: session_token + phone_bound
  MP->>API: GET /floorplans/areas → /communities/search → /floorplans/search
  MP->>API: POST /floorplans/{plan_id}/snapshots
  API-->>MP: snapshot_id
  MP->>API: GET /structure-snapshots/{snapshot_id}
  MP->>MP: 生成方案文档，本机编辑并保存（墙体、门窗、空间、家具）
  MP->>API: GET /style-templates（选风格）
  MP->>API: POST /plan-render-cameras（document，candidate_count）
  API-->>MP: 各房间 camera 与 candidates（绘制视角缩略图 / 换个角度）
  MP->>API: POST /plan-render-jobs（plan_id，document，room_id，style，camera?）
  API-->>MP: RenderJob（scenes[].plan_room_id 对应编辑器房间）
  MP->>API: GET /render-jobs/{job_id}（轮询）
  API-->>MP: 效果图签名 URL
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

## 5. 户型导入

### 5.1 搜索户型

#### 5.1.1 选城市与小区

```http
GET /api/v1/floorplans/areas
Authorization: Bearer <session_token>
```

```http
GET /api/v1/floorplans/communities/search?area_id=<城市区域ID>&keyword=<小区关键词>
Authorization: Bearer <session_token>
```

- `area_id`：来自 `/floorplans/areas` 中目标城市的 `id`（例如佛山市 `294`）。
- `keyword`：小区名关键词，至少 2 个字符。
- 响应为小区数组，每项含 `community_id`、`name`、`city_name` 等；用户选定一条后进入户型列表。

#### 5.1.2 搜索户型（分页）

```http
GET /api/v1/floorplans/search?community_id=<小区ID>&area_id=<城市区域ID>&keyword=<关键词>&start=0&num=20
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

### 5.2 导入户型

```http
POST /api/v1/floorplans/{plan_id}/snapshots
Authorization: Bearer <session_token>
```

返回结构快照；`GET /api/v1/structure-snapshots/{snapshot_id}` 读取墙体、门窗与空间。小程序首次组布局时可调用 `GET /api/v1/plan-layout-seeds/{structure_snapshot_id}` 优先拉取运营已保存的布局种子（无种子或结构不匹配返回 `404`），再对空房间执行默认算法布局。小程序据此生成方案文档（`PlanDocument`），`source.kujialePlanId` 与 `source.structureSnapshotId` 记录来源，之后的编辑只在本机进行。

## 6. 方案出图

### 6.1 预览机位（可选）

```http
POST /api/v1/plan-render-cameras
Authorization: Bearer <session_token>
Content-Type: application/json
```

请求体：`plan_id`、`document`、可选 `room_ids`（缺省为全部房间）、可选 `candidate_count`（1–4，缺省 1）。响应 `cameras[]` 逐房间给出 `camera`（与建单不传机位时的自动取景一致）与 `candidates`（按得分排序的换角度候选，第一个即 `camera`）；无法取景的房间 `camera` 为空并带 `error_code`（如 `document_room_unrenderable`、`no_safe_camera`）。不建单、不扣额。

### 6.2 结果页风格家具模型（可选）

```http
POST /api/v1/plan-furniture-models
Authorization: Bearer <session_token>
Content-Type: application/json
```

请求体：`style_template_id` 与方案家具列表（`key`、`category_id`、宽深高毫米、可选 `room_type`，1–200 项）。逐项返回 `PlanFurnitureModel`：`resolved` 时返回资产 ID、轻量 `preview_lod2` 模型的 `content_hash`、短时签名 `url`（有效期见 `url_expires_in_seconds`，不得持久化）、`byte_size` 与 `default_orientation_deg`；无合适资产时为 `unavailable`（保留参数化模型）。仅用于结果页视角缩略图，只读、不扣额。

### 6.3 建单

```http
POST /api/v1/plan-render-jobs
Authorization: Bearer <session_token>
Idempotency-Key: <客户端生成的唯一键>
Content-Type: application/json
```

请求体：`plan_id`、`document`、`room_id`（文档中的房间 ID）、`style_template_id`、可选 `camera`（`eye`/`target` 为文档世界毫米坐标，眼高 1200–2300、注视高 300–1800、水平视场 50°–74°）。不传 `camera` 时服务端自动取景。

- 每个房间单独建单，扣 1 次额度；同一 `Idempotency-Key` 重放返回同一任务。
- 家具布局以提交的文档为准，服务端不重新求解；任务记录文档正文与哈希。
- 响应为 `RenderJob`，`scenes[].plan_room_id` 对应编辑器房间。

### 6.4 结果与重试

- 轮询 `GET /api/v1/render-jobs/{job_id}`，成功后读取效果图签名 URL。
- 进入结果页时用 `GET /api/v1/users/me/render-jobs/space-summary` 恢复各房间最新任务。
- 失败房间调用 `.../scenes/{scene_id}/retry` 免费重试；重试用完后再次生成需新建任务（扣额，应先确认）。

## 7. api-client 版本与契约消费

- 小程序通过 `@tonycc/api-client` 获取 TypeScript 类型，**固定精确版本**。小程序仓库当前锁定 **0.28.0**（`vendor/tonycc-api-client-0.28.0.tgz`）；平台最新本地候选合同为 **0.44.0**（均未发布 registry），完整版本说明见 `packages/api-client/README.md`。
- 小程序在用接口中，0.28.0 之后只有 0.31.0 新增的 `GET /api/v1/plan-layout-seeds/{structure_snapshot_id}`，0.28.0 的生成类型不含该接口；其余在用接口从 0.28.0 至今请求与响应均未变化。需要该接口的类型时，将小程序升级到 0.31.0 或更高版本的契约包。
- C 端相关近期变更：0.24.0 新增 `/plan-render-jobs`；0.25.0 新增 `/plan-render-cameras`；0.26.0 新增换角度候选；0.27.0 删除云端方案同步接口；0.28.0 新增 `/plan-furniture-models`；0.31.0 新增 `/plan-layout-seeds/{structure_snapshot_id}`。
- 小程序不要自行拼对象存储键或 `storage://` 句柄，一律使用响应中的签名 URL。

## 8. 错误处理建议

方案出图接口的错误响应 `detail` 为 `{code, message}`：

| HTTP 状态 | 典型 `code` | 小程序处理建议 |
| --- | --- | --- |
| `400` | `plan_mismatch` | 文档来源与 `plan_id` 不一致，检查本机方案 |
| `401` | — | 清除本地 token，重新 `wx.login` |
| `404` | `structure_snapshot_not_found`、`style_template_unavailable` | 重新导入户型或重新选风格 |
| `409` | `room_render_in_progress` | 该房间已有进行中的任务，继续轮询原任务 |
| `422` | `document_room_missing`、`document_room_unrenderable`、`no_safe_camera`、`input_camera_invalid` 等 | 展示文案，不盲目重试；机位无效时改用自动取景 |
| `429` | — | 当日额度不足或限流 |
| `503` | `ai_model_not_configured` | 服务暂不可用，稍后重试 |
| `5xx` | `scene_spec_build_failed` 等 | 有限次数重试并保留现场 |

## 9. 当前实现边界

- 平台多租户环境下，小程序默认对接环境变量 `AI_INTERIOR_MINIAPP_TENANT_ID` 指定的租户（支持填写 `tenants.id` 或 `tenants.code`，留空或未配置时默认回退 `system_default`）；对应租户须处于 `active` 状态并配齐微信凭据、默认 AI 模型与风格/模型资产。
- 平台不保存用户方案；方案丢失只能由小程序本机恢复。
- 每次出图冻结提交时的文档与机位，之后修改方案不影响已建任务。
- 效果图通过签名 URL 访问，小程序不直连对象存储。
