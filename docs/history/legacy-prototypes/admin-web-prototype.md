# Web 管理端 MVP 原型说明

> **历史文档（2026-08-11 标注）**：本文为 MVP 阶段管理端原型说明，当前管理端已扩展
> 供应链、智能算量、身份权限等模块。当前依据：[管理端 Web 全局设计规范](
> ../../../design/specs/2026-06-28-admin-list-page-style-spec.md) 与 Superpowers 规格索引。
> 内容保留供决策追溯，不再作为开发依据。

- 日期: 2026-05-02
- 状态: Approved
- 范围: 低保真prototypes、页面流程、字段、操作、配置页面组与权限边界

## 1. 原型目标

Web 管理端是 MVP 的运营工作台，不只是数据后台。它需要支持:

- 查看用户、任务和线索
- 配置风格模板和免费额度
- 排查渲染失败原因
- 对失败场景进行重试和人工恢复
- 管理 LLM / AI 供应商、渲染策略、酷家乐模式和运营开关

首版管理端不做完整 RBAC 配置后台，但页面必须预留权限边界，避免危险操作在未来无法收敛。

## 2. 信息架构

```text
Web Admin
  |
  +-- Dashboard
  +-- 用户管理
  +-- 渲染任务
  |     +-- 任务列表
  |     +-- 任务详情
  +-- 风格模板
  +-- 线索管理
  +-- LLM / AI 供应商配置
  +-- 每日免费额度配置
  +-- 渲染策略配置
  +-- 酷家乐接入配置
  +-- 运营开关配置
```

## 3. 全局规则

- 管理端只面向内部运营和管理员。
- MVP 可以先使用简单管理员登录，完整 RBAC 后续实现。
- 所有高风险操作必须写入审计日志，包括重试、停用模板、修改供应商配置、修改额度配置和修改运营开关。
- 密钥不得明文展示或保存。管理端只能展示密钥状态、脱敏后缀、密钥引用或重新录入入口。
- 配置变更默认立即生效，但需要记录变更人、变更时间和变更前后摘要。

## 4. 页面原型

### 4.1 Dashboard

页面目标: 让运营快速判断系统是否正常、转化是否可用、成本是否异常。

展示模块:

- 今日任务数
- 今日成功任务数
- 今日部分成功任务数
- 今日失败任务数
- 平均等待时长
- 今日咨询线索数
- 结果页咨询转化率
- AI 调用成本估算
- 酷家乐接口失败率
- 队列积压摘要

筛选条件:

- 日期范围
- 风格模板
- AI 供应商
- 任务状态

主操作:

- 查看异常任务
- 查看今日线索

异常状态:

- 指标接口失败
- 指标延迟
- 无数据

依赖 API:

- `GET /../development/api-integration/v1/admin/dashboard/summary`
- `GET /../development/api-integration/v1/admin/render-jobs`
- `GET /../development/api-integration/v1/admin/leads`

### 4.2 用户列表

页面目标: 查询用户基础信息、手机号绑定状态和免费次数使用情况。

表格字段:

- 用户 ID
- openid 摘要
- 手机号脱敏
- 注册时间
- 最近活跃时间
- 当日剩余免费次数
- 累计任务数
- 累计线索数
- 用户状态

筛选条件:

- 手机号
- 用户 ID
- 注册时间
- 用户状态

详情字段:

- 基础身份信息
- 手机号绑定信息
- 配额流水
- 最近渲染任务
- 最近咨询线索

可执行操作:

- 查看用户详情
- 查看用户任务
- 查看用户线索
- 调整用户状态

权限边界:

- 手机号只脱敏展示。
- MVP 不提供批量导出用户隐私数据。

依赖 API:

- `GET /../development/api-integration/v1/admin/users`
- `GET /../development/api-integration/v1/admin/users/{user_id}`

### 4.3 渲染任务列表

页面目标: 监控所有渲染任务状态，快速定位失败和高耗时任务。

表格字段:

- 渲染任务 ID
- 用户
- 手机号脱敏
- 户型摘要
- 风格模板
- AI 供应商
- 状态
- 场景总数
- 成功场景数
- 失败场景数
- 创建时间
- 更新时间
- 等待时长
- 失败摘要

筛选条件:

- 任务状态
- 创建时间
- 风格模板
- AI 供应商
- 城市
- 是否部分成功
- 是否存在失败场景

主操作:

- 查看任务详情
- 按失败任务筛选

异常状态:

- 列表加载失败
- 无任务

依赖 API:

- `GET /../development/api-integration/v1/admin/render-jobs`

### 4.4 渲染任务详情

页面目标: 排查单个任务的完整链路，并执行失败场景重试。

展示区域:

- 任务基础信息
- 用户信息
- 户型快照摘要
- 结构快照摘要
- 风格模板信息
- AI 供应商和模型
- 状态流转时间线
- 场景列表
- 渲染资产列表
- 失败原因
- 外部请求 ID
- 操作日志

场景字段:

- 场景 ID
- 房间类型
- 场景状态
- 视角
- AI 请求 ID
- 结果图片
- 失败原因
- 重试次数
- 最近重试时间

可执行操作:

- 重试失败场景
- 标记人工处理中
- 标记结果不可用
- 查看原始快照摘要

权限边界:

- 重试和人工恢复属于高风险操作，需要管理员权限。
- 原始外部响应只展示摘要，不直接暴露敏感字段。

依赖 API:

- `GET /../development/api-integration/v1/admin/render-jobs/{job_id}`
- `POST /../development/api-integration/v1/admin/render-scenes/{scene_id}/retry`

### 4.5 风格模板管理

页面目标: 管理小程序可选风格模板和生成参数。

表格字段:

- 模板 ID
- 模板 code
- 模板名称
- 展示顺序
- 启用状态
- 预览图
- 适用房间类型
- 绑定渲染策略
- 最近修改人
- 最近修改时间

编辑字段:

- 模板名称
- 模板描述
- 展示顺序
- 启用状态
- 预览图 URL
- prompt 模板引用
- 负向 prompt 模板引用
- 默认材质策略
- 适用房间类型

可执行操作:

- 新增模板
- 编辑模板
- 启用 / 停用模板
- 调整排序

权限边界:

- 停用正在使用的模板需要二次确认。
- MVP 不开放小程序用户自由输入 prompt。

依赖 API:

- `GET /../development/api-integration/v1/admin/style-templates`
- `POST /../development/api-integration/v1/admin/style-templates`
- `PATCH /../development/api-integration/v1/admin/style-templates/{template_id}`

### 4.6 线索管理

页面目标: 管理咨询转化线索，支持运营跟进。

表格字段:

- 线索 ID
- 用户
- 手机号脱敏
- 联系人姓名
- 城市
- 户型摘要
- 风格模板
- 关联渲染任务
- 线索状态
- 创建时间
- 最近跟进时间

筛选条件:

- 线索状态
- 城市
- 创建时间
- 风格模板
- 是否关联成功结果

详情字段:

- 联系方式
- 用户备注
- 关联任务结果
- 跟进记录

可执行操作:

- 查看线索详情
- 更新跟进状态
- 添加跟进备注

权限边界:

- 手机号默认脱敏，完整查看需要更高权限或审计。
- MVP 不做复杂 CRM 分配规则。

依赖 API:

- `GET /../development/api-integration/v1/admin/leads`
- `GET /../development/api-integration/v1/admin/leads/{lead_id}`
- `PATCH /../development/api-integration/v1/admin/leads/{lead_id}`

## 5. 配置页面组

配置页面组用于管理影响成本、稳定性和外部接入的关键配置。每类配置必须是独立页面，不放在同一个聚合表单里。MVP 可先实现简单表单和保存接口，但必须留下审计和安全边界。

### 5.1 LLM / AI 供应商配置

页面目标: 管理 AI 渲染供应商、模型和调用参数。

展示字段:

- 供应商 ID
- 供应商名称
- 供应商 code
- 启用状态
- 是否默认供应商
- API endpoint
- 密钥状态
- 密钥后四位或密钥引用
- 默认模型
- 默认图片尺寸
- 超时时间
- 最大重试次数
- 并发上限
- 单次成本估算
- 最近测试时间
- 最近测试结果

编辑字段:

- 供应商名称
- 启用状态
- 是否默认供应商
- API endpoint
- 密钥重新录入
- 默认模型
- 默认图片尺寸
- 超时时间
- 最大重试次数
- 并发上限
- 成本阈值

可执行操作:

- 新增供应商
- 编辑供应商
- 启用 / 停用供应商
- 设为默认供应商
- 重新录入密钥
- 测试连接

安全约束:

- 不明文展示已保存密钥。
- 保存时后端只接收新密钥并写入安全存储或密钥引用。
- 前端只展示密钥状态和脱敏摘要。
- 测试连接必须记录操作者和结果。

依赖 API:

- `GET /../development/api-integration/v1/admin/config/ai-providers`
- `POST /../development/api-integration/v1/admin/config/ai-providers`
- `PATCH /../development/api-integration/v1/admin/config/ai-providers/{provider_id}`
- `POST /../development/api-integration/v1/admin/config/ai-providers/{provider_id}/test`

### 5.2 每日免费额度配置

页面目标: 管理用户每日免费生成次数，控制成本。

展示字段:

- 当前默认每日免费次数
- 生效状态
- 最近修改人
- 最近修改时间

编辑字段:

- 默认每日免费次数
- 是否启用额度限制
- 单用户每日最大任务数

可执行操作:

- 保存配置
- 查看修改记录

依赖 API:

- `GET /../development/api-integration/v1/admin/config/quota`
- `PATCH /../development/api-integration/v1/admin/config/quota`

### 5.3 渲染策略配置

页面目标: 管理默认房间范围、轮询策略、质量阈值和失败处理方式。

展示字段:

- 默认生成房间类型
- 每个房间默认图片数
- 等待页轮询间隔
- 会话等待预算
- 质量检查开关
- 部分成功展示开关
- 最大场景重试次数
- 默认 AI 供应商

编辑字段:

- 默认生成房间类型
- 每个房间默认图片数
- 等待页轮询间隔
- 会话等待预算
- 最大场景重试次数
- 质量检查阈值
- 部分成功展示开关

可执行操作:

- 保存配置
- 恢复默认配置

依赖 API:

- `GET /../development/api-integration/v1/admin/config/rendering`
- `PATCH /../development/api-integration/v1/admin/config/rendering`

### 5.4 酷家乐接入配置

页面目标: 管理酷家乐接入模式和基础连接状态。

展示字段:

- 当前模式: `temporary_sample` 或 `real`
- app ID 摘要
- 密钥状态
- API endpoint
- 最近测试时间
- 最近测试结果
- 限流配置

编辑字段:

- 接入模式
- API endpoint
- app ID
- app secret 重新录入
- 请求超时时间
- 每分钟请求上限

可执行操作:

- 保存配置
- 测试连接
- 切换临时样本 / real 模式

安全约束:

- 不明文展示 app secret。
- 切换到真实模式需要二次确认。
- 真实接口测试不保存完整原始响应到日志。

依赖 API:

- `GET /../development/api-integration/v1/admin/config/kujiale`
- `PATCH /../development/api-integration/v1/admin/config/kujiale`
- `POST /../development/api-integration/v1/admin/config/kujiale/test`

### 5.5 运营开关配置

页面目标: 管理影响前台体验和运营动作的开关。

展示字段:

- 小程序生成入口开关
- 咨询留资入口开关
- 风格模板展示开关
- 部分成功结果展示开关
- 异常任务自动重试开关
- 维护公告文案

编辑字段:

- 各功能开关
- 维护公告文案
- 开关生效时间

可执行操作:

- 保存配置
- 预览前台提示文案

依赖 API:

- `GET /../development/api-integration/v1/admin/config/feature-flags`
- `PATCH /../development/api-integration/v1/admin/config/feature-flags`

## 6. MVP 范围约束

管理端原型不包含:

- 完整 RBAC 配置后台
- 复杂审批流
- 批量导出真实隐私数据
- 明文展示或保存真实密钥
- 成本账单结算系统
- CRM 分配规则
- 多租户管理

## 7. 后续实现提示

- 管理端首版应采用克制的中后台布局，优先表格、筛选、详情抽屉和配置表单。
- 各配置页面应统一使用审计日志记录关键变更。
- LLM / AI 供应商配置要与渲染任务记录关联，方便后续按供应商统计成本和失败率。
- 高风险操作需要二次确认，即使 MVP 暂不实现完整 RBAC。
