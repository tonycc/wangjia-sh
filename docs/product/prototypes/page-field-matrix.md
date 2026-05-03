# 页面字段矩阵与 API 契约输入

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
| 登录页 | 建立微信用户身份 | 产品名称、价值说明、隐私协议入口 | `openid` 或微信登录凭证 | `POST /api/v1/auth/mock-wechat-login` | 登录态 | 加载、授权失败、网络失败 | 是 |
| 手机号绑定页 | 获取咨询转化联系方式 | 用户标识、手机号输入框、绑定说明 | `phone` | `POST /api/v1/users/me/phone` | 手机号绑定状态 | 加载、格式错误、绑定失败 | 是 |
| 户型搜索页 | 搜索酷家乐户型 | 城市、小区关键词、户型关键词、剩余免费次数、户型卡片 | `city`、`community_keyword`、`layout_keyword` | `GET /api/v1/users/me/quota`、`GET /api/v1/floorplans/search` | 额度状态、搜索状态 | 加载、空结果、接口失败 | 是 |
| 户型确认页 | 确认选中户型并创建快照 | 小区、城市、户型名、面积、房室厅卫、缩略图、房间摘要 | `plan_id` | `POST /api/v1/floorplans/{plan_id}/snapshots` | 快照状态 | 加载、结构不可用、快照失败 | 是 |
| 风格选择页 | 选择固定风格并创建渲染任务 | 已选户型、剩余次数、风格名称、描述、预览图、适用说明 | `floorplan_snapshot_id`、`style_template_id` | `GET /api/v1/users/me/quota`、`GET /api/v1/style-templates`、`POST /api/v1/render-jobs` | 额度状态、模板启用状态 | 加载、模板为空、次数不足、创建失败 | 是 |
| 生成等待页 | 轮询渲染任务状态 | 任务状态、已完成房间数、总房间数、已等待时长、风格名、户型摘要 | 无 | `GET /api/v1/render-jobs/{job_id}` | `CREATED`、`PLAN_RESOLVED`、`STRUCTURE_READY`、`RENDERING`、`PARTIAL_READY`、`SUCCEEDED`、`FAILED`、`EXPIRED` | 轮询中、轮询失败、超时、任务不存在 | 是 |
| 结果页 | 展示成功或部分成功结果 | 户型摘要、风格名、任务状态、房间类型、图片 URL、场景状态、失败摘要 | 无 | `GET /api/v1/render-jobs/{job_id}` | 任务状态、场景状态、资产状态 | 图片加载失败、无可展示图片、部分成功 | 是 |
| 咨询留资页 | 提交装修咨询线索 | 户型摘要、风格名、手机号、联系人、城市、备注 | `phone`、`contact_name`、`city`、`note` | `POST /api/v1/render-jobs/{job_id}/leads` | 线索提交状态 | 加载、必填缺失、提交失败、重复提交 | 是 |

## 3. Web 管理端页面字段矩阵

| 页面 | 使用场景 | 展示字段 | 提交字段 | 依赖 API | 依赖状态 | 页面状态 | MVP 必需 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Dashboard | 查看核心运营状态 | 今日任务数、成功数、部分成功数、失败数、平均等待时长、线索数、转化率、成本估算、接口失败率、队列积压 | 日期范围、风格模板、AI 供应商、任务状态 | `GET /api/v1/admin/dashboard/summary` | 任务状态、供应商状态 | 加载、无数据、指标失败 | 是 |
| 用户列表 | 查询用户和额度使用 | 用户 ID、openid 摘要、手机号脱敏、注册时间、最近活跃、剩余次数、累计任务数、累计线索数、用户状态 | 手机号、用户 ID、注册时间、用户状态 | `GET /api/v1/admin/users`、`GET /api/v1/admin/users/{user_id}` | 用户状态、额度状态 | 加载、无结果、查询失败 | 是 |
| 渲染任务列表 | 监控渲染任务 | 任务 ID、用户、手机号脱敏、户型摘要、风格、AI 供应商、状态、场景数量、创建时间、等待时长、失败摘要 | 状态、时间、风格、AI 供应商、城市、失败筛选 | `GET /api/v1/admin/render-jobs` | 任务状态、场景状态 | 加载、无任务、查询失败 | 是 |
| 渲染任务详情 | 排查任务并重试失败场景 | 任务信息、用户、户型快照、结构摘要、风格、AI 模型、时间线、场景、资产、失败原因、外部请求 ID、操作日志 | `scene_id`、重试原因 | `GET /api/v1/admin/render-jobs/{job_id}`、`POST /api/v1/admin/render-scenes/{scene_id}/retry` | 任务状态、场景状态、重试状态 | 加载、重试失败、资产失效 | 是 |
| 风格模板管理 | 管理小程序展示模板 | 模板 ID、code、名称、排序、启用状态、预览图、房间类型、绑定策略、修改人、修改时间 | 名称、描述、排序、启用状态、预览图、prompt 引用、房间类型 | `GET /api/v1/admin/style-templates`、`POST /api/v1/admin/style-templates`、`PATCH /api/v1/admin/style-templates/{template_id}` | 模板启用状态 | 加载、保存失败、模板冲突 | 是 |
| 线索管理 | 管理咨询线索 | 线索 ID、用户、手机号脱敏、联系人、城市、户型、风格、关联任务、线索状态、创建时间、跟进时间 | 线索状态、跟进备注 | `GET /api/v1/admin/leads`、`GET /api/v1/admin/leads/{lead_id}`、`PATCH /api/v1/admin/leads/{lead_id}` | 线索状态 | 加载、无结果、更新失败 | 是 |
| LLM / AI 供应商配置 | 管理 AI 渲染供应商 | 供应商 ID、名称、code、启用状态、默认供应商、endpoint、密钥状态、密钥后缀或引用、默认模型、尺寸、超时、重试、并发、成本、测试结果 | 名称、启用状态、默认标记、endpoint、新密钥、模型、尺寸、超时、重试、并发、成本阈值 | `GET /api/v1/admin/config/ai-providers`、`POST /api/v1/admin/config/ai-providers`、`PATCH /api/v1/admin/config/ai-providers/{provider_id}`、`POST /api/v1/admin/config/ai-providers/{provider_id}/test` | 供应商状态、密钥状态、测试状态 | 加载、保存失败、测试失败 | 是 |
| 每日免费额度配置 | 控制生成成本 | 默认每日免费次数、额度限制开关、单用户最大任务数、修改人、修改时间 | 默认次数、限制开关、最大任务数 | `GET /api/v1/admin/config/quota`、`PATCH /api/v1/admin/config/quota` | 配置状态 | 加载、保存失败 | 是 |
| 渲染策略配置 | 控制渲染范围和质量 | 默认房间类型、每房间图片数、轮询间隔、等待预算、质检开关、部分成功开关、最大重试次数、默认供应商 | 房间类型、图片数、轮询间隔、等待预算、重试次数、质检阈值、部分成功开关 | `GET /api/v1/admin/config/rendering`、`PATCH /api/v1/admin/config/rendering` | 配置状态、供应商状态 | 加载、保存失败、配置冲突 | 是 |
| 酷家乐接入配置 | 管理户型来源接入模式 | 当前模式、app ID 摘要、密钥状态、endpoint、测试时间、测试结果、限流配置 | 接入模式、endpoint、app ID、新 app secret、超时、限流 | `GET /api/v1/admin/config/kujiale`、`PATCH /api/v1/admin/config/kujiale`、`POST /api/v1/admin/config/kujiale/test` | 接入模式、密钥状态、测试状态 | 加载、保存失败、测试失败 | 是 |
| 运营开关配置 | 控制前台关键开关 | 生成入口开关、咨询入口开关、模板展示开关、部分成功展示开关、自动重试开关、维护公告 | 开关值、公告文案、生效时间 | `GET /api/v1/admin/config/feature-flags`、`PATCH /api/v1/admin/config/feature-flags` | 开关状态 | 加载、保存失败 | 是 |

## 4. 核心 API 契约输入

任务 2 定义 OpenAPI schema 时，至少需要覆盖以下 request / response。

### 4.1 用户与额度

- `POST /api/v1/auth/mock-wechat-login`
  - request: `openid`
  - response: `user_id`、`session_token`、`phone_bound`
- `POST /api/v1/users/me/phone`
  - request: `phone`
  - response: `user_id`、`phone_masked`、`phone_bound`
- `GET /api/v1/users/me/quota`
  - response: `daily_free_limit`、`used_count`、`remaining_count`、`quota_date`

### 4.2 户型与快照

- `GET /api/v1/floorplans/search`
  - request: `city`、`community_keyword`、`layout_keyword`
  - response: `plan_id`、`city`、`community_name`、`layout_name`、`area`、`rooms_summary`、`thumbnail_url`
- `POST /api/v1/floorplans/{plan_id}/snapshots`
  - response: `floorplan_snapshot_id`、`structure_snapshot_id`、`plan_summary`、`structure_available`

### 4.3 风格模板

- `GET /api/v1/style-templates`
  - response: `template_id`、`code`、`name`、`description`、`preview_image_url`、`enabled`、`display_order`
- `GET /api/v1/admin/style-templates`
- `POST /api/v1/admin/style-templates`
- `PATCH /api/v1/admin/style-templates/{template_id}`

### 4.4 渲染任务

- `POST /api/v1/render-jobs`
  - request: `floorplan_snapshot_id`、`style_template_id`
  - response: `job_id`、`status`、`remaining_quota`
- `GET /api/v1/render-jobs/{job_id}`
  - response: `job_id`、`status`、`plan_summary`、`style_template`、`scenes`、`assets`、`completed_scene_count`、`failed_scene_count`
- `GET /api/v1/admin/render-jobs`
- `GET /api/v1/admin/render-jobs/{job_id}`
- `POST /api/v1/admin/render-scenes/{scene_id}/retry`

### 4.5 咨询线索

- `POST /api/v1/render-jobs/{job_id}/leads`
  - request: `phone`、`contact_name`、`city`、`note`
  - response: `lead_id`、`status`
- `GET /api/v1/admin/leads`
- `GET /api/v1/admin/leads/{lead_id}`
- `PATCH /api/v1/admin/leads/{lead_id}`

### 4.6 管理端用户

- `GET /api/v1/admin/users`
- `GET /api/v1/admin/users/{user_id}`

### 4.7 管理端配置

- `GET /api/v1/admin/config/ai-providers`
- `POST /api/v1/admin/config/ai-providers`
- `PATCH /api/v1/admin/config/ai-providers/{provider_id}`
- `POST /api/v1/admin/config/ai-providers/{provider_id}/test`
- `GET /api/v1/admin/config/quota`
- `PATCH /api/v1/admin/config/quota`
- `GET /api/v1/admin/config/rendering`
- `PATCH /api/v1/admin/config/rendering`
- `GET /api/v1/admin/config/kujiale`
- `PATCH /api/v1/admin/config/kujiale`
- `POST /api/v1/admin/config/kujiale/test`
- `GET /api/v1/admin/config/feature-flags`
- `PATCH /api/v1/admin/config/feature-flags`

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
