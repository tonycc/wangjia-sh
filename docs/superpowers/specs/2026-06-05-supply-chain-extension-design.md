# 供应链能力扩展 · 设计文档

**版本**：v3.0
**日期**：2026-06-05
**状态**：spec 骨架版（L1+L2），v3.0 简化角色模型并引入租户自治
**目标项目**：wangjia-sh（AI 装修渲染平台）

---

## 修订记录

### v3.0（2026-06-05）— 角色简化 + 租户自治

owner 反馈：5 个 seed role（supply-admin / material-admin / quantity-surveyor / analytics-viewer 等）是把"业务能力"硬编码进平台，违反"业务能力应该灵活组合"原则；且租户规模化后无法支持自定义角色拆分（如"高级算量员/初级算量员"）。

**核心变更**：

1. **平台预设 role 砍到 2 个**：`platform-admin`（平台级）+ `tenant-admin`（租户级，管成员/角色/邀请）
2. **业务能力靠租户自定义 role**：tenant-admin 在租户内创建任意 role，组合 permission；原 supply-admin / material-admin / quantity-surveyor / analytics-viewer 不再 seed，由租户按需自建
3. **新成员零权限**：加入 tenant 后默认 0 role，必须 tenant-admin 显式绑定才能访问任何业务数据
4. **roles 表加 `tenant_id`**：nullable；null = 平台预设 role（`platform-admin` / `tenant-admin`），非 null = 该租户自建 role
5. **新增 3 个权限点**：`platform:membership:manage`（平台兜底管理租户 membership / role 绑定）+ `tenant:role:manage`（管理本租户 role）+ `tenant:invite`（邀请新成员）
6. **C 端用户身份模型**：方向已定 — **独立 `consumer_users` 表 + 每租户独立小程序 appid + 单 openid 绑一 tenant**(详 §10.6.1);Phase 0 只做占位(`SubjectScope.CONSUMER` enum + `app_clients` 加 2 条 disabled 微信 client),**不实施 C 端表与 API**;落地留给 C 端入口 spec

**简化的含义**：平台不再预设"业务岗位"，只提供"权限点 + 角色容器"两个原语；每个租户根据自己的组织结构与岗位划分自建 role 组合。

### v2.0（2026-06-05）— 按方案 A 切分

owner 反馈:v1.x 系列 spec 试图同时承载战略/架构/详细设计三层,导致每次修订都引入跨章节不一致,八轮迭代仍能发现新问题。v2.0 按 spec/plan 边界重组:

**spec 保留(L1+L2)**:
- 文档目的与范围、与 MVP 关系、IAM/租户/模块授权方针(§0)
- 系统拓扑、域职责、设计原则(§1)
- 域模块清单、依赖关系、关键设计取舍、目录结构(§2)
- SU 插件接入**概念**(§3,删除具体接口/错误码/payload 细节)
- 横切关注点的**模型与原则**(§4,删除具体 dependency 表、字段四元组、指标列表)
- 数据架构的**分层、scope 约定、模式**(§5,删除字段示例代码)
- 前端架构**方针与目录结构**(§6,删除路由代码示例与 store 字段细节)
- 部署运维方针、功能矩阵、阶段规划(§7-§9,各 phase 仅保留目标 + plan 列表 + 高层退出条件)
- 附录(术语、技术栈、plan 清单)(§10)

**L3 外移到独立 L3 reference,并由各 phase plan 取材**(详见 §10.4 plan 清单):
- §2.2 各域具体 API 路由表 + 鉴权列
- §3.3-§3.7 SU 鉴权流程 / 推送接口 / 错误码细节
- §4.1 dependency scope 校验详表
- §4.3 permission_version bump 规则、SU 推送 5 项断言
- §4.4 audit subject 四元组、登录失败特例字段
- §4.7 监控指标完整列表
- §5.4 关键表字段示例代码
- §5.5 Outbox 写入代码示例 + 完整失败策略
- §6.3 路由代码示例
- §6.4 store 字段细节
- §6.7 SU 会话 UI 实施 Phase 详细划分
- §9.x 各 Phase 详细退出标准 checklist
- §10.2 WeasyPrint 系统依赖完整列表、pg_trgm 启用细节

**L3 内容归集**:见同目录 [`2026-06-05-supply-chain-extension-l3-reference.md`](./2026-06-05-supply-chain-extension-l3-reference.md),plan 直接从中取素材,无需回溯本 spec 历史版本。

### v1.0 - v1.8 历史

v1.x 系列经历 8 轮迭代(IAM 模型定稿、scope 体系引入、状态机循环依赖修复等)。本 spec 在 v2.0 之前为 untracked 状态,详细 changelog 已不可回溯;v1.x 时期的 L3 设计内容(完整 API/schema/checklist)已固化到 L3 reference 文档,作为 plan 写作的权威素材库。

---

## 0. 文档目的与范围

### 0.1 目的

在现有 **wangjia-sh AI 装修渲染平台**之上,扩展**供应链能力**。让用户在 AI 渲染出装修效果后,能够:

1. 浏览材料库
2. 接收 SketchUp 算量插件推送的 BoM 数据
3. 算量员把 BoM 标签映射到具体材料 SKU
4. 导出报价单(Excel / PDF)
5. 通过看板查看供应链运营指标

### 0.2 范围

- ✅ 业务域:**材料库**、**算量报价**(SU 推送 → 匹配材料 → 导出)、**运营分析**
- ✅ 同步引入最小 IAM/租户基础(身份、租户、membership、客户端、角色权限、会话)
- ❌ 不在本 spec 范围:AI 渲染本身、采购交易、CAD 文件解析、设计选材域、完整 SaaS 平台后台

### 0.3 与现有 MVP 的关系

- 当前系统尚无真实运行数据与线上用户,Phase 0 采用**干净切换**:统一以 `identity_users` / `user_sessions` / JWT / permission dependency 作为后台与供应链入口的唯一身份模型,不为旧 `admin_users/admin_sessions` 保留兼容桥接
- 共享 `apps/api` 进程、PostgreSQL、Redis、Celery、对象存储、Vue admin-web 工程、基础 core 模块
- 现有 MVP 主计划见 `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`,并行不阻塞

### 0.3.1 身份、租户、模块授权方针

**当前 wangjia-sh 是"代码多租户化、运行时单租户"状态**:`app/core/tenancy.py` 仅有硬编码 `DEFAULT_TENANT_ID = "system_default"`,没有 `tenants` 表、统一身份中心、跨租户模块授权机制。

**目标方针**:
- ✅ 引入最小 IAM:统一身份表、租户、membership、模块授权、客户端、角色、权限、会话、refresh token
- ✅ 平台管理员、供应链业务用户、SU 插件使用者共用同一身份中心,通过平台角色、租户 membership、客户端类型、权限点四维度区分
- ✅ 业务表带 `tenant_id`,service 默认带租户过滤
- ✅ 模块授权通过 `tenant_module_access` + permission code 控制
- ✅ SU 插件不是用户类型而是客户端类型;能否使用由 `quantity:ingest` 权限决定
- ❌ 不落地完整 SaaS 商业化后台(套餐、计费、合同、租户自助开通)
- ❌ 不实现多租户切换复杂 UI

**强约束**:
1. **表分类**:每张新表必须明确归属 `platform` / `global` / `tenant` / `cross-cutting` 四类 scope(见 §5.3)。`tenant` scope 表必带 `tenant_id` 非空 + 索引;其他 scope 不强制
2. **tenant 纪律**:访问 `tenant` scope 表的 service / repository 必须带 `tenant_id` 过滤,禁止跳过
3. **身份判断**:基于 `subject_scope + identity_user_id + client_id + (optional tenant_id, membership_id) + permission`,不得硬编码角色名
4. **角色自治**:平台只 seed 2 个 role(`platform-admin` + `tenant-admin`);业务 role 由 tenant-admin 在租户内自建,组合 permission;新成员零默认权限,必须显式绑定 role
5. **C 端用户独立**:C 端用户(微信小程序等)不进入 IAM `identity_users`,身份模型方案已定(独立 `consumer_users` 表 + 每租户独立小程序 appid + 单 openid 绑一 tenant,详 §10.6.1);Phase 0 预留 schema 占位,实际表与 API 在 C 端入口 spec 落地

### 0.4 核心方针

> **复用现有基建,按既有架构添加新域,不引入额外技术栈**

- 后端新增供应链相关 domain:`app/domains/{identity, material, quantity, analytics}/`
- 前端 admin-web 扩展供应链相关 views:`src/views/{auth, identity, tenant-admin, material, quantity, analytics}/`
- 数据库新增表全部走 Alembic migration
- 鉴权/租户模型升级为统一 IAM;其他基建复用现有 `app/core/*`
- 不新增第二个后端语言、进程或数据库

### 0.5 技术栈速查

| 层 | 选型 | 复用/新增 |
|---|---|---|
| 后端 | Python 3.12 + FastAPI + Pydantic v2 | 复用 |
| ORM / Migration | SQLAlchemy 2.x + Alembic | 复用 |
| 异步任务 | Celery + Redis | 复用 |
| 数据库 / 缓存 | PostgreSQL / Redis | 复用 |
| 对象存储 | S3 兼容(boto3) | 复用 |
| 鉴权 | 统一 IAM + JWT access + opaque refresh token | **新增/重构** |
| 多租户 | `tenants` + `tenant_memberships` + token 上下文 | **新增** |
| 前端 | Vue 3 + Vite 5 + TS + Element Plus + Pinia + ECharts | 复用 admin-web,扩展 supply-web/platform-admin-web 入口 |
| Excel / PDF | openpyxl / WeasyPrint | 新增依赖 |
| 测试 / Lint | pytest + ruff | 复用 |
| 部署 | docker-compose + `npm run start:local` | 复用 |

---

## 1. 系统拓扑与边界

### 1.1 进程拓扑

**保持单进程**。在现有 `apps/api` 内新增 4 个 domain,不引入新服务:

```
                          ┌──────────────────────┐
浏览器(admin-web)         │   apps/admin-web     │
SU 插件 (我方开发) ──────►│   Vue 3 SPA          │
                          └──────────┬───────────┘
                                     │ HTTPS
                          ┌──────────▼───────────┐
                          │   apps/api (FastAPI) │
                          │  已有: leads / render-jobs / style-templates / admin / quotas
                          │  新增: identity / material / quantity / analytics
                          │  横切: core/security · tenancy · storage · metrics
                          └──────────┬───────────┘
                                     │
       ┌─────────────┬───────────────┼───────────┬─────────┐
       ▼             ▼               ▼           ▼         ▼
   ┌───────┐  ┌────────────┐  ┌──────────┐  ┌────────┐  ┌────────┐
   │  PG   │  │   Redis    │  │  Celery  │  │  OSS   │  │  日志  │
   └───────┘  └────────────┘  └──────────┘  └────────┘  └────────┘
```

### 1.2 各域职责

| 域 | 职责 | 不职责 |
|---|---|---|
| **identity**(新) | 统一 IAM、租户、membership、JWT/refresh、角色权限、会话 | 不承载业务数据 |
| **material**(新) | 类目/品牌/产品/SKU/价格表 CRUD,材料浏览搜索 | 不参与算量,不直接处理 SU 推送 |
| **quantity** | 接收 SU v2 算量推送、保存模型/运营版本、SKU 映射、算量导出 | 不修改材料库内容(只读引用) |
| **analytics**(新) | 订阅域事件、预聚合指标、提供看板数据 | 不直查业务表 |

### 1.3 设计原则

1. **数据库归属唯一**:每张新表归且只归一个 domain
2. **域间通信走 Service**:通过 Python module 导入显式 `XxxService` 调用,不跨 domain 直读 ORM
3. **租户上下文贯穿**:从 IAM token / membership 解析当前租户,所有 tenant scope 查询默认带过滤
4. **身份统一、授权分层**:平台权限(`platform:*`)、租户权限(`material:*` 等)、客户端类型断言(如 `client_id='su-plugin'`)三层分开判断
5. **故障域隔离**:SU 推送失败 ≠ 业务降级;导出 PDF 慢 → 异步走 Celery

> 本期不集成 AI;如后续需要,可在 quote/analytics 内新增 Celery 任务调用 `app/integrations/` 的 AI 客户端,主架构不变

---

## 2. 领域模块设计

### 2.1 模块依赖关系

```
            ┌────────────────────────┐
            │ Identity / Tenancy     │ ← app/domains/identity + core/security 重构
            └──────────┬─────────────┘
                       ▲
       ┌───────────────┼───────────────┐
       │               │               │
  ┌────┴────┐    ┌─────┴──────┐  ┌─────┴────────┐
  │Material │    │ Quantity   │  │  Analytics   │
  └────┬────┘    └─────▲──────┘  └──────────────┘
       │               │
       └───────────────┘ (Quantity 引用 Material 做 SKU 映射 / 取价)
```

**依赖规则**:箭头不可逆。Material 不知道 Quote 存在;Analytics 通过事件订阅获取数据。

### 2.2 模块对外能力(高层)

具体 API 路由表、请求/响应、鉴权列详见各 phase plan。

| 域 | 关键实体 | 对外能力 | 详见 plan |
|---|---|---|---|
| **identity** | IdentityUser, Tenant, TenantMembership, TenantModuleAccess, AppClient, Role, Permission, UserSession, RefreshToken | 登录/refresh/logout/租户选择/入口切换/当前 subject 查询/会话列表与吊销/模块授权 CRUD | p0-01, p0-02 |
| **material** | Category, Brand, Product, Sku, PriceList, PriceListItem | 浏览/搜索/详情/CRUD/价格表管理 | p1-01 |
| **quantity** | QuantitySheet, QuantityModelVersion, QuantityComponent, QuantityFace, QuantityPart, QuantityOperationVersion, QuantityMaterialSnapshot, QuantityExport, QuantitySyncFailure | SU v2 算量接入/运营版本/SKU 映射/异步导出 | [智能算量 v2 设计](2026-06-21-intelligent-quantity-v2-design.md) |
| **analytics** | MetricSnapshot, DashboardConfig, EventLog | 看板数据/指标查询 | p3-01, p3-02 |

### 2.3 关键设计取舍

**① Material 是只读目录、不是事务核心**
- 材料库变更走供应链后台(P1 仅 CRUD;**调价审批流为 MT-15 P3+ 能力**,本期不实现)
- Quote 引用 Material 时**冗余存储关键字段**(SKU 编号、名称、品牌、单价快照),不靠运行时 join
- 调价不会让历史报价变化

**② Quantity 用"模型版本 + 运营版本"做显式版本管理**
- SU v2 每次成功推送创建一个只读 `QuantityModelVersion`
- 每个模型版本至少有一个可编辑的 `QuantityOperationVersion`
- 新模型版本自动继承上一版本中相同"组件编码 + 面/部品编码 + 材料标签"的 SKU 映射
- 历史模型版本与运营版本永久保留,用于版本选择、差异对比和导出追溯

**③ Analytics 是"读模型"**
- 各业务域通过 Outbox 表 + Celery Beat 发布领域事件,Analytics 异步消费落预聚合表
- 后期可独立把 `EventLog` 换成 ClickHouse,不动业务

**④ 客户端与鉴权(概念层)**
- 统一 IAM 登录,客户端通过 `client_id` 区分;本期实际启用 3 个:`platform-admin-web` / `supply-web` / `su-plugin`;另含 2 个 v3.0 占位(`wechat-mini-app` / `wechat-h5`,`enabled=False`,详 §10.6.1)
- `client_type` 取值集合:`web` / `plugin` / `wechat` / `browser` / `mobile`(后 3 个为 C 端/移动端预留;Phase 0 实际仅 web + plugin 通过 login 链路);具体映射详见 p0-02 plan
- access_token 短期 JWT, refresh token opaque + 服务端存 hash,支持轮换吊销
- 跨入口/跨租户切换必须重签 token;**所有"未传 tenant_id 但用户多 membership"场景统一返回 `400 TENANT_SELECTION_REQUIRED` + 候选列表,客户端选完后重试**(详见 p0-02 plan)

### 2.4 后端目录结构

```
apps/api/app/
├── core/                        (已有)
│   ├── security.py              ← 重构:JWT 校验、refresh、permission/scope dependency
│   ├── tenancy.py               ← 重构:从 token/membership 解析 tenant context
│   ├── storage.py / metrics.py / config.py
├── db/                          (已有)
├── domains/
│   ├── leads / render_jobs / admin / quotas / style_templates  (已有,不动)
│   ├── identity/                ← 新增
│   │   ├── models / schemas / service
│   │   ├── auth_router.py       ← /api/v1/auth/*
│   │   ├── router.py            ← /api/v1/identity/*
│   │   ├── permissions.py       ← permission code 与角色映射
│   │   └── tokens.py            ← JWT / refresh token 签发与校验
│   ├── material/                ← 新增
│   │   ├── models / schemas / service / router / public
│   ├── quantity/                ← 智能算量
│   │   ├── models / schemas / service
│   │   ├── su_schemas.py        ← SU v2 payload schema
│   │   ├── router.py            ← /api/v1/su/quantities + /api/v1/supply/quantities/*
│   │   ├── export.py            ← Excel / PDF 导出
│   │   └── templates/
│   └── analytics/               ← 新增
│       ├── models / schemas / service / router
│       ├── projections.py       ← 事件订阅 + 预聚合任务
│       └── public.py
├── workers/
│   ├── celery_app.py            (已有)
│   ├── outbox_publisher.py      ← 新增
│   ├── analytics_projector.py   ← 新增
│   └── quote_export_tasks.py    ← 新增
└── integrations/                (已有)
```

**强约束**:domain 间禁止直读对方 `models/service`,只能 `from app.domains.<x>.public import ...`。Linting 强制(详见 plan)。

---

## 3. SU 插件接入(概念)

### 3.1 概述

- SU 插件由我方开发,已成型
- 插件**仅推送智能算量 v2 结构化 JSON**,不推送 3D 模型文件
- 主功能:根据 SU 模型生成"组件 / 面级明细 / 部品 / 材料标签 / 数量"清单
- 当前唯一有效协议为 `/api/v1/su/quantities` + `protocol_version=2`;历史 SU quote 协议和场景/BoM 数组式 payload 已删除,不得用于后续设计

### 3.2 同步数据内容

| 类别 | 内容 | 用途 |
|---|---|---|
| 项目与模型元数据 | 项目编号、项目名、模型标识、模型来源版本、幂等键 | 建 `QuantitySheet` 与 `QuantityModelVersion` |
| 组件树 | 稳定组件编码、名称、组件类型 | 建 `QuantityComponent` |
| 面级明细 | 稳定面编码、材质标签、面积 | 建 `QuantityFace` |
| 部品清单 | 稳定部品编码、名称、数量、单位、材质标签 | 建 `QuantityPart` |

### 3.3 鉴权方针(概念)

- SU 插件使用统一 IAM 的租户业务用户账号,登录时 `client_id='su-plugin'`
- 推送鉴权链路要求:JWT 有效 + `client_id='su-plugin'` + membership active + 租户启用 `supply` 模块 + 当前 subject 具备 `quantity:ingest`
- 多 membership 用户登录流程:**未传 tenant_id 时返回 400 + 候选列表,插件让用户选完后重试 login 一步完成绑定**(与 Web 入口共用统一模式)
- 会话可在供应链后台独立识别(`client_id='su-plugin'`)与吊销

> SU payload 以 [智能算量 v2 设计](2026-06-21-intelligent-quantity-v2-design.md#5-su-v2-同步协议) 和当前 `apps/api/app/domains/quantity/su_schemas.py` 为准。

### 3.4 推送幂等与版本

- 同一 `idempotency_key` 重复推 → 返回已有结果
- 同一 `project.code` + 不同 key → 同一算量单下创建新的只读模型版本
- 每个模型版本创建初始运营版本;设计师和运营人员只修改运营版本
- 自动继承上一模型版本中相同"组件编码 + 面/部品编码 + 材料标签"的 SKU 映射
- 已发布或已导出的运营版本不可修改;继续调整时复制创建新运营版本

### 3.5 协议演进

- payload 必须包含数字型 `protocol_version`
- 当前仅接受 `protocol_version=2`
- 新增字段必须先更新智能算量 v2 契约、后端 `SuQuantityPayload`、OpenAPI、API client 和 SU 插件
- 不保留 SU v1/quote 协议兼容桥接

---

## 4. 横切关注点(模型与原则)

### 4.1 鉴权模型

**核心组件**:
- 新增 `app/domains/identity/` 统一处理登录、refresh、会话、租户 membership、角色权限
- `app/core/security.py` 提供 4 个 dependency:`require_subject()`、`require_permission(*tenant_codes)`、`require_platform_permission(*platform_codes)`、`require_client_id(*allowed_client_ids)`(后者用于 SU 推送等强 client 约束的路由;SU 推送同时要求 `client_id='su-plugin'` 与 `quantity:ingest`,见 §3.3)
- `access_token` JWT 短有效期,`refresh_token` opaque + 服务端存 hash
- `user_sessions` / `refresh_tokens` 表记录客户端、设备、吊销/轮换状态
- 不再把 SU 插件会话写入 `admin_sessions`

**Dependency scope 校验原则**:
- `require_permission` 隐式要求 `subject_scope='tenant'`(token 含 `tenant_id`/`membership_id`)
- `require_platform_permission` 隐式要求 `subject_scope='platform'`
- 跨 scope 调用返回 `403 WRONG_SCOPE`
- 同一 token 不能同时拥有两个 scope;切换需重签 token

**平台管理员与供应链业务用户**:
- 平台管理员:平台级 subject,拥有 `platform:*` permission
- 供应链业务用户:某租户的 membership,拥有租户级 permission
- 同一自然人可同时持有两边,但任一时刻 token 上下文只代表一种 scope

> 具体 dependency 实现、错误码集合、token claim 字段清单见 **p0-02** plan。

### 4.2 租户上下文

**约束**:
- `tenant` scope 业务表必带 `tenant_id` 列 + 复合索引(第一列)
- `platform` / `global` / `cross-cutting` scope 表不带 `tenant_id`
- service 方法签名:tenant scope 服务接受 `tenant_id: str`,内部自动过滤;platform/global 服务不需要
- JWT 中 `tenant_id` / `membership_id` 在登录或租户选择时确定;切换租户必须重新签发,不允许仅改请求头

### 4.3 权限模型

**层次**:权限点(permission code)是底层授权;角色是权限点集合,用于配置和默认授权模板;业务代码只检查权限点。

**权限点清单**(15 个,v3.0 含新增 `platform:membership:manage`):

| 范围 | 权限点 | 用途 |
|---|---|---|
| 平台 | `platform:tenant:manage` | 创建/禁用租户、维护租户基础信息 |
| 平台 | `platform:module:manage` | 配置租户可用模块 |
| 平台 | `platform:user:manage` | 管理**平台级 subject 自身**(给某人授予 / 撤销 `platform-admin` role) |
| 平台 | `platform:membership:manage` | **跨租户管理 membership 与 role 绑定**;用于 bootstrap 首位 tenant-admin、强制解绑最后一个 tenant-admin 等兜底操作(v3.0 新增,避免与 `platform:user:manage` 语义混用) |
| 租户 | `tenant:member:manage` | 管理租户成员与成员会话 |
| 租户 | `tenant:role:manage` | 创建/修改/删除本租户自定义 role,绑定 permission |
| 租户 | `tenant:invite` | 邀请新成员加入本租户 |
| 租户 | `material:read` / `material:write` / `material:price:write` | 材料库相关 |
| 租户 | `quantity:read` / `quantity:write` / `quantity:price:read` / `quantity:export` / `quantity:ingest` | 智能算量相关 |
| 租户 | `analytics:dashboard:read` | 看板查看 |

**默认 seed 角色**(仅 2 个 — 平台预设):

| 角色 | Scope | tenant_id | 权限点 | 含义 |
|---|---|---|---|---|
| `platform-admin` | platform | null | `platform:tenant:manage`、`platform:module:manage`、`platform:user:manage`、`platform:membership:manage` | 平台运营人员,跨租户管理(含 bootstrap / 兜底操作 membership) |
| `tenant-admin` | tenant | null(平台模板) | `tenant:member:manage`、`tenant:role:manage`、`tenant:invite` | **租户内的"组织管理员",只管成员与角色,不带任何业务能力** |

> 注:平台**不再 seed** 任何业务岗位 role(supply-admin / material-admin / quantity-surveyor / analytics-viewer);这些由租户的 tenant-admin 在租户内自建,组合需要的 permission。

**租户自定义 role**:
- `roles` 表 `tenant_id` 字段 nullable:**null** = 平台预设模板,**非 null** = 该租户自建
- tenant-admin 通过 `tenant:role:manage` 权限创建本租户 role,组合任意租户级 permission(`material:*` / `quote:*` / `analytics:*` 等),**不能授予 platform:* 或 `tenant:role:manage` / `tenant:member:manage` / `tenant:invite` 这类管理权限**(避免提权)
- 同一 tenant 内 role.code 唯一(由 `(tenant_id, code)` 约束保证)
- `tenant-admin` 模板 role 不带业务 permission,租户 admin 若自己也要做业务,需另外绑定自建的业务 role

**tenant-admin 委派规则**(防止超管"传位"失控):
- **平台模板 `tenant-admin` role 可以由现任 tenant-admin 绑定给同租户其他成员**(`tenant:member:manage` 权限允许),实现多管理员协作或交接
- **`platform-admin` 平台 role 不可由 tenant-admin 绑定**(任何 platform scope role 都不行):`PUT /memberships/{id}/roles` 接口校验 — 若 role.scope='platform' 而调用者非平台 subject,返回 `403 PERMISSION_DENIED`
- **自建租户 role 仍受防提权黑名单约束**:即便 tenant-admin 自建 role 时也不能把 `tenant:role:manage` 等管理权限塞进去(避免业务用户拿到管理权限后再绕回头给自己升级)
- **租户最少 1 个 tenant-admin 约束**:若解绑某成员的 tenant-admin role 后该租户将没有任何 tenant-admin,返回 `409 LAST_TENANT_ADMIN_REQUIRED`(防止租户失控);**例外**:持有 `platform:membership:manage` 的平台 subject 可以强制操作(用于换人 / 兜底);bootstrap 首位 tenant-admin 也走这个权限

**新成员零默认权限**:
- 加入 tenant(创建 `tenant_memberships` 行)后,成员默认 **0 个 role**
- 必须由 tenant-admin 显式绑定 role(通过 `tenant_membership_roles`)才能访问任何业务数据
- 登录后 `GET /api/v1/identity/me` 返回 `permissions: []`;supply-web 菜单全空,提示"请联系管理员授予权限"

**典型租户初始化流程**:
1. 平台管理员开通租户 → tenant + 1 个 `tenant_module_access(supply_chain, enabled=true)`
2. 平台管理员把首位用户 invite 到该 tenant + 绑 `tenant-admin` role
3. tenant-admin 在租户内创建业务 role(如自定义 `算量员` = `material:read` + `quote:*`)
4. tenant-admin 邀请其他成员并绑业务 role

**permission_version 机制**:JWT 携带 `permission_version`,后端校验与当前 membership/user 记录一致,不一致时 access token 失效。bump 触发场景:
- membership-role 绑定/解绑变化
- 自定义 role 的 permission 组合变化
- 模块授权(`tenant_module_access`)变化
- 详细 bump 规则与平台级版本字段位置见 **p0-02** plan。

### 4.4 审计原则

**关键操作必须 audit**(按域分组):
- **identity 域(P0 起)**:登录成功/失败、登出、refresh 异常、会话吊销、模块授权变更、角色权限模板变更、membership 状态变更
- **material 域(P1 起)**:类目/品牌/产品/SKU CRUD、价格表 CRUD、产品上架/下架
- **quote 域(P2 起)**:SU 推送 ingest(含失败)、BoM 编辑、SKU 映射、报价导出、报价归档/删除
- **analytics 域(P3 起)**:Outbox failed 事件手动 retry、看板配置变更

**audit subject 模型**:`subject_scope + identity_user_id + client_id + optional (tenant_id, membership_id)`。Phase 0 抽象 identity-aware audit service,不沿用旧 `AdminAuditService` 的 `admin_user_id` 语义。

> 具体字段定义、登录失败/匿名特例处理见 **p0-01** / **p0-02** plan。

### 4.5 错误处理

- 沿用现有错误响应格式
- 新增业务错误类继承现有 base(`MaterialNotFoundError` 等),具体清单与 HTTP 映射见各 phase plan

### 4.6 校验

- 入参:Pydantic v2 schema
- 出参:Response model 显式声明
- OpenAPI 自动产出,admin-web 用 `apps/admin-web/src/api/` 现有 client 工具消费

### 4.7 可观测性

**指标维度**(具体指标名与标签见各 phase plan):
- 业务计数:`quote_ingestions_total`、`quote_exports_total` 等
- 业务质量:`material_mapping_rate`、`material_search_p95_ms`
- 基础设施:`outbox_pending_age_seconds`、`outbox_failed_total`

**日志**:沿用 `app/core/logging.py` structured logger,必带 `trace_id` + `subject_scope` + `identity_user_id` + `client_id`;`tenant_id` / `membership_id` 仅 `subject_scope='tenant'` 时必带。

### 4.8 限流

- SU 推送按 `client_id='su-plugin'` 会话维度 Redis 滑窗,默认 60/min
- 配置走 `app/core/config.py`

### 4.9 事务与一致性

**约束**:
- `get_db_session()` 不自动 commit/rollback,事务边界落在 service 层
- service 方法显式 `session.begin()` 或 `with session.begin():` 包裹写
- 业务异常按业务错误类抛出,让事务 context 自动 rollback
- **写 Outbox 事件必须与业务写入同事务**(同 session、同 `begin()` 块)
- 跨 domain 调用通过显式 service 注入同一 session
- 幂等冲突:捕获 `IntegrityError` 查回已有结果返回,不抛 500
- 跨服务最终一致走 Outbox,绝不跨进程同步强一致

---

## 5. 数据架构

### 5.1 存储分层

| 层 | 用途 | 复用/新增 |
|---|---|---|
| PostgreSQL | IAM、租户、业务数据、outbox | 复用,加新表 |
| Redis | 限流、缓存 | 复用 |
| Celery + Redis | 异步任务(导出、Outbox publisher、Analytics 聚合) | 复用 |
| S3 / OSS | 材料图、导出文件 | 复用 storage 抽象 |

### 5.2 通用表基类

按 scope 拆两套基类,避免对全局表强加 `tenant_id`:

- **`_AuditedBase`**:所有表共享(id、时间戳、created_by、updated_by、deleted_at、version 乐观锁)
- **`TenantScopedBase(_AuditedBase)`**:`tenant` scope 业务表用,带非空 `tenant_id` + 索引
- **`PlatformBase(_AuditedBase)`**:`platform` / `global` / `cross-cutting` scope 用,不带 `tenant_id`(若需 tenant 引用由子类显式声明 FK)

具体 SQLAlchemy 实现见 **p0-01** plan(基类定义)和各业务 phase plan(子类应用)。

### 5.3 核心表清单(按 domain + scope)

**scope 取值**:
- `platform` — 平台元数据(仅平台 subject 可写)
- `global` — 跨租户共享数据(统一身份、客户端登记等)
- `tenant` — 租户内业务数据(必带 `tenant_id`,继承 `TenantScopedBase`)
- `cross-cutting` — 横切基础设施(按事件携带 `tenant_id` 但表本身不强制)

| Domain | 表 | Scope | 说明 |
|---|---|---|---|
| **identity** | `identity_users` | global | 统一用户身份 |
| identity | `tenants` | platform | 租户主表,由 `platform:tenant:manage` 维护 |
| identity | `tenant_memberships` | global | user-tenant 桥接表 + 角色集合 + `permission_version` |
| identity | `tenant_module_access` | platform | 租户模块授权,本期 `module_code` 取值 = `{supply_chain}` |
| identity | `app_clients` | platform | 客户端登记;v3.0 seed 5 条 = 3 启用(platform-admin-web / supply-web / su-plugin)+ 2 disabled 占位(wechat-mini-app / wechat-h5,见 §10.6.1) |
| identity | `roles` | global | 角色模板,含 `scope` + `tenant_id`(null=平台预设,非 null=租户自建)+ `is_system` |
| identity | `permissions` | global | 权限点定义 |
| identity | `role_permissions` | global | 角色 → 权限点映射 |
| identity | `tenant_membership_roles` | global | membership 与 role 多对多绑定;同租户内成员可绑多个 role(并集生效) |
| identity | `user_sessions` | global | 登录会话(`identity_user_id` + 可选 `tenant_id` + `client_id`) |
| identity | `refresh_tokens` | global | refresh token hash、轮换链路、吊销状态 |
| identity | `identity_audit_events` | global | IAM 主体的审计日志(`subject_scope` 四元组 + 操作/结果/错误码)— C 端 audit 走独立 `consumer_audit_events`,后续 spec |
| **material** | `materials_categories` | tenant | 类目树 |
| material | `materials_brands` | tenant | 品牌 |
| material | `materials_products` | tenant | 产品 |
| material | `materials_skus` | tenant | 最小可售单位 |
| material | `materials_price_lists` | tenant | 价格表(版本化) |
| material | `materials_price_list_items` | tenant | 价格表行 |
| material | `materials_media_assets` | tenant | 图片/3D 模型引用 OSS |
| **quote** | `quotes_projects` | tenant | 报价项目 |
| quote | `quotes_imports` | tenant | 导入批次(每次 SU 推送一个) |
| quote | `quotes_scenes` | tenant | 场景(房间) |
| quote | `quotes_bom_items` | tenant | BoM 行(含 SKU 映射 + 价格快照) |
| quote | `quotes_exports` | tenant | 异步导出记录 |
| **analytics** | `analytics_event_log` | tenant | 事件流(append-only) |
| analytics | `analytics_consumed_events` | cross-cutting | 消费侧幂等去重表(`event_id` PK) |
| analytics | `analytics_metric_snapshots` | tenant | 预聚合指标(日/周/月) |
| analytics | `analytics_dashboard_configs` | tenant | 看板配置(JSON) |
| **横切** | `platform_outbox` | cross-cutting | Outbox 事件出箱表 |
| 横切 | `platform_file_objects` | cross-cutting | 文件对象索引;复用如有,否则新增 |

> 具体字段、唯一约束、索引详见各 phase plan。Phase 0 后后台与供应链入口统一使用 `identity_users` / `user_sessions`;旧 `admin_users/admin_sessions` 不作为兼容目标。

### 5.4 Outbox 模式

**为什么**:Analytics 域订阅事件做预聚合(解耦);未来可外发事件。

**写入路径**:业务事务里同时写主表和 outbox 行(同 session 同 begin)。

**消费路径**:Celery Beat 定时扫 `status='pending'`,用 `FOR UPDATE SKIP LOCKED` 锁定,投递到本地 Celery 队列(Redis backend,不引入 RabbitMQ)。

**失败与幂等原则**:
- 消费侧用 `event.id` 做幂等键,`analytics_consumed_events` 去重
- 失败重试:单事件最多 N 次,指数退避,达上限标 `status='failed'` 并触发告警
- 不引入独立失败队列;failed 留在 `platform_outbox`,管理端提供"失败事件"列表 + 手动重置

> 具体表字段、重试次数、退避间隔、消费 worker 实现见 **p3-01** plan。

### 5.5 数据库迁移

- 用现有 Alembic(`apps/api/alembic.ini`)
- 每个 plan ≥ 1 migration 文件,命名约定 `alembic/versions/2026060501_<desc>.py`
- 生产 migration 分两步:发兼容 schema → 发新应用代码
- 严禁直接改生产 DB

### 5.6 OSS 用法

复用 `app/core/storage.py`。路径模板示例:
- 材料库产品图:`tenants/{tenant_id}/materials/{product_id}/{asset_id}.{ext}`
- 品牌 Logo:`tenants/{tenant_id}/brands/{brand_id}/logo.{ext}`
- 报价导出:`tenants/{tenant_id}/exports/quotes/{export_id}.{xlsx|pdf}`

业务表只存 `file_object_id`,不存 OSS 路径。

### 5.7 Analytics 数据策略

**MVP**(PG 内):`analytics_event_log` append-only + `analytics_metric_snapshots` 预聚合 + 看板只查预聚合表。

**V2 演进**:event_log 同步 ClickHouse(如需);看板直查列存;analytics 域退化为看板配置。

### 5.8 备份与灾备

完全复用现有项目策略,本 spec 不另规定。

---

## 6. 前端架构

### 6.1 整体方针

**在现有 `apps/admin-web` 工程内扩展**,通过路由前缀与登录状态区分两种客户端:

- `/platform/*` 路由 → `client_id='platform-admin-web'`,展示平台级管理(本期 UI 不落地)
- `/supply/*` 路由 → `client_id='supply-web'`,展示供应链业务能力
- 前端 meta 使用 `permission`(tenant 级)或 `platformPermission`(平台级)
- 已登录后切换入口必须调用 `POST /api/v1/auth/switch-entry` 重签 token,不允许前端自报 `client_id` 覆盖 token claim

沿用现有 Vue 3 + Vite 5 + TS + Element Plus + Pinia + ECharts + vue-router 技术栈与目录约定。

### 6.2 新增目录

```
apps/admin-web/src/
├── api/
│   ├── auth.ts            ← 新增:登录/refresh/logout/租户选择/入口切换
│   ├── identity.ts        ← 新增:当前 subject、membership、sessions、modules
│   ├── material.ts        ← 新增
│   ├── quote.ts           ← 新增
│   └── analytics.ts       ← 新增
├── views/
│   ├── auth/              ← 新增:Login / TenantSelect / EntrySelect
│   ├── identity/          ← 新增:MySessions(P0) / MemberSessions(P2)
│   ├── tenant-admin/      ← 新增(P0,p0-04):RoleManagement / MemberRoles — tenant-admin 在租户内管理 role 与成员
│   ├── material/          ← 新增
│   ├── quote/             ← 新增
│   └── analytics/         ← 新增
└── router/                ← 现有,扩展
```

注:`views/tenant-admin/` 是 v3.0 角色自治模型的载体,由 p0-04 plan 落地;permission gate 用 `tenant:role:manage` / `tenant:member:manage`,普通 tenant-member 看不到这些页面。

### 6.3 路由约定

- tenant 路由用 `meta.permission`,由 `require_permission` 校验
- platform 路由(`/platform/*`)用 `meta.platformPermission`,由 `require_platform_permission` 校验
- 平台级路由不进入供应链菜单

具体路由表代码示例见各 UI plan。

### 6.4 状态管理

新增 Pinia stores(具体字段见各 plan):
- `stores/auth.ts` — token、登录/登出/refresh 操作、失效拦截
- `stores/identity.ts` — 当前 subject、tenant_id、membership_id、roles、permissions
- `stores/material.ts` — 类目树、筛选状态
- `stores/quote.ts` — 当前报价、BoM 编辑草稿

不引入新状态库。

### 6.5 API 客户端

每个 domain 一个 `src/api/<domain>.ts`,沿用现有 admin-web 风格(不引入 openapi-fetch 等新工具)。

### 6.6 设计系统

完全复用 Element Plus。仅在 `src/views/<domain>/components/` 下新增业务定制组件。

### 6.7 会话识别

**Phase 划分**:
- **P0**:`MySessions.vue`(当前用户查看与吊销自己的所有客户端会话,含 SU 插件)
- **P2**:`MemberSessions.vue`(租户管理员查看与吊销本租户成员会话,实现 QT-15)
- **后续 spec**:平台级跨租户会话管理

会话按 `client_id` + `client_type` 展示标签;吊销同步 revoke refresh token,自吊销当前 session 触发跳转登录页。

### 6.8 错误处理

复用全局 error 处理。新增业务错误码映射到中文消息(具体见各 plan)。

### 6.9 性能

- BoM 列表用虚拟滚动(按 plan 决定是否加 vue-virtual-scroller)
- 材料图 `loading="lazy"`
- 大型 Excel 导出异步任务 + 前端轮询

---

## 7. 部署与运维

### 7.1 启动

完全复用 `npm run start:local` 一键启动。新增 worker 自动注册到现有 Celery。

### 7.2 配置项

新增 `app/core/config.py` settings(向后兼容,默认值合理):
- material 搜索相关
- quote SU 限流
- 导出大小限制
- Outbox publisher 配置

具体字段名与默认值见各 phase plan。

### 7.3 Migration 执行

`cd apps/api && uv run alembic upgrade head` — 每 plan 完成后执行。

### 7.4 监控告警

(如有 Prometheus + Grafana)告警维度:SU 同步失败率、Outbox 失败计数、导出 P95、BoM 映射率异常。具体阈值见各 plan。

### 7.5 安全

- SU 推送限流(会话 + tenant 双维度)
- 文件上传走预签名 URL
- 审计日志覆盖所有写操作

---

## 8. 功能矩阵

### 8.1 约定

- **角色**:`普通用户` / `算量员` / `管理员` / `平台超管`
- **Phase**:`P1`-`P3` 详见第 9 章;`P3+` 表示 V2;**`P0` 为身份/权限基础设施,不列入业务功能矩阵**

| 功能矩阵称谓 | v3.0 标准身份 | 说明 |
|---|---|---|
| 普通用户 | C 端用户(本期不落地供应链入口) | 仅用于 V2 / 后续 C 端材料浏览;身份模型见 §10.6.1 |
| 算量员 | 持有 `material:read` + `quote:read/write/export/ingest` 的 tenant-member | 由 tenant-admin 自建 role(命名由租户自定,例如"高级算量员"、"初级算量员"、"报价操作员")绑定,平台不预设任何业务岗位 role |
| 管理员 | 持有 `material:*` 等业务权限的 tenant-member | 同上,由 tenant-admin 自建 role 绑定(例如"材料库管理员"、"看板管理员") |
| 租户管理员 | seed role `tenant-admin`(仅管成员/角色/邀请,**不含业务能力**) | 平台预设,管租户内的人和 role,不参与业务操作 |
| 平台超管 | seed role `platform-admin` | 平台级 subject,跨租户管理 |

### 8.2 Material 域

> 本期不做 C 端入口;MT-01~05 浏览/搜索由算量员/管理员在 supply-web 内使用,为 QT-05 SKU 映射做准备。如需 C 端入口另列后续 spec。

| # | 功能 | 角色 | Phase | 描述 |
|---|---|---|---|---|
| MT-01 | 材料库列表浏览 | 算量员/管理员 | P1 | 分类导航 + 关键词搜索 + 多维筛选 |
| MT-02 | 按类目树筛选 | 算量员/管理员 | P1 | 多级类目级联 |
| MT-03 | 多维筛选 | 算量员/管理员 | P1 | 品牌、价格区间、规格、状态 |
| MT-04 | 关键词搜索 | 算量员/管理员 | P1 | 名称/型号/品牌模糊匹配 |
| MT-05 | 材料详情页 | 算量员/管理员 | P1 | 多图、参数、价格 |
| MT-06 | 类目管理 | 管理员 | P1 | 树形 CRUD |
| MT-07 | 品牌库 CRUD(不含 Logo) | 管理员 | P1 | 名称、country 等基础字段;Logo 随 MT-13 在 p1-ext-02 实施 |
| MT-08 | 产品 CRUD | 管理员 | P1 | 完整产品信息维护 |
| MT-09 | SKU CRUD | 管理员 | P1 | 多规格、颜色、尺寸 |
| MT-10 | 产品上架/下架 | 管理员 | P1 | 状态控制 |
| MT-11 | 批量导入产品 | 管理员 | P1-ext | Excel 模板上传 |
| MT-12 | 价格表管理 | 管理员 | P1 | 多版本、生效时间 |
| MT-13 | 产品图片上传 | 管理员 | P1-ext | 多图、首图、排序,OSS 直传 |
| MT-14 | 3D 模型上传 | 管理员 | P3+ | .glb 上传 + 详情页 3D 预览 |
| MT-15 | 调价审批流 | 管理员 | P3+ | 提案 → 审批 → 生效 |
| MT-16 | 收藏 | 普通用户 | P3+ | V2(需 C 端入口) |
| MT-17 | C 端浏览入口 | 普通用户 | P3+ | 推迟到独立 spec |

### 8.3 Quote 域（已被智能算量 v2 取代）

> 本节描述的旧 quote 域（`quotes_*` 表、`/api/v1/su/quotes`、`/api/v1/supply/quotes*`、`quote:*` 权限、QT-01..15 用户任务）已被智能算量 v2 干净切换删除，不保留兼容入口。当前算量能力以 §8.1 `quantity` 域与 [智能算量 v2 设计](2026-06-21-intelligent-quantity-v2-design.md) 为准。下表仅作历史设计记录，不得作为新设计或开发依据。

| # | 功能 | 角色 | Phase | 描述 |
|---|---|---|---|---|
| QT-01 | 接收 SU 推送 | 系统 | P2 | 异步入库,新批次 active,旧批次 superseded |
| QT-02 | 报价项目列表 | 算量员 | P2 | 搜索 + 筛选 + 排序 |
| QT-03 | 报价项目详情 | 算量员 | P2 | 场景树 + BoM 表 + 金额汇总 |
| QT-04 | BoM 行编辑 | 算量员 | P2 | 数量调整、增删行 |
| QT-05 | 材料标签映射 SKU | 算量员 | P2 | 把 `material_tag` 绑定到 SKU,自动取价 |
| QT-06 | 报价整体汇总 | 算量员 | P2 | 场景级 + 项目级金额 |
| QT-07 | Excel 导出 | 算量员 | P2 | 多模板,异步任务 |
| QT-08 | PDF 导出 | 算量员 | P2 | 带封面/盖章位,异步任务 |
| QT-09 | 报价归档/删除 | 算量员 | P2 | 软删 |
| QT-10 | 版本管理(列表/切换) | 算量员 | P3+ | V2 |
| QT-11 | 版本对比 | 算量员 | P3+ | V2 |
| QT-12 | 批量映射建议 | 算量员 | P3+ | 可选引入 AI |
| QT-13 | 整体调价 | 算量员 | P3+ | V2 |
| QT-14 | 报价审批流 | 算量员 | P3+ | V2 |
| QT-15 | SU 会话识别与吊销 | 管理员 | P2 | 通过 MemberSessions.vue 吊销成员 SU 会话,需 `tenant:member:manage` |

### 8.4 Analytics 域

| # | 功能 | 角色 | Phase | 描述 |
|---|---|---|---|---|
| AN-01 | 供应链驾驶舱 | 管理员 | P3 | 报价数、金额、活跃算量员、SU 同步成功率 |
| AN-02 | 报价项目状态分布 | 管理员 | P3 | 饼图 |
| AN-03 | 报价金额趋势 | 管理员 | P3 | 折线图(按周/月) |
| AN-04 | 材料使用排行 | 管理员 | P3 | Top N SKU |
| AN-05 | 品类销量分布 | 管理员 | P3 | 柱状图 |
| AN-06 | SU 同步统计 | 管理员 | P3 | 总次数、成功率、平均 BoM 项数 |
| AN-07 | 算量员活跃度 | 管理员 | P3 | DAU/WAU |
| AN-08 | 时间维度筛选 | 管理员 | P3 | 日/周/月/年/自定义 |
| AN-09 | 维度交叉筛选 | 管理员 | P3 | 项目/品牌/类目 |
| AN-10 | 看板导出 | 管理员 | P3 | PDF/PNG |
| AN-11 | 自定义看板布局 | 管理员 | P3+ | V2 |
| AN-12 | 自定义指标 | 平台超管 | P3+ | SQL 配置(V2) |

### 8.5 汇总

| 域 | 总数 | P1(最小闭环) | P1-ext | P2 | P3 | P3+ |
|---|---|---|---|---|---|---|
| Material | 17 | 11 | 2 | 0 | 0 | 4 |
| Quote | 15 | 0 | 0 | 10 | 0 | 5 |
| Analytics | 12 | 0 | 0 | 0 | 10 | 2 |
| **合计** | **44** | **11** | **2** | **10** | **10** | **11** |

> 业务功能最小闭环 V1(P1+P2+P3,不含 P0 基础设施):31 个
> P1-ext 候选:2 个(MT-11/MT-13)
> V2 储备:11 个

---

## 9. 阶段规划

### 9.1 总览

```
┌──────────┬──────────┬──────────┬──────────┐
│ Phase 0  │ Phase 1  │ Phase 2  │ Phase 3  │
│ IAM/RBAC │ Material │  Quote   │Analytics │
│  1-2 周  │  1-2 周  │  2-3 周  │  1-2 周  │
└──────────┴──────────┴──────────┴──────────┘
```

**总周期**:5-9 周完成 V1。每 Phase 内 plan 顺序执行,不并行。

### 9.2 Phase 0:IAM / 租户 / 权限基础(1-2 周)

**目标**:建立统一身份中心、租户 membership、JWT/refresh token、permission code 模型,为后续 phase 提供共同授权基础。

**plan**:
- **p0-01 identity-foundation**:identity 域 12 张表(含 `tenant_membership_roles`、`identity_audit_events`)+ migration + seed 默认租户/2 个 seed role/15 个 permission/模块授权 + C 端占位;TenantScopedBase/PlatformBase 基类;identity-aware audit service
- **p0-02 auth-token-permission**:所有 `/api/v1/auth/*` 与 `/api/v1/identity/*` 接口(含租户自定义 role CRUD + membership-role 绑定);JWT 签发/校验;refresh token 轮换;4 个 dependency scope 校验;permission_version bump 机制(6 个本期场景 + 1 个预留场景);租户模块授权 CRUD;防提权与"最少 1 个 tenant-admin"约束;SU 鉴权链路 smoke test
- **p0-03 supply-auth-ui-shell**:supply-web 登录页(Login/TenantSelect/EntrySelect)、`stores/auth.ts` + `stores/identity.ts`、`MySessions.vue`、基于 permission 的菜单过滤;**零权限新成员场景**(空菜单 + 引导提示)
- **p0-04 tenant-role-management-ui**(**P1 启动前置**):tenant-admin 在 supply-web 内的"角色与成员管理"页(`views/tenant-admin/RoleManagement.vue` + `MemberRoles.vue`)— 创建/编辑/删除自建 role(含 permission 多选 + 防提权前端校验)、列出本租户成员、整体覆盖式绑定 role;**作为 P1 启动前置条件**:若 p0-04 未完成,Phase 1 实施时算量员/材料管理员等业务角色没法在租户内被创建,等于业务功能无法验证。本 plan 不允许跳过

**高层退出条件**:
- 三种 subject(平台管理员/供应链业务用户/SU 插件)可分别登录
- access token JWT + refresh token 可轮换/吊销/scope 隔离
- supply-web 可登录、菜单按 permission 过滤、查看与吊销自己的会话
- tenant-admin 可创建/编辑/删除本租户自定义 role,并为成员绑定 role(p0-04 作为 P1 启动前置)
- 租户模块授权可配置并在登录/SU 推送链路生效
- SU 插件鉴权 smoke test(curl/pytest fixture 模拟)通过
- 后台与供应链入口均通过统一 identity/JWT/dependency 鉴权,不再依赖旧 admin session

### 9.3 Phase 1:Material 域(1-2 周)

**目标**:建好材料库最小闭环,算量员/管理员可在 supply-web 内浏览搜索(为 P2 SKU 映射做准备)。

**业务功能**:MT-01~MT-10、MT-12(最小闭环,不含 MT-11 批量导入与 MT-13 图片上传)。

**前置依赖**:Phase 0 完成。

**plan**:
- **p1-01 material-domain**:后端 domain 骨架 + 6 张表(categories/brands/products/skus/price_lists/price_list_items)+ 列表/详情/搜索 API + 单元测试
- **p1-02 material-supply-ui**:supply-web 材料中心 UI

**P1-ext(可选)**:
- **p1-ext-01 material-bulk-import**:MT-11 批量导入
- **p1-ext-02 material-image-upload**:MT-13 + 品牌 Logo 上传

**高层退出条件**:管理员能完整建一个类目树→品牌→产品→SKU→价格;搜索可用;material 域写操作 audit 覆盖;pytest/ruff 通过。

### 9.4 Phase 2:Quote 域(2-3 周)（已被智能算量 v2 取代）

> 本阶段原计划的 quote 域骨架、SU v1 接入、报价 UI 与映射导出均已被智能算量 v2 干净切换取代，对应 P2-01..04 计划已标记为已废弃。当前算量业务闭环以 [智能算量 v2 实施计划](../plans/2026-06-21-task-quantity-v2-intelligent-quantity-implementation-plan.md) 为准。下文仅作历史设计记录。

**目标**:接入 SU 插件,把 BoM 算量数据变成可导出的报价单。**核心业务闭环**。

**业务功能**:QT-01~QT-09、QT-15。

**前置依赖**:
- **Phase 0 完成**(IAM + tenant-admin 自治 UI)
- **Phase 1 Material 最小闭环完成**(p1-01 + p1-02):Quote 域的 SKU 映射(QT-05)、单价快照取价、报价导出明细均依赖 `materials_skus` / `materials_price_lists` / `materials_brands` 等表与查询接口存在;P1-ext(批量导入、图片上传)不阻塞 P2

**plan**:
- **p2-01 quote-domain-skeleton**:后端 domain 骨架 + 5 张表 + 单元测试;**若 `platform_outbox` 表未在 P1 创建**(取决于 P1 是否预埋 Material 事件),则在此创建 + L3 ref §5.2 完整 schema + outbox 单元测试 stub(写入即可,publisher 留 p3-01)
- **p2-02 su-ingestion**:SU 推送接口(完整鉴权链路 + 多 membership 选择)+ 幂等 + 批次管理 + 自动映射继承 + 集成测试
- **p2-03 quote-supply-ui-bom**:supply-web 报价列表/详情/BoM 编辑 UI + 成员会话管理页(MemberSessions.vue,实现 QT-15)
- **p2-04 material-mapping-export**:SKU 映射 UI + Excel/PDF 异步导出(含 WeasyPrint 系统依赖落地);需 WeasyPrint 三处验证(Docker/本地/CI)

**高层退出条件**:SU 推送 → 报价 → 映射 → 汇总 → 导出全流程跑通;BoM 快照不被调价影响;批次自动继承映射;quote 域写操作 audit 覆盖;SU 会话识别与吊销可用。

### 9.5 Phase 3:Analytics 域(1-2 周)

**目标**:基于 Outbox 事件总线,搭出供应链运营看板。

**业务功能**:AN-01~AN-10。

**前置依赖**:
- `platform_outbox` 表已在首次需要事件预埋的 phase 创建(v3.0:**P1 启动时由 `p1-01 material-domain` 创建**,Material 域有价格变更等事件需预埋);若 Material 域本期不发事件,则**最晚由 `p2-01 quote-domain-skeleton` 创建**(`quote.ingested` 事件)
- P1/P2 业务写入路径已预埋 Outbox 事件(同事务写入)

**plan**:
- **p3-01 analytics-events-outbox**:Outbox publisher worker(消费已存在的 `platform_outbox` 表)+ analytics 域 4 张表 + 订阅 worker(消费 → 写 analytics_event_log + 预聚合)+ 失败重试与去重 + 管理端 failed retry 接口
- **p3-02 analytics-dashboard**:supply-web 供应链看板页 + ECharts 图表 + 时间/维度筛选 + 失败事件管理视图

> 注:`platform_outbox` 表 schema 由 L3 ref §5.2 维护;**创建该表的 plan 必须包含完整字段**(status / attempt_count / next_attempt_at 等),即便本 phase 暂时不实现 publisher。

**高层退出条件**:业务写入 → Outbox → analytics 表更新 < 5s P95;看板查询不查业务表;Outbox failed 事件可管理。

### 9.6 风险与应对

| 风险 | 触发 | 应对 |
|---|---|---|
| SU 插件输出格式变化 | 插件升级 | 先更新智能算量 v2 契约、`SuQuantityPayload`、OpenAPI、API client 与插件版本,不保留旧 SU quote 协议兼容 |
| 材料映射工作量大 | 用户实际推数据后才发现 | P2 内置"映射继承",V2 引入 AI 辅助 |
| 搜索性能不达标 | P3 压测/真实数据上线后发现 | **P1 必做基线**:基础索引(`materials_skus.code` / `name` 等)+ 强制分页(默认 20,上限 100)+ 查询字段白名单(防滥用);**P3 优化**:pg_trgm gin 索引、只读副本、Meilisearch(详 p1-01 / L3 ref §3.3) |
| 与现有 MVP 冲突 | 团队改了 core | 严格 domain 边界,每 plan 收口 |
| Outbox 积压 | 业务量大或 publisher 故障 | 监控 + 多副本 publisher + failed 状态手动 retry |
| IAM 切换遗漏旧调用 | Phase 0 统一 identity 后仍有代码读取旧 admin session | P0-02 全局检索旧鉴权入口并替换为统一 dependency;不保留双写或旧 session 兼容 |

---

## 10. 附录

### 10.1 术语表

| 术语 | 解释 |
|---|---|
| BoM | Bill of Materials,材料/算量清单 |
| SKU | Stock Keeping Unit,最小可售单元 |
| QuoteImport | 一次 SU 推送对应的导入批次(隐式版本) |
| material_tag | SU 模型材质标签,算量员负责映射到 SKU |
| Outbox | 事务性消息出箱模式 |
| superseded | 旧批次被新批次取代后的状态(数据保留) |
| subject_scope | 鉴权范围分类:`platform` / `tenant` / `anonymous` / `consumer`(v3.0 占位,C 端入口 spec 实施) |
| client_id / client_type | 客户端实例 / 客户端形态分类(详 p0-02) |
| permission_version | 权限版本号,bump 后旧 token 失效 |

### 10.2 技术栈与依赖

**后端新增依赖**(`apps/api/pyproject.toml`):
- `openpyxl >= 3.1.5` (Excel 导出)
- `weasyprint >= 63.0` (PDF 生成;系统库依赖详见 p2-04 plan)
- `jinja2 >= 3.1.4` (PDF 模板)
- `python-multipart >= 0.0.12` (文件上传)
- JWT / refresh token 相关库由 p0-02 plan 决定具体选型

**前端依赖**(`admin-web/package.json`):按需引入 vue-virtual-scroller(BoM 大表性能,详 p2-03 plan)。

**WeasyPrint 部署**:p2-04 启动前需在 Docker / 本地启动文档 / CI 三处同步落地系统库(libpango/libcairo/libharfbuzz/中文字体);具体清单与 smoke test 见 p2-04 plan。

**搜索方案**:默认 PG `ILIKE`,性能不达标启用 `pg_trgm`,V2 备选 Meilisearch;具体启用条件与 migration 见 p1-01 plan。

### 10.3 未在本 spec 覆盖的工作(后续 spec)

- 完整 SaaS 平台管理后台(租户套餐/计费/合同/自助开通/平台运营)
- 采购交易域(询价/合同/订单/付款/结算/财务)
- CAD 文件直接解析
- AI 选材助手 / 视觉模型识别户型图
- 微信小程序加供应链功能
- 工程执行管理(进度、变更)
- 移动端 App
- 平台级跨租户会话管理 UI

### 10.4 待创建的 plan 文件清单

> **L3 详细设计参考**:本 spec 外移的 L3 内容(具体 API 规格、表 schema 字段、错误码、退出 checklist、监控指标等)已整理到独立文档 [`2026-06-05-supply-chain-extension-l3-reference.md`](./2026-06-05-supply-chain-extension-l3-reference.md)。plan 启动时按 phase 章节(§2 Phase 0 / §3 Phase 1 / §4 Phase 2 / §5 Phase 3)直接取用素材,plan 内可按实施需要修订。

每个 plan 启动前按 writing-plans 流程产出,放在 `docs/superpowers/plans/`:

**Phase 0**:
- `2026-06-05-p0-01-identity-foundation.md`
- `2026-06-05-p0-02-auth-token-permission.md`
- `2026-06-05-p0-03-supply-auth-ui-shell.md`
- `2026-06-05-p0-04-tenant-role-management-ui.md`(**P1 启动前置**)

**Phase 1**:
- `2026-06-05-p1-01-material-domain.md`
- `2026-06-05-p1-02-material-supply-ui.md`
- (可选)`2026-06-05-p1-ext-01-material-bulk-import.md`
- (可选)`2026-06-05-p1-ext-02-material-image-upload.md`

**Phase 2**:
- `2026-06-05-p2-01-quote-domain-skeleton.md`
- `2026-06-05-p2-02-su-ingestion.md`
- `2026-06-05-p2-03-quote-supply-ui-bom.md`
- `2026-06-05-p2-04-material-mapping-export.md`

**Phase 3**:
- `2026-06-05-p3-01-analytics-events-outbox.md`
- `2026-06-05-p3-02-analytics-dashboard.md`

**每个 plan 必须包含的 L3 内容**(从 [L3 reference](./2026-06-05-supply-chain-extension-l3-reference.md) 对应 phase 章节取材 + plan 内按 TDD 拆 task):
- 该 phase 涉及的具体 API 接口表(URL、请求/响应、错误码、鉴权依赖)
- 该 phase 涉及的表 schema(完整字段、索引、约束)
- 该 phase 的迁移脚本设计
- 该 phase 的退出标准 checklist(可执行)
- 该 phase 的测试计划(unit/integration/smoke)

**L3 reference 章节对应**:
- Phase 0 plans → L3 reference §2(IAM/RBAC)
- Phase 1 plans → L3 reference §3(Material)
- Phase 2 plans → L3 reference §4(Quote)
- Phase 3 plans → L3 reference §5(Analytics)
- 通用基础(基类、错误码集合、技术栈) → L3 reference §1
- OSS 路径、配置项 → L3 reference §6、§7
- plan 阶段决策的未定项 → L3 reference §8

### 10.5 待业务方/owner 提供

- 现有 SU 插件 payload 格式样例(供 p2-02 实施时对齐)
- Excel/PDF 报价模板(p2-04 开始前)
- DP-SCOPE-P1(P1-ext 是否本期落地)由 owner 在 P1 启动前确认
- DP-NORMAL-USER(C 端入口本期默认排除)如需调整请在 spec 修订时确认

### 10.6 待 Phase 0 plan 在启动时定稿

- 旧 `admin_users/admin_sessions` 的清理方式(若表已存在则删除或停止引用;不做兼容桥接)
- 平台级 `permission_version` 字段位置(建议 `identity_users.platform_permission_version`)与批量 bump 实现策略
- 现有其他 domain 的事务约定(是否已有 router 层 commit 或 context manager 约定,与 §4.9 对齐)
- JWT 库具体选型(PyJWT vs python-jose 等)

### 10.6.1 C 端用户身份模型(v3.0 已定最优方案,实施留 C 端入口 spec)

owner 确认了 4 项关键决策,据此本期敲定 C 端身份模型方向,并在 Phase 0 预留占位。

#### 决策定稿

| 决策 | 选择 | 含义 |
|---|---|---|
| **D1 小程序部署模式** | 每租户独立 appid | 每个供应链客户在微信注册自己的小程序,平台帮配置;不同 appid 下的 openid 在微信侧天然独立,自带 tenant 隔离 |
| **D2 单 openid 是否绑多 tenant** | 否(单 tenant) | `consumer_users.tenant_id` NOT NULL;`UniqueConstraint(tenant_id, openid)`;不需要 membership 多对多 |
| **D3 现有 users 表演进** | 不考虑现状,按最优方案设计 | 新建独立 `consumer_users` 表;旧 `users` 表保留为 MVP 渲染业务兼容层,长期废弃(迁移留独立 spec) |
| **D4 Phase 0 是否预留占位** | 是 | `subject_scope` enum 加 `CONSUMER`;`app_clients` seed 加 2 个微信 client;`client_type` 取值扩展;实际 `consumer_users` 表与 API 留 C 端入口 spec 落地 |

#### 最优身份模型(C 端入口 spec 落地)

**新增表**(留给 C 端入口 spec 实施):

| 表名 | scope | 关键字段 | 用途 |
|---|---|---|---|
| `consumer_users` | global | `tenant_id`(FK,非空)、`app_id`、`openid`、`unionid`、`nickname`、`avatar_url`、`phone`、`phone_hash`、`status`、`tier`、`last_login_at`;`UniqueConstraint(tenant_id, openid)` | C 端身份;**单 openid 绑一个 tenant**,跨租户算不同用户;`unionid` 用于跨 appid 识别同人(后台运营) |
| `tenant_app_bindings` | platform | `tenant_id`、`app_type`(`wechat_mini` / `wechat_h5` / `wechat_public_account` / `mobile_ios` / `mobile_android`)、`app_id`(全平台唯一)、`app_secret_encrypted`、`display_name`、`status` | 每租户的小程序/App 配置;由 platform-admin 维护 |
| `consumer_sessions` | global | `consumer_user_id`、`tenant_id`、`app_type`、`session_token_hash`、`issued_at`、`last_seen_at`、`expires_at`(长期,如 30 天)、`revoked_at` | C 端会话;与 `user_sessions` 完全解耦(数据量级、生命周期、字段需求不同) |
| `consumer_audit_events` | global | 类似 `identity_audit_events` 但 `consumer_user_id` 替代 `identity_user_id` | 量级隔离,不混入 IAM audit |

**子 subject_scope 与 client_id**:
- `subject_scope` 三态扩展为四态:`platform` / `tenant` / `consumer` / `anonymous`
- `app_clients` 新增 client_id:`wechat-mini-app` / `wechat-h5`(client_type 分别为 `wechat` / `browser`),未来按需加 `mobile-ios` / `mobile-android`(`client_type='mobile'`)
- `client_type` 取值扩展:`web` / `plugin` / `wechat` / `browser` / `mobile`

**鉴权与 API**(C 端入口 spec):
- 登录:`POST /api/v1/consumer/auth/wx-login`(后端用 wx code 换 openid + 可选解密 phone → upsert consumer_users → 创建 consumer_session → 返回 short-lived session_token)
- 业务 API:`/api/v1/consumer/*` 走 `require_consumer_subject()` 依赖,自动注入 tenant 上下文
- C 端用户**不能**调 `/api/v1/supply/*` 或 `/api/v1/identity/*`,反向同理(IAM 用户不能调 `/api/v1/consumer/*` 业务 API)
- 不需要 IAM 风格的 refresh token 复用检测(C 端安全级别低);session 过期直接重新 wx.login

**权限模型简化**:
- C 端不引入 role + permission;所有 consumer_users 默认能力相同
- 业务能力差异通过 `consumer_users.tier`(`normal` / `vip`)字段控制(预留,本期不实现)
- API 路由代码内嵌权限判断(`/api/v1/consumer/*` 默认只读 + 受限写)

**与 IAM 边界**:
- audit subject 第四态(`consumer`):`identity_user_id=null`,用独立 `consumer_audit_events` 表
- 后台管理 C 端用户:tenant-admin 通过新接口 `/api/v1/identity/tenants/{tid}/consumers`(查列表、封禁等)— 留 C 端入口 spec

#### Phase 0 占位实施(本期必做)

为 C 端入口 spec 启动时减少回头改 IAM 核心,Phase 0 预留:

1. **`SubjectScope` enum 加 `CONSUMER`**(audit_schemas.py;`IdentityAuditService.record` 暂拒绝 consumer scope 写入,留给将来 `ConsumerAuditService`)
2. **`app_clients` seed 加 2 条**:`wechat-mini-app`(client_type=`wechat`)、`wechat-h5`(client_type=`browser`)— 本期不实际使用,但让 client_id 取值集合稳定
3. **`client_type` 取值文档化**:`web` / `plugin` / `wechat` / `browser` / `mobile`(在 spec §2.3 与 L3 ref §2.2 客户端映射表里列全)
4. **不建** `consumer_users` / `tenant_app_bindings` / `consumer_sessions` / `consumer_audit_events` 表(本期没用,空表反而影响 Phase 0 退出验证)

#### 现有 `users` 表的处置

- Phase 0-3:**不动**(继续服务 MVP 渲染、leads、quota 等业务)
- C 端入口 spec 启动时:决定迁移路径(可能用 `consumer_users` 替代 + 历史 `users` 数据迁入,或保留两套各自演进)
- 长期目标:`users` 表退役,所有 C 端身份统一到 `consumer_users`

### 10.6.2 v3.0 简化模型对 Phase 0 plan 的影响

v3.0 角色简化已落实到四份 P0 plan([`p0-01`](../plans/2026-06-05-p0-01-identity-foundation.md) / [`p0-02`](../plans/2026-06-05-p0-02-auth-token-permission.md) / [`p0-03`](../plans/2026-06-05-p0-03-supply-auth-ui-shell.md) / [`p0-04`](../plans/2026-06-05-p0-04-tenant-role-management-ui.md));实施时以这些 plan + L3 ref 为准:

- **p0-01**:
  - `roles` 表加 `tenant_id` nullable 字段 + 约束改为 `UniqueConstraint(coalesce(tenant_id, ''), code)` 或独立约束
  - seed 从 5 个 role 缩减为 2 个(platform-admin + tenant-admin)
  - permission seed 从 12 增到 15(新增 `platform:membership:manage` + `tenant:role:manage` + `tenant:invite`)
  - **C 端占位**(见 §10.6.1):`app_clients` seed 加 2 条(`wechat-mini-app` / `wechat-h5`);`SubjectScope` enum 加 `CONSUMER`(audit service 暂拒绝写入);`client_type` 取值扩展为 `web` / `plugin` / `wechat` / `browser` / `mobile`
- **p0-02**:
  - 新增 `/api/v1/identity/tenants/{tenant_id}/roles` CRUD 接口(仅 tenant-admin / 持有 `tenant:role:manage` 的租户 subject 可访问;平台 subject 只负责 bootstrap / 兜底 membership 操作,不直接维护租户自定义业务 role)
  - 新增 `/api/v1/identity/tenants/{tenant_id}/memberships/{member_id}/roles` 绑定/解绑接口
  - permission_version bump 触发场景加"自定义 role permission 组合变化"+"membership-role 绑定变化"
  - 加防提权检查:租户自建 role 不能绑 `platform:*` 或 `tenant:role:manage` 类的管理 permission
  - **C 端占位**:dependency `require_subject` / `require_permission` 等遇到 `subject_scope='consumer'` 的 token 时返回 `403 WRONG_SCOPE`(防御性拒绝;Phase 0 不签发 consumer token,但 dependency 应防御)
- **p0-03**:
  - SupplyHome 菜单逻辑不变(仍按 permission 显隐),不依赖具体业务 role 名
  - **零权限新成员**:`permissions = []` 时菜单空 + 提示"请联系本租户管理员授予权限"
- **p0-04**(v3.0 新增,P1 启动前置):
  - 新建 `views/tenant-admin/RoleManagement.vue`(本租户 role 列表 + 创建/编辑/删除自建 role + permission 多选 + 防提权前端校验)
  - 新建 `views/tenant-admin/MemberRoles.vue`(本租户成员 + 当前 role + 整体覆盖式重设)
  - 路由 `meta: { permission: 'tenant:role:manage' }` 与 `meta: { permission: 'tenant:member:manage' }`
  - 消费 p0-02 新增的 7 个 role/membership CRUD 接口

### 10.7 文档定位

**本文档是供应链扩展的设计 spec(L1+L2)**。

- 覆盖 4 个 Phase 共 5-9 周工作量
- L3 详细设计按 §10.4 plan 清单单独编写
- 任何 plan 内的设计决策不得违反本 spec;如需违反,先修订 spec 并触发 review
- 本 spec 独立于现有 AI 渲染 MVP plan,不冲突、不替代

---

**文档结束**
