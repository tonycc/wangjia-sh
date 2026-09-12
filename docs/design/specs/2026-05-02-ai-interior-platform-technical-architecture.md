# AI 装修渲染平台技术架构及选型文档

- 日期: 2026-05-02
- 状态: Ready for Review
- 文档类型: Technical Architecture
- 适用范围: MVP 技术架构、组件选型、部署与演进方向

## 1. 技术目标

本项目首版技术目标是:

- 支撑微信小程序、Vue 管理端和 FastAPI 后端的完整业务闭环
- 在酷家乐真实 API 权限未就绪前，支持酷家乐临时样本和录制样本回放
- 支撑异步渲染任务、部分成功、失败重试和人工补救
- 通过结构快照和空间模型，为后续更强的空间理解能力留出演进路径
- 控制首版工程复杂度，避免过早引入重型平台能力

## 2. 总体技术架构

```text
WeChat Mini Program
        |
        | HTTPS REST / polling
        v
FastAPI API Service  <------ Vue Admin Web
        |
        +------ OpenAPI Schema
        |              |
        |              v
        |       Generated TypeScript API Client
        |
        | writes authoritative state
        v
PostgreSQL
        |
        +------ Redis: cache / rate limit / task broker
        |
        +------ Object Storage: images / raw snapshots / render artifacts
        |
        +------ Celery Workers
                    |
                    +------ Kujiale Adapter
                    +------ Spatial Model Builder
                    +------ Scene Composer
                    +------ Render Engine Worker
                    +------ AI Renderer Adapter
                    +------ Quality Checker
```

### 2.1 核心设计原则

- PostgreSQL 是业务状态的唯一权威来源。
- Redis 用于缓存、锁、限流和任务分发，不作为长期状态存储。
- 对象存储用于图片、原始结构数据、控制图和渲染产物。
- 外部系统通过适配器接入，避免业务逻辑直接依赖酷家乐或某个 AI 供应商。
- 渲染任务必须异步执行，小程序等待页通过轮询获取任务状态。
- API request / response 契约以后端 FastAPI OpenAPI schema 为唯一来源，前端通过生成式 TypeScript client 使用，不手写镜像 DTO。

## 3. 前端技术选型

## 3.1 微信小程序

### 推荐选型

- 微信原生小程序
- TypeScript
- 微信官方构建能力
- 可选组件库: TDesign WeChat Mini Program

### 选择理由

- 首版只面向微信生态，不需要为多端抽象额外付出成本。
- 原生小程序对微信登录、手机号绑定、订阅消息和支付等生态能力支持最直接。
- TypeScript 能减少接口字段和任务状态流转中的低级错误。

### 不优先选择

- 不优先选择跨端框架作为首版基础，例如 Taro 或 uni-app。
- 如果后续要扩展 App、H5 或多平台，再评估跨端方案。

## 3.2 Web 管理端

### 推荐选型

- Vue 3
- Vite
- TypeScript
- Pinia
- Vue Router
- Element Plus
- ECharts

### 选择理由

- Vue 3 与用户已确认的技术偏好一致。
- Vite 适合快速开发和现代前端工程。
- Element Plus 适合中后台表格、表单、弹窗、筛选器等高频场景。
- ECharts 适合任务统计、转化漏斗、成本趋势等运营看板。

## 4. 后端技术选型

## 4.1 API 服务

### 推荐选型

- Python 3.12+
- FastAPI
- Pydantic v2
- SQLAlchemy 2.x
- Alembic
- Uvicorn

### 选择理由

- FastAPI 适合构建类型清晰的 API 服务，并能自动生成 OpenAPI 文档。
- Python 生态更适合后续图像处理、几何处理和 AI 编排。
- Pydantic 适合定义酷家乐结构数据、内部空间模型和任务输入输出 schema。
- SQLAlchemy + Alembic 是 Python 后端里相对稳妥的关系型数据库组合。

### API 风格

- 首版采用 REST API。
- 小程序等待页采用短轮询查询任务状态。
- 暂不引入 WebSocket 作为主路径。

短轮询建议:

- 等待页每 `2-3` 秒查询一次任务状态。
- 后端返回任务状态、已完成场景数、失败场景数和可展示资产。
- 超过会话等待预算后，小程序展示兜底提示，但任务继续保留在系统内。

## 4.2 API 契约与客户端生成

### 推荐选型

- FastAPI OpenAPI schema
- Pydantic response model
- `openapi-typescript`
- 管理端可使用 fetch/openapi-fetch 调用生成类型
- 小程序使用生成类型 + `wx.request` 请求适配层

### 选择理由

- 后端接口是业务事实来源，避免前端手写 DTO 与后端 schema 漂移。
- 渲染任务状态、场景结果、线索提交等字段会被小程序和管理端同时使用，生成式契约能更早暴露破坏性变更。
- 同一个接口变更可以在一个 PR 中同时更新后端 schema、生成 client、小程序页面和管理端页面。
- 小程序运行时环境与 Web 不完全一致，因此生成层只承担类型和接口约束，请求发送能力通过适配层接入。

### 目录策略

```text
packages/
  api-client/
    openapi.json
    src/generated/schema.d.ts
    src/client.ts
    src/request.ts
  shared-contracts/
    src/style-codes.ts
    src/render-business-rules.ts
```

`packages/api-client` 保存由 OpenAPI 生成的 API 类型和轻量调用封装。`packages/shared-contracts` 只保存非接口 DTO 的业务常量，例如风格 code、前端展示分组和轮询间隔，不再镜像 API request / response，也不保存后台可配置项的权威值。

### 工作流

```text
后端修改 Pydantic schema / router
        |
        v
导出 OpenAPI schema
        |
        v
生成 TypeScript API client
        |
        v
管理端和小程序 typecheck
        |
        v
CI 校验生成结果已提交
```

### 协作规则

- 所有对小程序和管理端开放的接口都必须声明明确的请求和响应 schema。
- 新增字段优先做兼容变更；删除字段、改字段名、改枚举值属于破坏性变更。
- 破坏性变更必须同步更新 API client、管理端、小程序和测试。
- 修改 `packages/api-client` 的生成产物应能追溯到后端 schema 变更，不接受手工直接改生成文件。

## 4.3 异步任务

### 推荐选型

- Celery
- Redis broker
- PostgreSQL 保存权威任务状态

### 选择理由

- 渲染链路天然是异步任务，不适合阻塞 HTTP 请求。
- Celery 生态成熟，适合任务重试、并发 worker、失败处理和后续横向扩展。
- Redis 作为 broker 足够支撑 MVP。
- 任务最终状态必须写入 PostgreSQL，不依赖 Celery result backend 作为业务真相。

### Worker 拆分

建议拆分为以下 worker 队列:

- `default`: 轻量业务任务
- `kujiale`: 酷家乐数据拉取与快照任务
- `render`: 中间渲染和控制图生成
- `ai`: AI 供应商调用
- `quality`: 结果质检

这样可以独立控制并发和资源占用。

## 5. 数据库与存储选型

## 5.1 关系型数据库

### 推荐选型

- PostgreSQL 16+
- 优先使用云厂商托管 PostgreSQL

### 选择理由

- 关系型数据清晰，适合用户、任务、线索、模板、状态机等核心业务对象。
- JSONB 适合保存结构快照、外部返回摘要和扩展字段。
- 后续如果需要地理、空间或向量能力，PostgreSQL 生态有较好的扩展余地。

### 数据分层

- 结构化业务字段进入关系表字段。
- 酷家乐原始返回、结构化快照和渲染元数据进入 JSONB 或对象存储。
- 大体积图片、控制图、原始 mesh 文件不进入数据库，保存到对象存储。

## 5.2 缓存与限流

### 推荐选型

- Redis

### 使用场景

- 微信登录临时态
- API 限流
- 用户每日次数读取缓存
- 分布式锁
- Celery broker
- 酷家乐接口短期缓存

### 注意事项

- Redis 中的数据不得作为长期权威状态。
- 免费次数扣减必须落 PostgreSQL，并通过事务或幂等机制保证一致性。

## 5.3 对象存储

### 推荐选型

- S3 兼容对象存储
- 国内部署可选阿里云 OSS、腾讯云 COS 或 MinIO 私有部署

### 保存内容

- 渲染结果图
- 中间粗渲染图
- 深度图、法线图、mask、分割图
- 酷家乐原始响应 JSON
- AI 供应商原始响应摘要
- 质量检测报告

### 访问策略

- 私有 bucket 为默认策略。
- 小程序展示图片时由后端签发短期 URL，或通过 CDN 加受控访问。
- 管理端访问需要登录态和权限校验。

## 6. 外部集成架构

## 6.1 酷家乐接入

### 模块

- `KujialeAdapter`
- `MockKujialeAdapter`
- `KujialeSnapshotRepository`

### 设计要求

- 业务层不直接调用酷家乐 API。
- adapter 对外返回统一 DTO。
- 酷家乐临时样本 adapter 和真实 adapter 使用同一接口。
- 支持录制真实响应作为测试样本。
- 支持接口错误分类、限流、重试和熔断。

### 数据保存策略

- 原始响应短期保存到对象存储。
- 标准化后的 `FloorPlanSnapshot` 和 `StructureSnapshot` 长期保存。
- 不做酷家乐全量数据镜像。
- 是否允许长期保存和训练用途，需要以商务协议为准。

## 6.2 AI 渲染供应商接入

### 模块

- `AIRenderer`
- `AIRendererAdapter`
- `AIRenderRequest`
- `AIRenderResult`

### 供应商选择标准

- 支持 image-to-image 或控制图输入
- 支持 mask、depth、normal、segmentation 等至少一种结构约束
- 支持异步任务或稳定的同步生成接口
- 支持商业使用授权
- 响应时间和成本可控
- 能提供可追踪的失败原因或请求 ID

### 首版策略

- 不在架构层绑定某个固定供应商。
- 先实现一个 adapter，等供应商确定后落地。
- 后续支持多供应商路由和失败降级。

## 7. Mesh 渲染链路技术方案

## 7.1 空间模型处理

### 推荐库

- Pydantic: 数据 schema
- NumPy: 数值计算
- Shapely: 2D 几何处理
- trimesh: 3D mesh 读取、转换和基础分析

### 处理目标

- 坐标系统一
- 单位统一
- 房间轮廓闭合检查
- 墙体、门洞、梁柱对象标准化
- 房间邻接关系构建
- 房间主方向和相机候选位计算

## 7.2 中间渲染与控制图

### MVP 推荐策略

首版可以先采用轻量控制图方案:

- 使用 Shapely / OpenCV / Pillow 生成房间 mask、墙体线稿和区域分割图
- 对客厅和主卧先生成 2D 约束图
- 用 AI 供应商的结构控制能力生成最终效果图

### 进阶策略

当真实数据稳定后，引入独立 Render Engine Worker:

- Blender headless
- Python 脚本生成基础场景
- 输出粗渲染图、深度图、法线图和 mask

### 选择理由

- MVP 阶段先避免 Blender 场景工程拖慢主链路。
- 但技术架构中保留 Render Engine Worker，方便后续演进。
- 当结构准确要求提高时，Blender 能提供更强的 3D 控制图和视角控制能力。

## 7.3 图像处理与质检

### 推荐库

- OpenCV
- Pillow
- scikit-image

### 首版检测项

- 空图检测
- 分辨率检测
- 明暗检测
- 结果数量完整性检测
- 房间类型与结果映射检测

### 后续检测项

- 门窗区域保留检测
- 墙体结构偏移检测
- 风格一致性评分
- 人工标注样本驱动的质量模型

## 8. 安全与权限

## 8.1 用户侧安全

- 微信登录态换取系统 session 或 JWT
- 手机号保存需要加密或脱敏展示
- 用户只能访问自己的任务和结果

## 8.2 管理端安全

- 管理端独立登录体系
- RBAC 权限模型
- 关键操作写审计日志
- 重试任务、下线结果、导出线索等操作需要权限控制

## 8.3 外部密钥管理

- 酷家乐密钥、AI 供应商密钥、对象存储密钥不得写入代码仓库
- 本地 API 开发使用 `apps/../development/api-integration/.env` 或 shell 环境变量
- 生产环境使用云厂商 Secret Manager 或容器环境变量

## 9. 可观测性

## 9.1 日志

- 后端输出结构化 JSON 日志
- 每个 `RenderJob` 使用统一 `trace_id`
- 外部 API 调用记录请求 ID、耗时、错误码和重试次数

## 9.2 指标

首版重点指标:

- 任务创建数
- 任务成功率
- 部分成功率
- 平均等待时长
- AI 调用耗时
- AI 调用成本
- 酷家乐接口失败率
- 结果页咨询转化率

## 9.3 告警

建议首版配置以下告警:

- 渲染失败率异常
- AI 供应商超时率异常
- 酷家乐接口失败率异常
- 队列积压
- 对象存储上传失败

## 10. 环境与部署

## 10.1 环境划分

当前仓库只维护两类环境口径:

- `local`: 本地开发、调试和人工验收环境。除酷家乐临时样本外，微信、渲染队列、AI 供应商、对象存储和管理端认证均走真实依赖路径。
- `production`: 生产环境。使用真实外部接口、生产数据库、生产对象存储和受控密钥注入。

仓库不维护独立 `dev` 或 `staging` 环境。多人共享联调、上线彩排或灰度环境如果后续需要，应作为独立部署任务补充，不在当前 MVP 仓库默认环境中表达。

## 10.2 部署方式

### MVP 推荐

- Docker 镜像化
- API 服务和 worker 分开部署
- PostgreSQL 使用托管服务
- Redis 使用托管服务
- 对象存储使用云服务

### 后续演进

- 当 worker 数量和任务规模上来后，再评估 Kubernetes 或云容器服务
- 渲染 worker 可独立扩容，并可按资源类型区分 CPU / GPU 队列

## 11. 技术选型汇总

| 层级 | 推荐选型 | 说明 |
| --- | --- | --- |
| 小程序 | 微信原生小程序 + TypeScript | 首版聚焦微信生态 |
| 管理端 | Vue 3 + Vite + TypeScript + Element Plus | 适合中后台 |
| API | FastAPI + Pydantic + SQLAlchemy | 适合 Python AI 编排 |
| API 契约 | FastAPI OpenAPI + openapi-typescript | 后端 schema 生成前端类型和 client |
| 数据库 | PostgreSQL 16+ | 业务状态权威存储 |
| 缓存/队列 | Redis + Celery | MVP 成熟稳妥 |
| 对象存储 | S3 兼容存储 | 图片和渲染产物 |
| 几何处理 | NumPy + Shapely + trimesh | 结构标准化 |
| 中间渲染 | MVP 轻量控制图，后续 Blender headless | 逐步加厚 |
| 图像处理 | OpenCV + Pillow | 质检和控制图 |
| 管理图表 | ECharts | 运营统计 |

## 12. 关键技术决策

### 12.1 为什么使用 FastAPI

- Python 生态更适合 AI、图像处理和几何处理。
- FastAPI 类型友好，便于维护 API schema。
- 与 Pydantic 模型结合后，适合承接复杂外部结构数据。

### 12.2 为什么先用短轮询

- 微信小程序端实现简单稳定。
- 渲染任务本身以分钟级为主，轮询足够支撑 MVP。
- WebSocket 可作为后续体验优化，不作为首版关键路径。

### 12.3 为什么先用轻量控制图而不是直接上 Blender

- 首版需要先验证业务闭环和结构数据可用性。
- Blender 场景工程复杂度较高，过早引入会拉长周期。
- 架构上保留 Render Engine Worker，后续可以平滑增强。

### 12.4 为什么 PostgreSQL 保存权威任务状态

- 渲染任务涉及扣次数、重试、部分成功和咨询转化，必须可追踪、可恢复。
- Redis 和 Celery result backend 不适合作为长期业务状态来源。

### 12.5 为什么从 OpenAPI 生成前端客户端

- 小程序、管理端和后端共享大量接口字段，手写两套类型容易产生隐性漂移。
- 生成式 client 能把接口破坏性变更提前暴露在类型检查和 CI 阶段。
- FastAPI 已经能够从 Pydantic schema 产出 OpenAPI，直接复用这条链路比单独维护共享 DTO 更稳。
- `shared-contracts` 仍然保留，但只承担非 API DTO 的业务常量，避免它成为第二套接口事实来源。

## 13. 参考资料

- FastAPI 官方文档: https://fastapi.tiangolo.com/
- OpenAPI Specification: https://spec.openapis.org/oas/latest.html
- openapi-typescript 官方文档: https://openapi-ts.dev/
- Vue 官方文档: https://vuejs.org/
- PostgreSQL 官方文档: https://www.postgresql.org/docs/
- Celery 官方文档: https://docs.celeryq.dev/
- Redis 官方文档: https://redis.io/docs/latest/
- Blender Python API 文档: https://docs.blender.org/../development/api-integration/current/
