# 页面字段矩阵与 API 契约输入

> **历史文档（2026-08-11 标注）**：本文为 MVP 阶段页面字段与契约输入矩阵，当前 API
> 契约以后端 FastAPI/OpenAPI 导出（`packages/api-client/openapi.json`）为唯一来源。
> 内容保留供决策追溯，不再作为契约依据。

- 日期: 2026-05-02
- 状态: Approved
- 范围: 小程序、Web 管理端、配置页面组、MVP API 契约输入

## 1. 字段矩阵使用方式

本矩阵用于把页面原型转化为后端 API schema 输入。任务 2 定义 OpenAPI schema 时，应优先覆盖本文件中标记为 MVP 必需的页面和接口。

字段说明:

- 展示字段: 页面需要读取并展示的数据
- 提交字段: 页面会提交给后端的数据
- 依赖 API: 页面需要调用的接口
- 依赖状态: 页面需要识别的枚举或业务状态
- 页面状态: 加载态、空态和失败态

## 2. 小程序页面字段矩阵

| 页面 | 使用场景 | 展示字段 | 提交字段 | 依赖 API | 依赖状态 | 页面状态 | MVP 必需 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 登录页 | 建立微信用户身份 | 产品名称、价值说明、隐私协议入口 | 微信登录凭证 `code` | `POST /../development/api-integration/v1/auth/wechat-login` | 登录态 | 加载、授权失败、网络失败 | 是 |
| 手机号绑定页 | 获取咨询转化联系方式 | 用户标识、微信手机号授权按钮、绑定说明 | 微信手机号授权凭证 `code` | `POST /../development/api-integration/v1/users/me/phone/wechat` | 手机号绑定状态 | 加载、授权失败、绑定失败 | 是 |
| 选择户型页 | 按省市、小区关键词和筛选条件选择户型 | 省市、小区关键词、房型筛选、面积筛选、匹配数量、户型名称、房室厅卫、面积、小区名称、缩略图、选中状态 | `city`、`community_keyword`、`room_filter`、`area_filter`、`selected_plan_id` | `GET /../development/api-integration/v1/users/me/quota`、`GET /../development/api-integration/v1/floorplans/search` | 额度状态、搜索状态、选中状态 | 加载、空结果、户型服务失败、搜索超时 | 是 |
| 确认户型页 | 默认同时支持空间命名和受控编辑明确非承重的室内直墙 | 原始或派生 `structure_snapshot_id`、房间/墙体/门窗/结构构件、2D/鸟瞰、墙体资格、选中墙体、允许操作、阻塞原因、面积变化、撤销/重做状态、非施工依据提示 | 空间名称覆盖；`Idempotency-Key`；`operations[]` 中的 `operation_id`、`type`、`wall_id`、`delta_x_mm`、`delta_y_mm`、`remove_hosted_openings` | `POST /../development/api-integration/v1/floorplans/{plan_id}/snapshots`、`GET /../development/api-integration/v1/structure-snapshots/{snapshot_id}`、`GET /../development/api-integration/v1/structure-snapshots/{snapshot_id}/wall-edit-capabilities`、`POST /../development/api-integration/v1/structure-snapshots/{snapshot_id}/wall-edits` | 默认交互、墙体未选中/已选中/移动中、墙体资格、草稿脏状态、提交状态 | 结构加载失败、资格加载失败、墙体不可编辑、非法几何、幂等冲突、版本冲突、放弃未提交编辑 | 是 |
| 风格选择页 | 为当前结构快照选择固定风格 | 已选户型、当前 `structure_snapshot_id`、剩余次数、风格名称、描述、预览图、适用说明 | `structure_snapshot_id`、`style_template_id` | `GET /../development/api-integration/v1/users/me/quota`、`GET /../development/api-integration/v1/style-templates` | 额度状态、模板启用状态 | 加载、模板为空、次数不足、快照失效 | 是 |
| 户型布局确认页 | 确认和调整当前结构快照上的家具布局 | `structure_snapshot_id`、结构哈希、草稿/彩平/鸟瞰状态、房间布局、布局 revision、覆盖失效状态 | `expected_revision`、房间和家具覆盖 | `GET /../development/api-integration/v1/structure-snapshots/{snapshot_id}`、`GET /../development/api-integration/v1/structure-snapshots/{snapshot_id}/layout`、`PUT /../development/api-integration/v1/structure-snapshots/{snapshot_id}/layout` | 布局加载状态、展示阶段、覆盖版本 | 快照无权读取、布局失败、保存冲突、旧覆盖失效 | 是 |
| 选择空间与相机页 | 选择待渲空间并冻结用户相机 | 当前结构、家具布局、空间列表、3D 预览、剩余额度 | `plan_id`、`style_template_id`、`structure_snapshot_id`、`structure_room_ids`、`room_name_overrides`、`room_cameras` | `POST /../development/api-integration/v1/render-jobs` | 空间选择、相机完整性、额度状态、任务创建状态 | 派生快照无权使用、相机缺失、额度不足、创建失败 | 是 |
| 生成等待页 | 轮询渲染任务状态 | 任务状态、已完成房间数、总房间数、已等待时长、风格名、户型摘要 | 无 | `GET /../development/api-integration/v1/render-jobs/{job_id}` | `CREATED`、`PLAN_RESOLVED`、`STRUCTURE_READY`、`RENDERING`、`PARTIAL_READY`、`SUCCEEDED`、`FAILED`、`EXPIRED` | 轮询中、轮询失败、超时、任务不存在 | 是 |
| 结果页 | 展示成功或部分成功结果 | 户型摘要、风格名、任务状态、房间类型、图片 URL、场景状态、失败摘要 | 无 | `GET /../development/api-integration/v1/render-jobs/{job_id}` | 任务状态、场景状态、资产状态 | 图片加载失败、无可展示图片、部分成功 | 是 |
| 咨询留资页 | 提交独立装修咨询线索 | 手机号、联系人、城市、备注 | `phone`、`contact_name`、`city`、`note` | `POST /../development/api-integration/v1/leads` | 线索提交状态 | 必填缺失、提交失败 | 是 |

## 3. Web 管理端页面字段矩阵

| 页面 | 使用场景 | 展示字段 | 提交字段 | 依赖 API | 依赖状态 | 页面状态 | MVP 必需 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Dashboard | 查看核心运营状态 | 今日任务数、成功数、部分成功数、失败数、平均等待时长、线索数、转化率、成本估算、接口失败率、队列积压 | 日期范围、风格模板、AI 供应商、任务状态 | `GET /../development/api-integration/v1/admin/dashboard/summary` | 任务状态、供应商状态 | 加载、无数据、指标失败 | 是 |
| 用户列表 | 查询用户和额度使用 | 用户 ID、openid 摘要、手机号脱敏、注册时间、最近活跃、剩余次数、累计任务数、累计线索数、用户状态 | 手机号、用户 ID、注册时间、用户状态 | `GET /../development/api-integration/v1/admin/users`、`GET /../development/api-integration/v1/admin/users/{user_id}` | 用户状态、额度状态 | 加载、无结果、查询失败 | 是 |
| 渲染任务列表 | 监控渲染任务 | 任务 ID、用户、手机号脱敏、户型摘要、风格、AI 供应商、状态、场景数量、创建时间、等待时长、失败摘要 | 状态、时间、风格、AI 供应商、城市、失败筛选 | `GET /../development/api-integration/v1/admin/render-jobs` | 任务状态、场景状态 | 加载、无任务、查询失败 | 是 |
| 渲染任务详情 | 排查任务并重试失败场景 | 任务信息、用户、户型快照、`structure_snapshot_id`、原始/派生类型、`source_structure_snapshot_id`、`edit_revision`、结构摘要、风格、AI 模型、时间线、场景、资产、失败原因、外部请求 ID、操作日志 | `scene_id`、重试原因 | `GET /../development/api-integration/v1/admin/render-jobs/{job_id}`、`POST /../development/api-integration/v1/admin/render-scenes/{scene_id}/retry` | 任务状态、场景状态、重试状态 | 加载、重试失败、资产失效 | 是 |
| 风格模板管理 | 管理小程序展示模板 | 模板 ID、code、名称、排序、启用状态、预览图、房间类型、绑定策略、修改人、修改时间 | 名称、描述、排序、启用状态、预览图、prompt 引用、房间类型 | `GET /../development/api-integration/v1/admin/style-templates`、`POST /../development/api-integration/v1/admin/style-templates`、`PATCH /../development/api-integration/v1/admin/style-templates/{template_id}` | 模板启用状态 | 加载、保存失败、模板冲突 | 是 |
| 线索管理 | 管理咨询线索 | 线索 ID、用户、手机号脱敏、联系人、城市、可选户型/风格/任务关联、线索状态、创建时间、跟进时间 | 线索状态、跟进备注 | `GET /../development/api-integration/v1/admin/leads`、`GET /../development/api-integration/v1/admin/leads/{lead_id}`、`PATCH /../development/api-integration/v1/admin/leads/{lead_id}` | 线索状态 | 加载、无结果、更新失败 | 是 |
| LLM / AI 供应商配置 | 管理 AI 渲染供应商 | 供应商 ID、名称、code、启用状态、默认供应商、endpoint、密钥状态、密钥后缀或引用、默认模型、尺寸、超时、重试、并发、成本、测试结果 | 名称、启用状态、默认标记、endpoint、新密钥、模型、尺寸、超时、重试、并发、成本阈值 | `GET /../development/api-integration/v1/admin/config/ai-providers`、`POST /../development/api-integration/v1/admin/config/ai-providers`、`PATCH /../development/api-integration/v1/admin/config/ai-providers/{provider_id}`、`POST /../development/api-integration/v1/admin/config/ai-providers/{provider_id}/test` | 供应商状态、密钥状态、测试状态 | 加载、保存失败、测试失败 | 是 |
| 每日免费额度配置 | 控制生成成本 | 默认每日免费次数、额度限制开关、单用户最大任务数、修改人、修改时间 | 默认次数、限制开关、最大任务数 | `GET /../development/api-integration/v1/admin/config/quota`、`PATCH /../development/api-integration/v1/admin/config/quota` | 配置状态 | 加载、保存失败 | 是 |
| 渲染策略配置 | 控制渲染范围和质量 | 默认房间类型、每房间图片数、轮询间隔、等待预算、质检开关、部分成功开关、最大重试次数、默认供应商 | 房间类型、图片数、轮询间隔、等待预算、重试次数、质检阈值、部分成功开关 | `GET /../development/api-integration/v1/admin/config/rendering`、`PATCH /../development/api-integration/v1/admin/config/rendering` | 配置状态、供应商状态 | 加载、保存失败、配置冲突 | 是 |
| 酷家乐接入配置 | 管理户型来源接入模式 | 当前模式、app ID 摘要、密钥状态、endpoint、测试时间、测试结果、限流配置 | 接入模式、endpoint、app ID、新 app secret、超时、限流 | `GET /../development/api-integration/v1/admin/config/kujiale`、`PATCH /../development/api-integration/v1/admin/config/kujiale`、`POST /../development/api-integration/v1/admin/config/kujiale/test` | 接入模式、密钥状态、测试状态 | 加载、保存失败、测试失败 | 是 |
| 运营开关配置 | 控制前台关键开关 | 生成入口开关、咨询入口开关、模板展示开关、部分成功展示开关、自动重试开关、维护公告 | 开关值、公告文案、生效时间 | `GET /../development/api-integration/v1/admin/config/feature-flags`、`PATCH /../development/api-integration/v1/admin/config/feature-flags` | 开关状态 | 加载、保存失败 | 是 |

## 4. 核心 API 契约输入

任务 2 定义 OpenAPI schema 时，至少需要覆盖以下 request / response。

### 4.1 用户与额度

- `POST /../development/api-integration/v1/auth/wechat-login`
  - request: `code`
  - response: `user_id`、`session_token`、`phone_bound`
- `POST /../development/api-integration/v1/users/me/phone/wechat`
  - request: `code`
  - response: `user_id`、`phone_masked`、`phone_bound`
- `GET /../development/api-integration/v1/users/me/quota`
  - response: `daily_free_limit`、`used_count`、`remaining_count`、`quota_date`

### 4.2 户型与快照

- `GET /../development/api-integration/v1/floorplans/search`
  - request: `city`、`community_keyword`、`room_filter`、`area_filter`
  - response: `plan_id`、`city`、`community_name`、`layout_name`、`area`、`rooms_summary`、`thumbnail_url`
- `POST /../development/api-integration/v1/floorplans/{plan_id}/snapshots`
  - response: `floorplan_snapshot_id`、`structure_snapshot_id`、`plan_summary`、`structure_available`
- `GET /../development/api-integration/v1/structure-snapshots/{snapshot_id}`
  - response: `id`、`source_plan_id`、`rooms`、`walls`、`openings`、`structural_elements`
- `GET /../development/api-integration/v1/structure-snapshots/{snapshot_id}/wall-edit-capabilities`
  - response: `structure_snapshot_id`、`walls[].wall_id`、`editable`、`allowed_operations`、`blocked_reason`、`adjacent_room_ids`
- `POST /../development/api-integration/v1/structure-snapshots/{snapshot_id}/wall-edits`
  - header: `Idempotency-Key`
  - request: `operations[]`，操作类型仅允许 `MOVE_WALL`、`DELETE_WALL`
  - response: `source_structure_snapshot_id`、`structure_snapshot`、`edit_revision`、`changed_room_ids`、`removed_room_ids`、`removed_opening_ids`、`warnings`
  - errors: `404` 快照不存在或无权读取；`409` 幂等/结构版本冲突；`422` 资格、操作或几何校验失败
- `GET /../development/api-integration/v1/structure-snapshots/{snapshot_id}/layout`
  - response: `structure_snapshot_id`、`structure_hash`、`schema_version`、`rooms`、`layout_revision`、`override_stale`
- `PUT /../development/api-integration/v1/structure-snapshots/{snapshot_id}/layout`
  - request: `expected_revision`、`rooms`

### 4.3 风格模板

- `GET /../development/api-integration/v1/style-templates`
  - response: `template_id`、`code`、`name`、`description`、`preview_image_url`、`enabled`、`display_order`
- `GET /../development/api-integration/v1/admin/style-templates`
- `POST /../development/api-integration/v1/admin/style-templates`
- `PATCH /../development/api-integration/v1/admin/style-templates/{template_id}`

### 4.4 渲染任务

- `POST /../development/api-integration/v1/render-jobs`
  - request: `plan_id`、`style_template_id`、`structure_snapshot_id`、`structure_room_ids`、`room_name_overrides`、`room_cameras`
  - response: `job_id`、`status`、`remaining_quota`
- `GET /../development/api-integration/v1/render-jobs/{job_id}`
  - response: `job_id`、`status`、`plan_summary`、`style_template`、`scenes`、`assets`、`completed_scene_count`、`failed_scene_count`
- `GET /../development/api-integration/v1/admin/render-jobs`
- `GET /../development/api-integration/v1/admin/render-jobs/{job_id}`
- `POST /../development/api-integration/v1/admin/render-scenes/{scene_id}/retry`

### 4.5 咨询线索

- `POST /../development/api-integration/v1/leads`
  - request: `phone`、`contact_name`、`city`、`note`
  - response: `lead_id`、`status`，任务、户型和风格关联为空
- `GET /../development/api-integration/v1/admin/leads`
- `GET /../development/api-integration/v1/admin/leads/{lead_id}`
- `PATCH /../development/api-integration/v1/admin/leads/{lead_id}`

### 4.6 管理端用户

- `GET /../development/api-integration/v1/admin/users`
- `GET /../development/api-integration/v1/admin/users/{user_id}`

### 4.7 管理端配置

- `GET /../development/api-integration/v1/admin/config/ai-providers`
- `POST /../development/api-integration/v1/admin/config/ai-providers`
- `PATCH /../development/api-integration/v1/admin/config/ai-providers/{provider_id}`
- `POST /../development/api-integration/v1/admin/config/ai-providers/{provider_id}/test`
- `GET /../development/api-integration/v1/admin/config/quota`
- `PATCH /../development/api-integration/v1/admin/config/quota`
- `GET /../development/api-integration/v1/admin/config/rendering`
- `PATCH /../development/api-integration/v1/admin/config/rendering`
- `GET /../development/api-integration/v1/admin/config/kujiale`
- `PATCH /../development/api-integration/v1/admin/config/kujiale`
- `POST /../development/api-integration/v1/admin/config/kujiale/test`
- `GET /../development/api-integration/v1/admin/config/feature-flags`
- `PATCH /../development/api-integration/v1/admin/config/feature-flags`

## 5. 必需状态枚举

### 5.1 渲染任务状态

```text
CREATED
PLAN_RESOLVED
STRUCTURE_READY
RENDERING
PARTIAL_READY
SUCCEEDED
FAILED
EXPIRED
```

### 5.2 场景状态

```text
PENDING
RENDERING
SUCCEEDED
FAILED
RETRYING
MANUAL_REVIEW
```

### 5.3 线索状态

```text
NEW
CONTACTED
INVALID
CLOSED
```

### 5.4 配置状态

```text
ENABLED
DISABLED
TESTING
ERROR
```

### 5.5 外部接入模式

```text
MOCK
REAL
```

### 5.6 墙体编辑操作与阻塞原因

操作类型:

```text
MOVE_WALL
DELETE_WALL
```

墙体资格阻塞原因:

```text
EXTERIOR_WALL
CURVED_OR_UNSUPPORTED_WALL
LOAD_BEARING_WALL
UNKNOWN_LOAD_BEARING
INVALID_ADJACENCY
STRUCTURAL_ELEMENT_CONFLICT
```

## 6. MVP 范围检查

本矩阵未纳入以下非 MVP 能力:

- 用户上传户型图
- 自由文本风格输入
- 支付和会员
- 用户侧完整任务中心
- 复杂内容社区
- 完整 RBAC 配置后台
- 明文展示或保存真实密钥
- 批量导出真实隐私数据
- CRM 分配规则
- 多租户管理

## 7. 安全与隐私字段规则

- 手机号默认脱敏展示。
- 密钥字段只允许新增或重置，不允许读取明文。
- 外部接口原始响应默认只展示摘要。
- 管理端高风险配置变更必须记录审计日志。
- 测试连接接口不得把完整密钥、完整原始响应或真实隐私数据写入日志。
