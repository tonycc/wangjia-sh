# 微信小程序对接说明

本文面向微信小程序项目（独立仓库 `wangjia-sh-app`），说明小程序如何接入本平台的身份认证、户型导入、4:3 同源底图直通出图、多轮对话微调、结果展示与咨询留资接口。

本仓库只包含平台侧 API 与契约包，不包含小程序源码。户型方案（墙体、门窗、空间、家具）由小程序在本机编辑和保存，平台不保存小程序用户方案；出图时由小程序 3D 视图本地导出 `4:3` 透视底图并随单请求提交。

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

小程序 `request` / `uploadFile` 合法域名需在小程序后台配置生产域名；本地联调可在开发者工具勾选"不校验合法域名"。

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
| 额度 | `GET` | `/api/v1/quotas/me/today` | 查询当日渲染额度（默认每日免费 `5` 次） |
| 户型 | `GET` | `/api/v1/floorplans/areas` | 省/市区域目录（选城市） |
| 户型 | `GET` | `/api/v1/floorplans/communities/search` | 按城市 + 关键词搜索小区 |
| 户型 | `GET` | `/api/v1/floorplans/search` | 搜索户型（分页，返回 `total` + `items`） |
| 户型 | `POST` | `/api/v1/floorplans/{plan_id}/snapshots` | 导入户型，创建结构快照 |
| 户型 | `GET` | `/api/v1/structure-snapshots/{snapshot_id}` | 获取结构快照（墙体、门窗、空间） |
| 户型 | `GET` | `/api/v1/plan-layout-seeds/{structure_snapshot_id}` | 读取运营已保存的布局种子（无种子或结构不匹配返回 404） |
| 风格 | `GET` | `/api/v1/style-templates` | 风格模板列表（含 `cover_image_url`） |
| 出图 | `POST` | `/api/v1/plan-render-jobs` | 单请求 `multipart/form-data` 直通建单（上传 `4:3` 底图或基于 `parent_job_id` 微调，扣 1 次额度） |
| 结果 | `GET` | `/api/v1/render-jobs/{job_id}` | 查询任务状态、底图与效果图签名 URL |
| 结果 | `GET` | `/api/v1/users/me/render-jobs` | 我的渲染任务列表 |
| 结果 | `GET` | `/api/v1/users/me/render-jobs/space-summary` | 结果页恢复各房间最新任务 |
| 线索 | `POST` | `/api/v1/leads` | 提交咨询线索（可关联 `render_job_id` / `floor_plan_snapshot_id` / `style_template_id`，开关关闭时返回 `403`） |

> `GET /api/v1/app-config` 返回 `{"consult_lead_enabled": true}`，由管理端运行配置控制、默认开启；小程序据此显示或隐藏咨询入口。关闭后提交线索返回 `403`（「咨询预约功能暂未开放。」）。
>
> **0.65.0 已下线接口**：`/api/v1/plan-render-cameras`（改由 `@tonycc/plan-editor` 本地 `recommendRoomCameras` 计算）、`/api/v1/plan-furniture-models`、`/api/v1/render-jobs/{job_id}/scenes/{scene_id}/retry`、`/api/v1/render-jobs/{job_id}/quota-reversal`（超时或失败已统一由服务端自动退额）。
>
> 本地联调可用 `POST /api/v1/auth/dev-login` 代替微信登录，仅 `local` 环境可用，其他环境返回 `404`。
>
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
  MP->>MP: 生成方案文档，本机编辑并保存；本地 recommendRoomCameras 计算 4:3 焦点机位
  MP->>API: GET /style-templates（选风格）
  MP->>MP: 3D 视图离屏导出 1280×960 JPEG（≤1MB，占位家具素模化 + 提取可见素模类别）
  MP->>API: POST /plan-render-jobs（multipart: base_image + payload）
  API-->>MP: RenderJob（QUEUED）
  MP->>API: GET /render-jobs/{job_id}（轮询）
  API-->>MP: 4:3 成品效果图签名 URL（1536×1152，含 AIGC 标识）
  MP->>API: POST /plan-render-jobs（可选：parent_job_id + user_prompt 多轮微调）
  MP->>API: POST /leads（可选：关联 render_job_id + style_template_id 提交咨询）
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

## 6. 方案出图（4:3 直通渲染与多轮微调）

### 6.1 本地焦点机位与 3D 底图导出

- **焦点机位推荐**：直接调用 `@tonycc/plan-editor` 的 `recommendRoomCameras(document)`，零网络请求；独立房间返回 1 个 `4:3` 室内人眼机位（垂直视场 `54°`），`living_dining` 客餐厅自动拆出「看客厅」与「看餐厅」双焦点。用户也可在 3D 视图中自由旋转缩放后直接拍当前画面。
- **离屏导出底图规范**：
  - 固定分辨率 **`1280 × 960`（`4:3` 横幅）**，编码为 **JPEG（建议 `quality = 0.88`）**，文件大小硬限制 **`≤ 1 MB`（1,048,576 字节）**。
  - 导出前等待场景内所有真实 `.glb` 模型加载完成，并临时隐藏选中框、高亮线等交互辅助元素。
  - **L1 素模/真模差异化**：程序化占位家具临时切换为暖灰石膏素模材质（`#d8d5ce`，`roughness: 0.85`），并提取当前相机视锥内可见的素模家具中文品类数组 `clay_categories`（去重，至多 20 项）；真实 `.glb` 家具与用户自定义的墙地面材质保留原材质贴图直出。

### 6.2 建单（首图生成 / 多轮微调）

```http
POST /api/v1/plan-render-jobs
Authorization: Bearer <session_token>
Idempotency-Key: <客户端生成的唯一键>
Content-Type: multipart/form-data
```

表单字段：

- `base_image`（文件）：首图生成时必传，`1280 × 960` JPEG（`≤ 1 MB`）；小程序侧使用 `wx.uploadFile` 上传。传 `parent_job_id` 做多轮微调时可不传。
- `payload`（JSON 字符串）：

```json
{
  "plan_id": "3FO3XO0QPN1B",
  "structure_snapshot_id": "snap-uuid",
  "room_id": "room-1",
  "room_type": "living_dining",
  "room_label": "客餐厅",
  "focal_zone": "living",
  "style_template_id": "style-modern-minimal",
  "clay_categories": ["沙发", "茶几", "壁挂电视"],
  "user_prompt": "灯光更温馨柔和一些"
}
```

- **多轮微调**：在 `payload` 中传入 `parent_job_id`（已成功生成的父任务 ID）和必填的 `user_prompt`（描述具体微调要求），服务端基于上一版成品图生成新版本（`version` 自动递增并串联 `root_job_id`），无需重新上传 `base_image`。
- **扣额与防呆**：每个任务扣 1 次额度（默认每日免费 `5` 次）；同一 `Idempotency-Key` 重放返回同一任务；底图校验不通过（如纯黑/纯白空白镜头 `422 base_image_blank`）会在扣额前拦截，**不消耗额度**。

### 6.3 结果查询、自动退额与合规标识

- 轮询 `GET /api/v1/render-jobs/{job_id}`，成功后读取 `result_image_url`（`4:3` 横幅，目标尺寸 `1536 × 1152`）与 `base_image_url`（用于原视角对比）。
- 进入结果页时用 `GET /api/v1/users/me/render-jobs/space-summary?structure_snapshot_id=...&style_template_id=...` 恢复各房间最新任务（返回 `spaces[]`，每项含 `room_id`、`job_id`、`status`、`result_image_url`、`updated_at`）。
- **超时与失败自动退额**：任务超过有效期（默认 10 分钟）或供应商/系统异常失败时，服务端自动将任务置为 `FAILED` 并在同事务内退还本次额度，无需客户端调用退额接口；用户可直接发起新任务。
- **画幅与 AIGC 标识**：小程序结果卡片与大图预览需适配 **`4:3` 横幅**；成品图已携带模型显式「AI生成」角标及 GB 45438-2025 隐式文件元数据，界面与保存提示同步保留「AI 生成效果图，仅供参考」。

### 6.4 咨询线索关联

```http
POST /api/v1/leads
Authorization: Bearer <session_token>
Content-Type: application/json
```

提交线索时建议一并携带 `render_job_id`、`floor_plan_snapshot_id`、`style_template_id`（均为可选），管理端线索详情将自动关联并展示对应的效果图。

## 7. api-client 版本与契约消费

- 小程序通过 `@tonycc/api-client` 获取 TypeScript 类型，**固定精确版本**。请升级至 **`0.65.0`**（含本次直通出图与多轮微调契约变更），同步升级 `@tonycc/plan-editor` 以获取本地 `recommendRoomCameras`。完整版本说明见 `packages/api-client/README.md`。
- C 端相关版本里程碑：
  - `0.31.0`：新增 `/plan-layout-seeds/{structure_snapshot_id}`。
  - `0.65.0`（破坏性升级）：`/plan-render-jobs` 切换为 `multipart/form-data` 4:3 底图直通建单并支持 `parent_job_id` 多轮微调；下线 `/plan-render-cameras`、`/plan-furniture-models`、`/scenes/{scene_id}/retry`、`/quota-reversal`；简化 `space-summary` 与 `RenderJob` 响应字段；`/leads` 支持关联 `render_job_id` / `floor_plan_snapshot_id` / `style_template_id`。
- 小程序不要自行拼对象存储键或 `storage://` 句柄，一律使用响应中的签名 URL。

## 8. 错误处理建议

方案出图接口的错误响应 `detail` 为 `{code, message}`（额度用尽 `409` 为字符串文案）：

| HTTP 状态 | 典型 `code` | 小程序处理建议 |
| --- | --- | --- |
| `401` | — | 清除本地 token，重新 `wx.login` |
| `404` | `style_template_unavailable`、`parent_job_not_found` | 提示重新选择风格或原效果图 |
| `409` | `room_render_in_progress` / 额度用尽 | 进行中则继续轮询原任务；额度用尽提示明日再试或引导预约设计师 |
| `422` | `base_image_blank`、`base_image_too_large`、`base_image_invalid_dimensions`、`refinement_prompt_required` | 直接展示 `message`（未扣额度）；空白底图引导调整 3D 镜头后重拍 |
| `503` | `ai_model_not_configured` | 服务暂不可用，稍后重试 |
| `5xx` | — | 有限次数重试并保留现场 |

## 9. 当前实现边界

- 平台多租户环境下，小程序默认对接环境变量 `AI_INTERIOR_MINIAPP_TENANT_ID` 指定的租户（支持填写 `tenants.id` 或 `tenants.code`，留空或未配置时默认回退 `system_default`）；对应租户须处于 `active` 状态并配齐微信凭据、默认 AI 模型与风格/模型资产。
- 平台不保存小程序用户方案；方案丢失只能由小程序本机恢复。
- 效果图通过签名 URL 访问，小程序不直连对象存储。
