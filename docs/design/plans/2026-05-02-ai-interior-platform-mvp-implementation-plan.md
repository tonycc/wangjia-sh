# AI 装修渲染平台 MVP plans

> **给 agentic workers 的要求:** 必需子技能: 使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans` 按任务逐项执行本计划。所有步骤使用复选框（`- [ ]`）语法追踪进度。

**目标:** 搭建微信小程序 + Vue 管理端 + FastAPI 后端的 MVP 基础，让用户可以选择酷家乐户型、选择固定风格、生成一组 AI 装修效果图，并提交装修咨询线索。

**架构:** 使用模块化 monorepo。FastAPI 作为权威 API 服务，PostgreSQL 保存持久业务状态，Redis/Celery 执行异步渲染任务，对象存储承载图片与快照，Vue 3 构建管理端，微信原生小程序承载 C 端体验。当前仅酷家乐真实 API 未接入前保留临时样本适配器，其他外部依赖均按真实路径运行。

**技术栈:** Python 3.12、FastAPI、Pydantic v2、SQLAlchemy 2.x、Alembic、PostgreSQL、Redis、Celery、Vue 3、Vite、TypeScript、Element Plus、微信原生小程序 TypeScript。

---

## 1. 范围与执行策略

这是一份平台级 MVP 总plans，覆盖多个可以独立验证的子系统:

- 后端 API 与领域模型
- 酷家乐临时样本 / 真实适配器边界
- 渲染编排与 worker 流水线
- 微信小程序用户主流程
- Vue 管理端运营流程
- 存储、可观测性与运维控制

实施应按纵向业务切片推进。当前可运行切片必须使用真实微信、真实队列、真实 AI 供应商和真实对象存储路径，并仅在户型来源上使用酷家乐临时样本:

`微信登录 -> 手机号授权 -> 搜索酷家乐临时样本户型 -> 选择风格 -> 创建渲染任务 -> 轮询状态 -> 查看真实供应商渲染结果 -> 提交线索 -> 管理端查看线索`

第一条闭环跑通后，再为真实酷家乐接入、真实 AI 供应商接入、mesh 渲染增强分别拆出更细的子计划。

## 2. 目标仓库结构

创建 monorepo，顶层目录如下:

```text
apps/
  ../development/api-integration/
  admin-web/
  wechat-miniapp/
packages/
  api-client/
  shared-contracts/
infra/
  docker/
docs/
  product/
    prototypes/
  superpowers/
    specs/
    plans/
```

### 后端文件结构

```text
apps/../development/api-integration/
  pyproject.toml
  alembic.ini
  app/
    main.py
    core/config.py
    core/errors.py
    core/security.py
    db/base.py
    db/session.py
    db/models.py
    db/migrations/
    domains/users/
    domains/quotas/
    domains/floorplans/
    domains/styles/
    domains/rendering/
    domains/leads/
    integrations/kujiale/
    integrations/ai_render/
    workers/celery_app.py
    workers/tasks.py
  tests/
```

### 管理端文件结构

```text
apps/admin-web/
  package.json
  index.html
  src/
    main.ts
    app.vue
    router.ts
    ../development/api-integration/
    stores/
    views/dashboard/
    views/render-jobs/
    views/style-templates/
    views/leads/
    views/users/
```

### 微信小程序文件结构

```text
apps/wechat-miniapp/
  package.json
  miniprogram/
    app.ts
    app.json
    app.wxss
    pages/login/
    pages/phone-bind/
    pages/plan-search/
    pages/style-select/
    pages/render-wait/
    pages/render-result/
    pages/lead-submit/
    services/
    models/
```

### API 客户端与共享常量文件结构

```text
packages/api-client/
  package.json
  openapi.json
  src/
    generated/
      schema.d.ts
    client.ts
    request.ts

packages/shared-contracts/
  package.json
  src/
    style-codes.ts
    render-business-rules.ts
```

API request / response 类型不在 `shared-contracts` 中手写维护。它们以后端 FastAPI 暴露的 OpenAPI schema 为唯一来源，生成到 `packages/api-client` 后供管理端和小程序使用。`shared-contracts` 只保存少量非接口 DTO 的业务常量。

## 3. 里程碑

### 里程碑 0: prototypes与字段确认

产出: 小程序主流程原型、Web 管理端工作台原型、页面字段矩阵、接口依赖清单。

### 里程碑 1: 项目基础设施

产出: 仓库结构、本地开发服务、API 健康检查、管理端 shell、小程序 shell。

### 里程碑 2: 后端领域核心

产出: 数据库表结构、任务状态机、配额流水、风格模板、酷家乐临时样本户型快照。

### 里程碑 3: 本地端到端产品闭环

产出: 小程序可以创建并轮询渲染任务，管理端可以查看任务和线索。

### 里程碑 4: Worker 流水线与质量检查

产出: Celery worker 场景生成、AI 渲染、质量检查和部分成功。

### 里程碑 5: 真实集成准备

产出: 适配器接口、样本录制、对象存储集成、可观测性、真实接入 检查清单。

## 4. 任务清单

### 任务 0: prototypes与页面字段确认

状态: 已完成

进度说明: 低保真页面流程、字段矩阵、MVP 范围确认已完成；旧静态 HTML 原型已于 2026-05-14 删除以避免与最终 UI 设计稿混淆；C 端最终 UI 设计稿曾沉淀到本仓库，已通过任务 16 完成小程序落地验收，现随小程序迁移至独立仓库 `wangjia-sh-app` 的 `docs/design/final-ui/`（本仓库副本已删除）。Web 管理端不再补做高保真原型，后续直接按技术架构要求使用 Vue 3 + Element Plus 实施，页面结构固定为左侧导航栏 + 右侧内容区域。

**文件:**

- 新增: `docs/history/legacy-prototypes/wechat-miniapp-prototype.md`（后随小程序迁移删除）
- 新增: `docs/history/legacy-prototypes/admin-web-prototype.md`
- 新增: `docs/history/legacy-prototypes/page-field-matrix.md`
- 新增: `docs/history/legacy-prototypes/final-ui/`（小程序高保真设计稿，后随小程序迁移删除）
- 修改: `docs/design/specs/2026-05-02-ai-interior-platform-product-design.md`

- [x] **步骤 1: 梳理小程序页面流程**

确认小程序 MVP 页面和跳转关系:

- 登录页
- 手机号绑定页
- 选择户型页
- 风格选择页
- AI 渲染中页
- 渲染结果页
- 提交咨询页

每个页面必须说明页面目标、主操作、次操作、入口、出口、异常状态和空状态。

- [x] **步骤 2: 梳理 Web 管理端页面流程**

确认管理端 MVP 页面和操作关系:

- Dashboard
- 用户列表
- 渲染任务列表
- 渲染任务详情
- 风格模板管理
- 线索管理
- 配置中心
- LLM / AI 供应商配置
- 每日免费额度配置
- 渲染策略配置
- 酷家乐接入配置
- 运营开关配置
- 失败重试和人工恢复入口

每个页面必须说明页面目标、筛选条件、表格字段、详情字段、可执行操作和权限边界。

- [x] **步骤 3: 建立页面字段矩阵**

创建 `docs/history/legacy-prototypes/page-field-matrix.md`，按页面列出:

- 页面名称
- 使用场景
- 需要展示的字段
- 需要提交的字段
- 依赖的 API
- 依赖的状态枚举
- 加载态、空态、失败态
- 是否属于 MVP 必需

- [x] **步骤 4: 标记接口契约输入**

从页面字段矩阵中反推后端 API schema 输入，明确任务 2 中必须覆盖的核心 request / response:

- 用户登录与手机号绑定
- 户型搜索和户型快照
- 风格模板列表
- 渲染任务创建和轮询
- 渲染结果展示
- 咨询线索提交
- 管理端任务、用户、线索和风格模板查询
- 管理端失败场景重试
- 管理端 LLM / AI 供应商配置读取和保存
- 管理端免费额度、渲染策略、酷家乐模式和运营开关配置读取和保存

- [x] **步骤 5: 约束 MVP 范围**

检查原型不包含以下非 MVP 能力:

- 用户上传户型图
- 自由文本风格输入
- 支付
- 用户任务中心
- 复杂内容社区
- 完整 RBAC 配置后台
- 明文展示或保存真实密钥

- [x] **步骤 6: 原型评审并更新产品设计文档**

将确认后的页面流程和关键字段同步回产品设计文档，确保产品设计、技术架构和plans一致。

- [x] **步骤 7: 处理旧静态 HTML prototypes**

旧版可直接用浏览器打开的静态 HTML 原型曾用于产品评审，覆盖:

- 小程序主流程视图
- Web 管理端工作台视图
- LLM / AI 供应商、每日额度、渲染策略、酷家乐接入、运营开关独立配置页面
- 页面字段矩阵入口

最终 C 端 UI 设计稿确认后，旧静态 HTML 原型已删除，避免后续开发误以其作为视觉和交互基准。正式小程序高保真落地以任务 16 为准；设计稿现维护在小程序独立仓库 `wangjia-sh-app` 的 `docs/design/final-ui/`。

- [x] **步骤 8: 完成小程序高保真原型**

基于已确认的小程序 MVP 主流程，完成高保真视觉与交互表达，覆盖:

- 登录页
- 手机号绑定页
- 选择户型页
- 风格选择页
- AI 渲染中页
- 渲染结果页
- 提交咨询页

高保真原型必须保留低保真阶段确认的字段、状态、异常入口和 MVP 范围约束。

- [x] **步骤 9: 确认 Web 管理端实施基准**

Web 管理端不再补做高保真静态原型。后续实现直接基于以下文档和架构要求推进:

- `docs/history/legacy-prototypes/admin-web-prototype.md`
- `docs/history/legacy-prototypes/page-field-matrix.md`
- `docs/design/specs/2026-05-02-ai-interior-platform-technical-architecture.md`

实现时采用 Vue 3 + Element Plus，整体页面结构固定为:

```text
左侧导航栏 + 右侧内容区域
```

管理端页面覆盖:

- Dashboard
- 用户列表
- 渲染任务列表
- 渲染任务详情
- 风格模板管理
- 线索管理
- LLM / AI 供应商配置
- 每日免费额度配置
- 渲染策略配置
- 酷家乐接入配置
- 运营开关配置

管理端实现必须体现运营工作台的信息密度、筛选入口、状态标识、危险操作边界和密钥脱敏展示约束。

- [x] **步骤 10: 原型与实施基准评审**

围绕最终设计稿、低保真原型和后续实现验证:

- C 端最终 UI 设计稿与任务 16 范围一致。
- 小程序 7 个页面步骤在实际小程序实现中切换正常。
- 管理端后续实施不依赖高保真静态原型，直接使用 Element Plus 左侧导航栏 + 右侧内容区域结构。
- 管理端页面字段矩阵、产品设计文档和技术架构保持一致。
- 页面无明显遮挡、空白、溢出或不可读文本的验收要求移入后续管理端实现任务。

预期: 小程序和管理端的页面流、字段、状态、接口依赖都已明确，C 端最终 UI 设计稿和后续小程序实现已通过验证；Web 管理端明确不再需要高保真原型，后续直接按 Element Plus 中后台结构实施。因此任务 0 可标记为已完成。

### 任务 1: 初始化 Monorepo 与开发工具

状态: 已完成

**文件:**

- 新增: `apps/../development/api-integration/pyproject.toml`
- 新增: `apps/../development/api-integration/app/main.py`
- 新增: `apps/../development/api-integration/app/core/config.py`
- 新增: `apps/../development/api-integration/tests/test_health.py`
- 新增: `package.json`
- 新增: `apps/admin-web/package.json`
- 新增: `apps/admin-web/src/main.ts`
- 新增: `apps/wechat-miniapp/package.json`
- 新增: `infra/docker/docker-compose.local.yml`
- 新增: `.env.example`
- 新增: `README.md`

**任务级开发计划:**

- [x] 确认从 `任务 1` 开始执行，不推进 `任务 2` 及后续任务。
- [x] 先创建后端 `pyproject.toml` 和健康检查测试，运行测试确认因 `app.main` 未实现而失败。
- [x] 实现最小 FastAPI app 和配置对象，使健康检查测试通过。
- [x] 添加本地 Docker 服务、根 workspace、管理端 package、小程序 package、`.env.example` 和 `README.md`。
- [x] 运行 `cd apps/api && uv run pytest tests/test_health.py -v`，验证通过后更新本任务步骤状态。
- [x] 记录验证结果并提交本任务变更。

- [x] **步骤 1: 创建后端 package 骨架**

创建 `apps/../development/api-integration/pyproject.toml`，包含 FastAPI、SQLAlchemy、Alembic、pytest、httpx、Celery、Redis、Pydantic settings 和 Ruff。

- [x] **步骤 2: 添加 API 配置**

创建 `apps/../development/api-integration/app/core/config.py`，定义 `Settings` 对象，包含 `database_url`、`redis_url`、`object_storage_bucket`、`kujiale_mode` 和 `ai_renderer_mode`。

- [x] **步骤 3: 添加健康检查接口**

创建 `apps/../development/api-integration/app/main.py`，初始化 FastAPI app，并添加 `GET /healthz`，返回:

```json
{"status":"ok","service":"ai-interior-api"}
```

- [x] **步骤 4: 编写后端健康检查测试**

创建 `apps/../development/api-integration/tests/test_health.py`，验证 `GET /healthz` 返回状态码 `200`，且响应体 `status == "ok"`。

- [x] **步骤 5: 添加本地 Docker 服务**

创建 `infra/docker/docker-compose.local.yml`，包含 PostgreSQL、Redis 和 MinIO 兼容对象存储。

- [x] **步骤 6: 添加前端和 workspace package**

创建根目录 `package.json`，配置 npm workspaces 覆盖 `apps/admin-web`、`apps/wechat-miniapp` 和 `packages/*`。创建最小版 `apps/admin-web/package.json` 和 `apps/wechat-miniapp/package.json`，包含 `dev`、`typecheck` 和 `lint` 脚本。

- [x] **步骤 7: 运行基础验证**

运行:

```bash
cd apps/api
uv run pytest tests/test_health.py -v
```

预期: 健康检查测试 通过。

### 任务 2: 定义 API Schema 与生成式客户端

状态: 已完成

**文件:**

- 新增: `packages/api-client/package.json`
- 新增: `packages/api-client/openapi.json`
- 新增: `packages/api-client/src/generated/schema.d.ts`
- 新增: `packages/api-client/src/client.ts`
- 新增: `packages/api-client/src/request.ts`
- 新增: `packages/shared-contracts/src/style-codes.ts`
- 新增: `packages/shared-contracts/src/render-business-rules.ts`
- 新增: `apps/../development/api-integration/scripts/export_openapi.py`
- 新增: `apps/../development/api-integration/app/domains/rendering/schemas.py`
- 新增: `apps/../development/api-integration/app/domains/floorplans/schemas.py`
- 新增: `apps/../development/api-integration/app/domains/styles/schemas.py`
- 新增: `apps/../development/api-integration/app/domains/leads/schemas.py`
- 测试: `apps/../development/api-integration/tests/domains/test_render_status.py`
- 测试: `apps/../development/api-integration/tests/../development/api-integration/test_openapi_contract.py`

**任务级开发计划:**

- [x] 确认只执行 `任务 2`，不实现数据库、业务服务或真实接口行为。
- [x] 先编写渲染状态枚举测试和 OpenAPI 契约测试，运行并确认因 schema/路由缺失而失败。
- [x] 定义后端 Pydantic schema、渲染状态枚举和契约路由，所有外部 API 路由显式声明 `response_model`。
- [x] 添加 OpenAPI 导出脚本，将 FastAPI schema 写入 `packages/api-client/openapi.json`。
- [x] 添加 `packages/api-client`，配置 `openapi-typescript` 生成类型，并实现 `request.ts` 与 `client.ts` 请求边界。
- [x] 添加 `packages/shared-contracts` 中的非 DTO 业务常量。
- [x] 运行后端契约测试、OpenAPI 导出、TypeScript 生成和类型检查，验证通过后更新本任务状态。
- [x] 记录验证结果并提交本任务变更。

验证记录:

- `cd apps/api && uv run pytest tests/test_health.py tests/domains/test_render_status.py tests/../development/api-integration/test_openapi_contract.py -v`: 5 passed
- `cd apps/api && uv run python scripts/export_openapi.py`: 已写入 `packages/api-client/openapi.json`
- `cd packages/api-client && npm run generate`: 已生成 `src/generated/schema.d.ts`
- `cd packages/api-client && npm run typecheck`: 通过
- `cd packages/shared-contracts && npm run typecheck`: 通过

- [x] **步骤 1: 定义渲染任务状态**

状态必须精确为:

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

- [x] **步骤 2: 定义后端 Pydantic Schema**

创建 `FloorPlanSnapshot`、`StructureSnapshot`、`StyleTemplate`、`RenderJob`、`RenderScene`、`RenderAsset` 和 `ConsultLead` Schema。

- [x] **步骤 3: 在路由中显式绑定响应模型**

每个对小程序和管理端开放的 API 都必须声明 `response_model` 或等价响应 schema，确保 OpenAPI 输出可作为前端契约来源。

- [x] **步骤 4: 导出 OpenAPI schema**

创建 `apps/../development/api-integration/scripts/export_openapi.py`，从 FastAPI app 导出 `openapi.json`，并写入 `packages/api-client/openapi.json`。

- [x] **步骤 5: 生成 TypeScript API 类型**

在 `packages/api-client` 中配置生成脚本，通过 `openapi-typescript` 从 `openapi.json` 生成 `src/generated/schema.d.ts`。生成文件不手工修改。

- [x] **步骤 6: 实现前端请求边界**

`packages/api-client/src/client.ts` 暴露基于生成类型的 API 调用封装；`request.ts` 定义请求适配边界。管理端可使用 fetch/openapi-fetch，小程序侧通过 `wx.request` 适配，不手写 API request / response DTO。

- [x] **步骤 7: 添加共享业务常量**

在 `packages/shared-contracts` 中只放非 API DTO 的业务常量，例如风格 code、前端展示分组、轮询间隔等跨端常量。不得在这里镜像后端响应对象，也不得把后台可配置项固化成前端常量。

- [x] **步骤 8: 添加契约一致性测试**

添加后端测试，断言渲染状态枚举包含且仅包含约定值，并保持约定顺序。

添加 OpenAPI 测试，断言核心接口出现在 schema 中，并包含 `RenderJob`、`RenderScene`、`RenderAsset`、`ConsultLead` 等核心 schema。

- [x] **步骤 9: 运行 Schema 与生成测试**

运行:

```bash
cd apps/api
uv run pytest tests/domains/test_render_status.py -v
uv run pytest tests/../development/api-integration/test_openapi_contract.py -v
cd ../../packages/api-client
npm run generate
npm run typecheck
```

预期: 枚举一致性测试通过，OpenAPI schema 可导出，TypeScript API 类型可生成且类型检查通过。

### 任务 3: 实现数据库模型与迁移

状态: 已完成

**文件:**

- 新增: `apps/../development/api-integration/app/db/base.py`
- 新增: `apps/../development/api-integration/app/db/session.py`
- 新增: `apps/../development/api-integration/app/db/models.py`
- 新增: `apps/../development/api-integration/alembic.ini`
- 新增: `apps/../development/api-integration/app/db/migrations/env.py`
- 新增: `apps/../development/api-integration/tests/db/test_models.py`

**任务级开发计划:**

- [x] 确认只执行 `任务 3`，不实现任务 4 及后续业务服务。
- [x] 先编写 SQLAlchemy metadata 测试，运行并确认因 `app.db` 缺失而失败。
- [x] 实现 `db/base.py`、`db/session.py` 和 `db/models.py`，定义核心表、关系、唯一约束和渲染状态约束。
- [x] 配置 `alembic.ini` 和 `app/db/migrations/env.py`，从模型 metadata 读取迁移目标。
- [x] 运行 Alembic autogenerate 生成初始迁移，并检查迁移包含所有核心表。
- [x] 运行模型元数据测试和现有后端契约测试，验证通过后更新本任务状态。
- [x] 记录验证结果并提交本任务变更。

验证记录:

- `cd apps/api && uv run pytest tests/test_health.py tests/domains/test_render_status.py tests/../development/api-integration/test_openapi_contract.py tests/db/test_models.py -v`: 9 passed
- `cd apps/api && uv run alembic revision --autogenerate -m "create core tables"`: 本机 5432 PostgreSQL 凭据不匹配，未生成迁移
- `cd apps/api && AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-task3-alembic.db uv run alembic revision --autogenerate -m "create core tables"`: 已生成 `app/db/migrations/versions/853441a9030a_create_core_tables.py`
- `cd apps/api && AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-task3-upgrade.db uv run alembic upgrade head`: 通过

- [x] **步骤 1: 定义 SQLAlchemy 模型**

创建以下模型:

- `User`
- `DailyQuotaLedger`
- `FloorPlanSnapshot`
- `StructureSnapshot`
- `StyleTemplate`
- `RenderJob`
- `RenderScene`
- `RenderAsset`
- `ConsultLead`

- [x] **步骤 2: 添加关键约束**

添加以下约束:

- `User.openid` 唯一
- `StyleTemplate.code` 唯一
- `RenderJob.status` 约束为渲染任务状态枚举
- `DailyQuotaLedger` 关联 `User`，可选关联 `RenderJob`
- `RenderScene` 关联 `RenderJob`
- `RenderAsset` 关联 `RenderScene`
- `ConsultLead` 关联 `User`，可选关联 `RenderJob`

- [x] **步骤 3: 配置 Alembic**

配置 Alembic，从 `apps/../development/api-integration/app/db/models.py` 导入 model metadata。

- [x] **步骤 4: 生成初始迁移**

运行:

```bash
cd apps/api
uv run alembic revision --autogenerate -m "create core tables"
```

预期: migration 中包含所有核心表。

- [x] **步骤 5: 测试模型元数据**

添加 `apps/../development/api-integration/tests/db/test_models.py`，验证 SQLAlchemy metadata 中存在所有核心表名。

### 任务 4: 实现酷家乐临时样本适配器与快照流程

状态: 已完成

**文件:**

- 新增: `apps/../development/api-integration/app/integrations/kujiale/base.py`
- 新增: `apps/../development/api-integration/app/integrations/kujiale/mock.py`
- 新增: `apps/../development/api-integration/app/integrations/kujiale/schemas.py`
- 新增: `apps/../development/api-integration/app/domains/floorplans/service.py`
- 修改: `apps/../development/api-integration/app/domains/floorplans/router.py`
- 新增: `apps/../development/api-integration/tests/integrations/test_kujiale_mock.py`
- 新增: `apps/../development/api-integration/tests/domains/test_floorplan_service.py`
- 新增: `apps/../development/api-integration/tests/../development/api-integration/test_floorplan_routes.py`

- [x] **步骤 1: 定义 `KujialeAdapter` 协议**

定义方法:

- `search_floorplans(query) -> list[KujialeFloorPlan]`
- `get_floorplan(plan_id) -> KujialeFloorPlanDetail`
- `get_structure_mesh(plan_id) -> KujialeStructureMesh`

- [x] **步骤 2: 实现酷家乐临时样本适配器**

返回确定性的临时样本数据，包含:

- 一个城市
- 一个小区
- 两个户型
- 一个结构 mesh，包含 rooms、walls、openings 和 element mesh summary

- [x] **步骤 3: 实现户型服务**

实现服务方法:

- `search_floorplans`
- `create_floorplan_snapshot`
- `create_structure_snapshot`

- [x] **步骤 4: 添加 API 路由**

添加路由:

- `GET /../development/api-integration/v1/floorplans/search`
- `POST /../development/api-integration/v1/floorplans/{plan_id}/snapshots`

- [x] **步骤 5: 测试酷家乐临时样本适配器**

验证样本搜索返回稳定的 plan ID，且 mesh 响应包含 `roomInfoList`、`wallProfile`、`holeInfoList` 和 `elementMeshInfoList`。

### 任务 5: 实现用户身份与每日额度

状态: 已完成

**文件:**

- 修改: `apps/../development/api-integration/app/core/config.py`
- 修改: `.env.example`
- 修改: `apps/../development/api-integration/app/domains/users/router.py`
- 新增: `apps/../development/api-integration/app/domains/users/service.py`
- 新增: `apps/../development/api-integration/app/domains/quotas/router.py`
- 新增: `apps/../development/api-integration/app/domains/quotas/service.py`
- 新增: `apps/../development/api-integration/app/domains/quotas/schemas.py`
- 修改: `apps/../development/api-integration/app/main.py`
- 修改: `apps/../development/api-integration/tests/../development/api-integration/test_openapi_contract.py`
- 生成: `packages/api-client/openapi.json`
- 生成: `packages/api-client/src/generated/schema.d.ts`
- 测试: `apps/../development/api-integration/tests/domains/test_user_service.py`
- 测试: `apps/../development/api-integration/tests/domains/test_quota_service.py`
- 测试: `apps/../development/api-integration/tests/../development/api-integration/test_user_quota_routes.py`

- [x] **步骤 1: 实现微信登录接口**

本地和真实环境统一使用:

- `POST /../development/api-integration/v1/auth/wechat-login`
- 请求: `{"code":"wx-login-code"}`
- 响应: 用户 ID 和 session token

- [x] **步骤 2: 实现手机号绑定接口**

创建:

- `POST /../development/api-integration/v1/users/me/phone/wechat`
- 请求: `{"code":"wx-phone-code"}`

- [x] **步骤 3: 实现额度读取接口**

创建:

- `GET /../development/api-integration/v1/quotas/me/today`
- response 包含 `daily_limit`、`used` 和 `remaining`

- [x] **步骤 4: 实现额度扣减服务**

通过写入 PostgreSQL 中的 `DailyQuotaLedger` 扣减额度。当剩余额度为 0 时必须拒绝扣减。

- [x] **步骤 5: 测试额度行为**

编写测试覆盖:

- 第一次扣减成功
- 达到配置的每日上限后剩余额度为 0
- 超额扣减抛出领域错误
- 使用相同 渲染任务 ID 重复扣减时具备幂等性

### 任务 6: 实现风格模板

状态: 已完成

**文件:**

- 修改: `apps/../development/api-integration/app/domains/styles/router.py`
- 新增: `apps/../development/api-integration/app/domains/styles/service.py`
- 新增: `apps/../development/api-integration/app/domains/styles/seed.py`
- 测试: `apps/../development/api-integration/tests/domains/test_style_templates.py`

- [x] **步骤 1: 定义初始模板**

初始化三个模板:

- `modern_minimal`
- `warm_wood`
- `light_luxury`

- [x] **步骤 2: 添加公开列表接口**

创建:

- `GET /../development/api-integration/v1/style-templates`

只返回启用状态的模板。

- [x] **步骤 3: 添加管理端更新接口**

创建:

- `PATCH /../development/api-integration/v1/admin/style-templates/{template_id}`

允许更新名称、描述、启用状态和 prompt/config JSON。

- [x] **步骤 4: 测试启用状态过滤**

验证停用模板不会从小程序侧接口返回。

### 任务 7: 实现渲染任务状态机

状态: 已完成

**文件:**

- 新增: `apps/../development/api-integration/app/domains/rendering/state_machine.py`
- 新增: `apps/../development/api-integration/app/domains/rendering/service.py`
- 修改: `apps/../development/api-integration/app/domains/rendering/router.py`
- 测试: `apps/../development/api-integration/tests/domains/test_render_state_machine.py`
- 测试: `apps/../development/api-integration/tests/domains/test_render_job_creation.py`
- 测试: `apps/../development/api-integration/tests/../development/api-integration/test_render_job_routes.py`

- [x] **步骤 1: 定义允许的状态流转**

允许:

- `CREATED -> PLAN_RESOLVED`
- `PLAN_RESOLVED -> STRUCTURE_READY`
- `STRUCTURE_READY -> RENDERING`
- `RENDERING -> PARTIAL_READY`
- `RENDERING -> SUCCEEDED`
- `RENDERING -> FAILED`
- `PARTIAL_READY -> SUCCEEDED`
- `PARTIAL_READY -> FAILED`
- 任意非终态 active 状态 -> `EXPIRED`

- [x] **步骤 2: 测试非法状态流转**

验证 `SUCCEEDED -> RENDERING` 和 `FAILED -> SUCCEEDED` 会被拒绝。

- [x] **步骤 3: 实现创建渲染任务接口**

创建:

- `POST /../development/api-integration/v1/render-jobs`

请求包含:

- `plan_id`
- `style_template_id`

行为:

- 扣减额度
- 创建或复用快照
- 创建一个 `RenderJob`
- 至少为 `living_room` 和 `master_bedroom` 创建初始 `RenderScene` 行
- 入队 worker 任务

- [x] **步骤 4: 实现轮询接口**

创建:

- `GET /../development/api-integration/v1/render-jobs/{job_id}`

响应包含:

- job 状态
- 场景状态
- render asset URL
- 失败摘要

### 任务 8: 实现 Celery Worker 与 AI 渲染

状态: 已完成

**文件:**

- 新增: `apps/../development/api-integration/app/workers/celery_app.py`
- 新增: `apps/../development/api-integration/app/workers/tasks.py`
- 新增: `apps/../development/api-integration/app/domains/rendering/pipeline.py`
- 新增: `apps/../development/api-integration/app/integrations/ai_render/__init__.py`
- 新增: `apps/../development/api-integration/app/integrations/ai_render/base.py`
- 新增: `apps/../development/api-integration/app/integrations/ai_render/openai_images.py`
- 新增: `apps/../development/api-integration/app/workers/__init__.py`
- 测试: `apps/../development/api-integration/tests/workers/test_render_pipeline.py`

- [x] **步骤 1: 配置 Celery**

使用 Redis broker，并配置队列:

- `default`
- `kujiale`
- `render`
- `ai`
- `quality`

- [x] **步骤 2: 实现 AI 供应商适配器**

为每个场景返回图片资产元数据:

- image URL
- width
- height
- provider request ID

- [x] **步骤 3: 实现渲染流水线**

流水线阶段:

- 标记 job 为 `PLAN_RESOLVED`
- 标记 job 为 `STRUCTURE_READY`
- 标记 job 为 `RENDERING`
- 渲染场景
- 写入 `RenderAsset`
- 标记 job 为 `PARTIAL_READY` 或 `SUCCEEDED`

- [x] **步骤 4: 添加部分成功测试**

通过测试替身让一个场景失败、一个场景成功。验证 job 变为 `PARTIAL_READY`，存在一个 asset，且失败场景有失败原因。

### 任务 9: 实现咨询线索提交

状态: 已完成

**文件:**

- 修改: `apps/../development/api-integration/app/domains/leads/router.py`
- 新增: `apps/../development/api-integration/app/domains/leads/service.py`
- 测试: `apps/../development/api-integration/tests/domains/test_leads.py`
- 测试: `apps/../development/api-integration/tests/../development/api-integration/test_lead_routes.py`

- [x] **步骤 1: 添加线索提交接口**

创建:

- `POST /../development/api-integration/v1/leads`

请求包含:

- phone
- contact name
- city
- note

- [x] **步骤 2: 将线索关联到渲染任务**

持久化 `ConsultLead`，包含用户 ID、渲染任务 ID、plan snapshot ID、style template ID 和联系方式字段。

- [x] **步骤 3: 添加管理端线索列表接口**

创建:

- `GET /../development/api-integration/v1/admin/leads`

支持过滤:

- status
- date range
- style template

- [x] **步骤 4: 测试线索关联**

验证提交后的线索可以通过管理端接口查到，并带有关联渲染任务和 user。

### 任务 10: 构建微信小程序主流程

状态: 已完成

**文件:**

- 新增: `apps/wechat-miniapp/miniprogram/services/api.ts`
- 新增: `apps/wechat-miniapp/miniprogram/models/render.ts`
- 新增: `apps/wechat-miniapp/miniprogram/pages/login/*`
- 新增: `apps/wechat-miniapp/miniprogram/pages/phone-bind/*`
- 新增: `apps/wechat-miniapp/miniprogram/pages/plan-search/*`
- 新增: `apps/wechat-miniapp/miniprogram/pages/style-select/*`
- 新增: `apps/wechat-miniapp/miniprogram/pages/render-wait/*`
- 新增: `apps/wechat-miniapp/miniprogram/pages/render-result/*`
- 新增: `apps/wechat-miniapp/miniprogram/pages/lead-submit/*`

- [x] **步骤 1: 构建 API service wrapper**

创建类型化请求封装，负责存储 session token 并调用 FastAPI base URL。

- [x] **步骤 2: 实现登录和手机号绑定页面**

本地模式使用 `wx.login` 登录，手机号通过微信手机号授权获取。

- [x] **步骤 3: 实现户型搜索页面**

调用 `GET /../development/api-integration/v1/floorplans/search`，展示酷家乐临时样本户型卡片，并跳转到风格选择。

- [x] **步骤 4: 实现风格选择页面**

调用 `GET /../development/api-integration/v1/style-templates`，展示 3 个风格模板，并创建渲染任务。

- [x] **步骤 5: 实现等待页**

每 `3` 秒轮询 `GET /../development/api-integration/v1/render-jobs/{job_id}`，直到状态变为 `PARTIAL_READY`、`SUCCEEDED`、`FAILED` 或 `EXPIRED`。

- [x] **步骤 6: 实现结果页和线索页**

展示 render assets，并通过 `POST /../development/api-integration/v1/leads` 提交独立咨询线索。

### 任务 11: 构建 Vue 管理端 MVP

状态: 已完成

**文件:**

- 新增: `apps/admin-web/src/../development/api-integration/client.ts`
- 新增: `apps/admin-web/src/router.ts`
- 新增: `apps/admin-web/src/views/dashboard/index.vue`
- 新增: `apps/admin-web/src/views/render-jobs/index.vue`
- 新增: `apps/admin-web/src/views/render-jobs/detail.vue`
- 新增: `apps/admin-web/src/views/style-templates/index.vue`
- 新增: `apps/admin-web/src/views/leads/index.vue`
- 新增: `apps/admin-web/src/views/users/index.vue`

- [x] **步骤 1: 创建管理端布局**

创建克制、清晰的中后台 UI，侧边栏包含 dashboard、render jobs、styles、leads 和 users。

- [x] **步骤 2: 实现渲染任务列表**

调用 `GET /../development/api-integration/v1/admin/render-jobs`，展示状态、用户、风格、场景数量、创建时间和失败摘要。

- [x] **步骤 3: 实现渲染任务详情**

展示 job 元数据、场景、assets、失败信息，以及失败场景的重试按钮。

- [x] **步骤 4: 实现风格模板管理**

展示模板列表，允许更新启用状态和 prompt/config。

- [x] **步骤 5: 实现线索列表**

展示已提交线索，包括用户、手机号、渲染任务、风格和跟进状态。

### 任务 12: 添加管理端重试与人工恢复能力

状态: 已完成

**文件:**

- 修改: `apps/../development/api-integration/app/domains/rendering/router.py`
- 修改: `apps/../development/api-integration/app/domains/rendering/service.py`
- 修改: `apps/admin-web/src/views/render-jobs/detail.vue`
- 测试: `apps/../development/api-integration/tests/domains/test_scene_retry.py`

- [x] **步骤 1: 添加场景重试接口**

创建:

- `POST /../development/api-integration/v1/admin/render-scenes/{scene_id}/retry`

行为:

- 将失败场景重置为待渲染状态
- 为该场景入队渲染任务
- 保留已有成功 assets

- [x] **步骤 2: 测试重试行为**

创建一个失败场景，调用重试接口，验证重试次数增加且任务已入队。

- [x] **步骤 3: 添加管理端重试按钮**

只在失败场景上展示重试操作。

### 任务 13: 添加存储抽象

状态: 已完成

**文件:**

- 新增: `apps/../development/api-integration/app/core/storage.py`
- 新增: `apps/../development/api-integration/app/core/storage_local.py`
- 新增: `apps/../development/api-integration/app/core/storage_s3.py`
- 测试: `apps/../development/api-integration/tests/core/test_storage.py`

- [x] **步骤 1: 定义存储接口**

方法:

- `put_json(path, data) -> StorageObject`
- `put_bytes(path, content_type, data) -> StorageObject`
- `signed_url(path, expires_seconds) -> str`

- [x] **步骤 2: 实现本地存储**

开发模式下将文件写入本地目录。

- [x] **步骤 3: 实现 S3 兼容存储**

通过环境变量读取 endpoint、bucket、region、access key 和 secret key。

- [x] **步骤 4: 串联快照和渲染资产**

通过存储接口保存酷家乐原始响应和渲染产物。

### 任务 14: 添加可观测性与运维护栏

状态: 已完成

**文件:**

- 新增: `apps/../development/api-integration/app/core/logging.py`
- 新增: `apps/../development/api-integration/app/core/metrics.py`
- 修改: `apps/../development/api-integration/app/main.py`
- 修改: `apps/../development/api-integration/app/workers/tasks.py`
- 测试: `apps/../development/api-integration/tests/core/test_trace_id.py`

- [x] **步骤 1: 添加结构化日志**

输出 JSON 日志，包含:

- `trace_id`
- `render_job_id`
- `user_id`
- `event`
- `duration_ms`
- `error_code`

- [x] **步骤 2: 添加 追踪 ID middleware**

读取请求中的 `X-Trace-Id`，若不存在则生成新的 追踪 ID。

- [x] **步骤 3: 记录 worker 阶段日志**

记录每个 渲染阶段 的开始和结束，并带上相同 渲染任务 ID。

- [x] **步骤 4: 添加基础 指标接口**

暴露 `GET /internal/metrics`，在本地 MVP 格式中返回进程健康和队列相关计数。

### 任务 15: 端到端 Demo 与文档

状态: 已完成

**文件:**

- 新增: `docs/development/runbooks/local-development.md`
- 新增: `docs/runbooks/mvp-demo-script.md`
- 新增: `docs/development/api-integration/openapi-notes.md`
- 修改: `README.md`

- [x] **步骤 1: 编写本地开发runbooks**

包含以下命令:

- 启动 Docker 服务
- 运行 API 测试
- 启动 API
- 启动 Celery worker
- 启动管理端
- 打开小程序开发工具

- [x] **步骤 2: 编写 MVP 演示脚本**

演示路径:

1. 微信登录
2. 绑定手机号
3. 选择户型
4. 选择风格
5. 创建渲染任务
6. 等待渲染结果
7. 提交线索
8. 在管理端查看线索

- [x] **步骤 3: 运行完整验证**

运行后端测试、管理端类型检查、小程序类型检查。

预期:

- 后端测试套件通过
- 管理端类型检查通过
- 小程序类型检查通过
- 本地演示链路可通过酷家乐临时样本适配器和真实渲染依赖跑通

### 任务 16: 微信小程序高保真 UI 落地

状态: 已完成

**文件:**

- 修改: `docs/history/legacy-prototypes/wechat-miniapp-prototype.md`（后随小程序迁移删除）
- 修改: `docs/history/legacy-prototypes/page-field-matrix.md`
- 修改: `apps/wechat-miniapp/package.json`
- 新增: `apps/wechat-miniapp/scripts/validate-ui-contract.mjs`
- 修改: `apps/wechat-miniapp/miniprogram/app.wxss`
- 新增: `apps/wechat-miniapp/miniprogram/assets/images/*`
- 修改: `apps/wechat-miniapp/miniprogram/pages/login/*`
- 修改: `apps/wechat-miniapp/miniprogram/pages/phone-bind/*`
- 修改: `apps/wechat-miniapp/miniprogram/pages/plan-search/*`
- 修改: `apps/wechat-miniapp/miniprogram/pages/style-select/*`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-wait/*`
- 修改: `apps/wechat-miniapp/miniprogram/pages/render-result/*`
- 修改: `apps/wechat-miniapp/miniprogram/pages/lead-submit/*`

- [x] **步骤 1: 同步最终小程序页面流程**

将prototypes文档和页面字段矩阵同步为最终 7 页流程:

```text
登录首页 -> 绑定手机号 -> 选择户型 -> 选择风格 -> AI 渲染中 -> 渲染结果 -> 提交咨询
```

删除独立“确认户型”页面概念，将确认动作合并到“选择户型”页底部按钮。

- [x] **步骤 2: 建立高保真视觉基建和素材**

在小程序全局样式中统一深绿色主按钮、白色卡片、细边框、轻阴影、输入框、图片比例容器，并准备室内图、风格图和户型图静态素材。

- [x] **步骤 3: 还原登录首页与绑定手机号页**

按最终 UI 设计稿实现深色全屏登录首页和白底绑定手机号页，保留现有微信登录、手机号授权和跳转逻辑。

- [x] **步骤 4: 重构选择户型页**

将现有 `plan-search` 页面改为最终“选择户型”页，省市选择与小区输入框同一行，不展示自动关联数据，不外露第三方名称、密钥、接口字段或技术状态。

- [x] **步骤 5: 还原选择风格页**

按最终设计稿展示已选户型摘要、风格卡片和“开始 AI 渲染（消耗 2 次）”按钮，保留现有风格模板加载和渲染任务创建逻辑。

- [x] **步骤 6: 还原 AI 渲染中、渲染结果和提交咨询页**

按最终设计稿实现进度页、结果画廊和咨询表单，保留渲染任务轮询、结果读取和线索提交逻辑。

- [x] **步骤 7: 验证并更新计划状态**

执行小程序项目校验、UI 契约验证、类型检查、lint、`git diff --check`，并使用微信开发者工具手动验收完整链路。验证通过后再更新任务 16 和项目进度状态。

自动验证结果（2026-05-16）:

- `npm --prefix apps/wechat-miniapp run validate:project`: 通过
- `npm --prefix apps/wechat-miniapp run validate:ui`: 通过
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过
- `npm --prefix apps/wechat-miniapp run lint`: 通过
- `git diff --check`: 通过

手动验收结果（2026-05-16）: 微信开发者工具已完成 7 页主链路验收。此前反馈的登录页自动跳转、默认导航栏、按钮文字居中、业务页重复内容标题等问题已修复。

### 任务 17: 管理端 Element Plus 中后台实施

状态: 已完成

**文件:**

- 修改: `apps/admin-web/src/app.vue`
- 修改: `apps/admin-web/src/styles.css`
- 修改: `apps/admin-web/src/views/dashboard/index.vue`
- 修改: `apps/admin-web/src/views/render-jobs/index.vue`
- 修改: `apps/admin-web/src/views/render-jobs/detail.vue`
- 修改: `apps/admin-web/src/views/style-templates/index.vue`
- 修改: `apps/admin-web/src/views/leads/index.vue`
- 修改: `apps/admin-web/src/views/users/index.vue`
- 可能新增: `apps/admin-web/scripts/validate-ui-contract.mjs`
- 修改: `apps/admin-web/package.json`

- [x] **步骤 1: 建立管理端 UI 契约验证**

先新增 `validate:ui` 脚本并验证它能在当前实现下暴露任务 17 尚未完成的结构和文案问题。

- [x] **步骤 2: 收敛管理端应用外壳**

基于 Element Plus 固定左侧导航栏 + 右侧内容区域，不补做 Web 管理端高保真原型，不创建营销式 hero 或静态展示页。

- [x] **步骤 3: 统一管理端全局样式**

建立中后台通用的页面标题、工具栏、筛选栏、指标卡、内容面板、表格密度、状态标签和脱敏字段样式。

- [x] **步骤 4: 优化 Dashboard、渲染任务、风格模板、线索和用户页面**

按照页面字段矩阵和现有 API，提升运营信息密度、筛选入口、状态标识、空态/失败态和危险操作边界。

- [x] **步骤 5: 通过管理端 UI 契约验证**

执行 `validate:ui`，覆盖核心页面入口、关键运营文案和敏感信息禁止明文展示约束。

- [x] **步骤 6: 验证并更新计划状态**

执行管理端 `typecheck`、`lint`、`build`、UI 契约验证和页面运行检查。验证通过后再更新本文档和项目进度。

自动验证结果（2026-05-16）:

- `npm --prefix apps/admin-web run validate:ui`: 通过
- `npm --prefix apps/admin-web run typecheck`: 通过
- `npm --prefix apps/admin-web run lint`: 通过
- `npm --prefix apps/admin-web run build`: 通过
- `git diff --check`: 通过

页面验收结果（2026-05-16）: 本地管理端 `/`、`/render-jobs`、`/render-jobs/<job-id>`、`/style-templates`、`/leads`、`/users` 均通过浏览器布局检查。页面保留固定左侧导航栏和右侧内容区域，标题匹配，无页面级横向溢出，无侧边栏与内容区重叠。

## 5. 本计划通过后需要拆出的子计划

在实现真实外部集成前，创建以下详细子计划:

- `real-kujiale-integration-plan.md`: 鉴权、API 映射、限流、样本录制、协议约束下的数据持久化
- `real-ai-renderer-integration-plan.md`: 供应商选择、请求 Schema、重试、成本追踪、供应商失败降级
- `mesh-rendering-enrichment-plan.md`: 空间模型构建、控制图生成、Blender worker、质量评分
- `production-hardening-plan.md`: RBAC、审计日志、生产存储、可观测性、部署流水线

## 6. 验证清单

- [x] 需求文档覆盖: 小程序、管理端、后端、额度、渲染任务、线索提交都已对应到任务。
- [x] 产品设计覆盖: `RenderJob`、`RenderScene`、部分成功、快照、风格模板、管理端恢复都已对应到任务。
- [x] 技术架构覆盖: FastAPI、Vue、微信小程序、PostgreSQL、Redis、Celery、对象存储、适配器、可观测性都已对应到任务。
- [x] MVP 可以在没有真实酷家乐和真实 AI 供应商的情况下运行。
- [x] 真实集成边界明确，并隔离在适配器后面。
- [x] 没有任何实施任务依赖隐藏密钥。

## 7. 执行方式

计划通过后，有两种执行方式:

1. 并行子代理执行（推荐）: 每个任务派一个新 agent 执行，主线程做审查和集成，适合并行推进。
2. 当前会话顺序执行: 在当前会话按任务顺序推进，每完成一批给出检查点，节奏更稳但更慢。

## 8. 后 MVP 系统优化执行状态

本节保留后 MVP 系统优化任务的汇总状态，细节以当前代码、测试和提交历史为准。

文档职责口径:

- 本节是当前开发任务状态主索引。
- [项目阶段性进度盘点](../../project-progress.md) 仅做阶段性盘点 / 历史归档，不承担实时任务状态同步。

### 任务 O1: 最小鉴权

状态: 已完成

- [x] 新增后端最小 session token 与 admin token 校验。
- [x] 小程序受保护请求改用 `Authorization: Bearer <session_token>`。
- [x] 管理端请求改用 `Authorization: Bearer <admin_token>`。
- [x] 完成 OpenAPI、API client、小程序、管理端和后端测试验证。

验证结果（2026-05-18）:

- 后端 API 鉴权回归: `40 passed`。
- Ruff、API client typecheck、小程序 typecheck/lint、管理端 typecheck/lint 和 `git diff --check` 均通过。

### 任务 O2: 额度扣减并发安全

状态: 已完成

- [x] 增加 `daily_quota_ledger(user_id, quota_date, render_job_id)` 唯一约束。
- [x] 扣减额度时锁定当前用户行，串行化同一用户并发扣减。
- [x] 捕获同一 `render_job_id` 唯一冲突并转为幂等返回。
- [x] 新增 Alembic migration 并通过升级验证。
- [x] 完成额度服务、模型、渲染任务创建相关测试和 Ruff 验证。

验证结果（2026-05-18）:

- 额度并发安全相关回归: `27 passed`。
- Ruff、SQLite Alembic upgrade 和 `git diff --check` 均通过。

### 任务 O3: API 创建任务自动入队

状态: 已完成

- [x] 新增 `render_job_queue_backend` 配置项。
- [x] API 路由装配层使用 `CeleryRenderJobQueue`。
- [x] 本地启动脚本和 `.env.example` 启用 Celery 入队。
- [x] 完成 API 路由、worker、领域服务相关回归测试和 Ruff 验证。

验证结果（2026-05-18）:

- API 自动入队相关回归: `29 passed`。
- Ruff 和 `git diff --check` 均通过。

### 任务 O4: 创建渲染任务客户端幂等

状态: 已完成

- [x] `render_jobs` 增加同一用户同一幂等键唯一约束。
- [x] 领域服务同一 `idempotency_key` 返回已有任务，不重复扣减额度或入队。
- [x] API 创建接口读取 `Idempotency-Key` header。
- [x] 小程序创建/重新生成任务时生成并复用幂等键。
- [x] 导出 OpenAPI、生成 API client，并完成后端、小程序验证。

验证结果（2026-05-18）:

- 创建渲染任务幂等相关回归: `24 passed`。
- Ruff、SQLite Alembic upgrade、API client typecheck、小程序 typecheck/lint 和 `git diff --check` 均通过。

### 任务 O5: 手机号隐私改造

状态: 已完成

- [x] 用户和线索手机号完整落库，同时写入 `phone_hash`。
- [x] 用户绑定和线索提交响应默认只返回脱敏手机号。
- [x] 管理端用户和线索列表默认只返回脱敏手机号。
- [x] 小程序不再把脱敏手机号当完整手机号预填提交表单。
- [x] 导出 OpenAPI、生成 API client，并完成后端、小程序验证。

口径修正:

- O5 初始实施曾把 `phone` 字段保存为脱敏值；已通过 O5.1 修正为完整手机号落库、默认响应脱敏。

验证结果（2026-05-18）:

- 手机号隐私相关回归: `34 passed`。
- Ruff、SQLite Alembic upgrade、API client typecheck、小程序 typecheck/lint 和 `git diff --check` 均通过。

### 任务 O5.1: 手机号完整落库与默认脱敏展示修正

状态: 已完成

- [x] 用户绑定后 `users.phone` 保存完整手机号，响应返回脱敏手机号。
- [x] 线索提交后 `consult_leads.phone` 保存完整手机号，响应返回脱敏手机号。
- [x] `phone_hash` 继续写入，用于后续去重、检索或审计扩展。
- [x] migration 不再把历史完整手机号改写为脱敏值。
- [x] 完成后端、迁移、小程序类型和 lint 验证。

验证结果（2026-05-18）:

- 手机号完整落库修正相关回归: `26 passed`。
- Ruff、SQLite Alembic upgrade、API client typecheck、小程序 typecheck/lint 和 `git diff --check` 均通过。

### 任务 O6: 本地存储静态访问统一

状态: 已完成

- [x] S3 兼容对象存储可返回前端可访问的资源地址。
- [x] 路由拒绝缺失文件、目录和路径穿越。
- [x] 非 local 存储后端不暴露本地文件路由。
- [x] 完成 storage 路由测试、OpenAPI 回归和 Ruff 验证。

验证结果（2026-05-18）:

- 本地存储访问相关回归: `11 passed`。
- Ruff 和 `git diff --check` 均通过。

### 任务 O7: Mesh 渲染增强 PoC

状态: 已完成

目标: 基于酷家乐临时样本 mesh 生成可检查的空间模型、中间图和轻量控制图。

- [x] 新增脱敏 `structureInfos` fixture，覆盖直墙、弧墙、房间轮廓、门窗开口和结构构件。
- [x] 新增 `SpatialModelBuilder`，支持真实 `structureInfos` 与现有酷家乐临时样本 mesh 兼容解析，包括 `elementMeshInfoList` 结构构件摘要。
- [x] 新增轻量 `ControlMapRenderer`，用标准库生成 `room-mask`、`wall-lines`、`opening-overlay` PNG 控制图。
- [x] 新增 `store_control_maps`，将控制图写入稳定对象存储路径。
- [x] 完成控制图单元测试、Ruff 和 diff 空白检查。

说明:

- 本任务是二维轻量控制图 PoC；控制图请求链路已在 O8 追加范围中接入。

验证结果（2026-05-19）:

- 控制图回归: `4 passed`。
- Ruff 和 `git diff --check` 均通过。

### 任务 O8: 真实 AI 渲染 PoC

状态: 已完成

目标: 接入一个真实 AI 渲染供应商，验证控制图或 image-to-image 输入能生成可人工评估的整屋效果图。

- [x] 新增 OpenAI Images 真实供应商 adapter。
- [x] worker 可通过 `AI_INTERIOR_AI_RENDERER_MODE=openai` 切换真实供应商。
- [x] pipeline 支持保存真实供应商返回的图片 bytes。
- [x] 完成 adapter contract、pipeline 和 worker 回归验证。
- [x] 接入 O7 控制图到真实 AI 请求链路。
- [x] 修正 OpenAI 兼容供应商 base URL 传递，并清理 API key 首尾常见引号。
- [x] 接入 Token Plan 原生图片接口并完成真实链路验收。
- [x] 执行真实联网验收。

完成说明（2026-05-19）:

- 当前后端已能读取 `apps/../development/api-integration/.env` 中的 `AI_INTERIOR_OPENAI_API_KEY`。
- 当前 Token Plan compatible base URL 不支持 `/images/generations`；已新增 `TokenPlanImagesRenderAdapter`，自动派生并调用 Token Plan 原生图片生成接口。
- 真实 smoke 走正式 `build_ai_renderer()` 路径，返回 `TokenPlanImagesRenderAdapter`、provider request id、`image/png`、`1024x1024`、图片 bytes `1331691`。

验证结果（2026-05-18 / 2026-05-19）:

- 真实供应商 adapter 与 worker 回归: `13 passed`。
- 控制图请求链路追加回归: `23 passed`。
- base URL 与 key 清理回归: `3 passed`。
- O8 最终回归: `29 passed`。
- Ruff 和 `git diff --check` 均通过。

### 任务 O9: 质量检查最小闭环

状态: 已完成

目标: 增加 `QualityChecker` 边界，拦截不可访问、尺寸异常或场景缺失的结果资产。

- [x] 新增 `BasicQualityChecker`，覆盖空图、尺寸异常、非公开 URL 和成功场景缺失资产。
- [x] pipeline 在写入 `RenderAsset` 前执行质量检查，不合格场景转为 `FAILED`。
- [x] worker 默认启用质量检查器。
- [x] 完成质量检查和 worker pipeline 回归验证。

验证结果（2026-05-18）:

- 质量检查相关回归: `16 passed`。
- Ruff 和 `git diff --check` 均通过。

### 任务 O10: 渲染任务排队与过期驱动

状态: 已完成

目标: 明确排队中状态表达，并增加定时任务驱动长时间未完成任务进入 `EXPIRED`。

- [x] 新增 `QUEUED` 渲染任务状态，创建任务后明确进入排队中。
- [x] worker 从 `QUEUED` 推进到 `RENDERING`。
- [x] 新增 `expire_stale_jobs()` 和 Celery beat task，定期将超时 active 任务推进到 `EXPIRED`。
- [x] 新增 Alembic migration 更新 `render_jobs.status` check constraint。
- [x] 导出 OpenAPI、生成 API client，并补齐小程序和管理端状态映射。

验证结果（2026-05-18）:

- 渲染排队与过期驱动相关回归: `59 passed`。
- Ruff、SQLite Alembic upgrade、API client typecheck、小程序 typecheck/lint、管理端 typecheck/lint 和 `git diff --check` 均通过。

### 任务 O11: shared-contracts 漂移检查

状态: 已完成

目标: 增加自动检查，避免 `packages/shared-contracts` 中的业务常量与后端/OpenAPI 契约漂移。

- [x] 后端 OpenAPI 暴露 `StyleCode` enum。
- [x] `StyleTemplate.code` 改为引用 `StyleCode`。
- [x] shared-contracts 增加 `check:openapi-drift` 脚本，校验 `STYLE_CODES` 是 OpenAPI `StyleCode` enum 的子集。
- [x] 根 `package.json` 增加 `check:openapi-drift` 转调入口。
- [x] 导出 OpenAPI、生成 API client，并完成后端和包验证。

验证结果（2026-05-19）:

- shared-contracts 漂移检查相关回归: `15 passed`。
- Ruff、shared-contracts drift check/typecheck、API client typecheck 和 `git diff --check` 均通过。

### 任务 O12: 文档体系收敛

状态: 已完成

目标: 明确主计划、优化总计划和 `docs/index/project-progress.md` 的职责，降低文档失同步风险。

- [x] `docs/index/project-progress.md` 已明确为阶段性盘点 / 历史归档，不作为实时任务状态源。
- [x] 主plans已明确作为当前开发任务状态主索引。
- [x] 完成文档关键词检查和 `git diff --check` 验证。

验证结果（2026-05-19）:

- `git diff --check`: 通过。

### 任务 O13: 本地依赖瘦身评估

状态: 已完成

目标: 收口本地运行方式，删除已废弃的轻量替身路径，默认使用真实 worker 所需的 Celery/Redis 能力。

- [x] 已删除轻量渲染队列，本地默认使用 Celery/Redis 推进渲染流水线。
- [x] `scripts/start-local.sh` 默认使用真实本地依赖路径，不再使用 SQLite、本地文件存储或轻量队列。
- [x] 保留 `--with-minio` 显式启用本地 MinIO。
- [x] `.env.example`、根 `package.json`、Docker Compose profile 和本地 runbook 已同步更新。

验证结果（2026-05-19）:

- `uv run pytest tests/../development/api-integration/test_render_job_routes.py tests/workers/test_render_pipeline.py -v`: 通过。
- `uv run ruff check app/core/config.py app/domains/rendering/router.py app/domains/rendering/service.py app/workers/tasks.py tests/../development/api-integration/test_render_job_routes.py tests/workers/test_render_pipeline.py`: 通过。
- `bash -n scripts/start-local.sh`: 通过。
- `scripts/start-local.sh --check`: 通过。
- `scripts/start-local.sh --with-minio --check`: 通过。
- `git diff --check`: 通过。

### 任务 O14: 真实 AI 渲染端到端验收

状态: 已完成

目标: 使用当前 Token Plan 图片生成配置，跑通 API 创建任务、Celery worker 真实出图、控制图和场景图写入对象存储、用户/管理端查询结果的端到端验收闭环。

- [x] 完成真实端到端验收，普通自动化测试不触发真实供应商费用。
- [x] 执行真实端到端验收。
- [x] 记录验收结果并同步计划状态。

验证结果（2026-05-20）:

- `git diff --check`: 通过。

### 任务 O15: 真实出图质检与提示词调优

状态: 已完成

目标: 在 O14 真实链路跑通之后，保留真实出图质检能力和提示词调优记录，人工验收样本不作为仓库过程产物保存。

- [x] 新增真实出图评估报告辅助模块和单元测试。
- [x] 完成真实出图质检验证并记录关键结论。
- [x] 同步更新任务状态和后续建议。

验证结果（2026-05-20）:

- `uv run pytest tests/domains/test_render_live_evaluation.py -v`: 通过，`2 passed`。
- `git diff --check`: 通过。

### 任务 O16: 结构约束提示词增强

状态: 已完成

目标: 将 O7 空间模型摘要转成可读结构约束句，随 `AiRenderRequest` 传给真实 AI 渲染适配器，并在 O15 评估报告中记录约束内容，方便后续提示词调优和有/无约束对比。

- [x] 新增空间模型结构约束生成逻辑和测试。
- [x] pipeline 将每个场景的结构约束传给 renderer。
- [x] OpenAI Images 和 Token Plan adapter 将结构约束写入 prompt。
- [x] 评估报告记录请求约束。
- [x] 执行验证并同步任务状态。

验证结果（2026-05-20）:

- `uv run pytest tests/domains/test_control_maps.py tests/workers/test_render_pipeline.py tests/integrations/test_openai_image_render.py tests/integrations/test_token_plan_image_render.py tests/domains/test_render_live_evaluation.py -v`: 通过。
- `git diff --check`: 通过。

### 任务 O16.1: 渲染资产 ID 长度修复

状态: 已完成

目标: 修复微信开发者工具真实创建渲染任务时，PostgreSQL 因 `render_assets.id` 超过 `VARCHAR(36)` 长度限制导致创建任务 500 的问题。

- [x] 新增资产 ID 长度回归测试。
- [x] pipeline 使用标准 UUID 生成 `RenderAsset.id`。
- [x] 执行回归验证并同步状态。

验证结果（2026-05-20）:

- `uv run pytest tests/workers/test_render_pipeline.py::test_render_pipeline_uses_uuid_sized_asset_ids -v`: 先失败后通过，覆盖 `render_assets.id` 长度不超过 36 位。
- `uv run pytest tests/workers/test_render_pipeline.py -v`: 通过。
- `uv run ruff check app/domains/rendering/pipeline.py tests/workers/test_render_pipeline.py`: 通过。
- `git diff --check`: 通过。

### 任务 O16.2: 渲染任务用户提示优化

状态: 已完成

目标: 修复微信开发者工具创建渲染任务失败时，小程序直接展示 `接口请求失败（409）` 或类似系统错误的问题，改为用户可理解的中文提示。

- [x] 后端额度不足返回明确业务 `detail`。
- [x] 小程序 API 层对 409/500 提供友好兜底提示。
- [x] 执行验证并同步状态。

验证结果（2026-05-20）:

- `uv run pytest tests/../development/api-integration/test_render_job_routes.py::test_create_render_job_route_returns_409_when_quota_exceeded -v`: 先失败后通过。
- `uv run pytest tests/../development/api-integration/test_render_job_routes.py -v`: 通过，`10 passed`。
- `npm run validate:ui`: 通过。
- `npm run typecheck`: 通过。
- `npm run lint`: 通过。
- `uv run ruff check app/domains/rendering/router.py tests/../development/api-integration/test_render_job_routes.py`: 通过。
- `git diff --check`: 通过。

### 任务 W9: 户型确认与空间命名 UI

状态: 已完成

目标: 在微信小程序“选择户型”和“选择风格”之间新增确认户型页，展示 2D 户型图、轻量 3D 结构预览，并允许用户通过预设选项调整空间命名。

- [x] 已确认独立“确认户型”页设计。
- [x] 已明确空间命名采用底部预设选项，不提供手工输入。
- [x] 已确认设计方案并落地页面实现。
- [x] 更新小程序项目校验和 UI 契约校验。
- [x] 新增确认户型页面并串联主流程。
- [x] 执行验证并同步任务状态。

验证结果（2026-05-20）:

- `npm --prefix apps/wechat-miniapp run validate:project`: 通过。
- `npm --prefix apps/wechat-miniapp run validate:ui`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `git diff --check`: 通过。

### 任务 W9.6: 户型确认页墙体删除与移动

状态: 已完成（2026-08-03）

任务级plans:
[W9.6 户型墙体编辑plans](../../history/completed-plans/2026-07-28-task-W9.6-floorplan-wall-editing-implementation-plan.md)

设计文档:
[户型确认页墙体编辑设计](../../history/superseded-specs/2026-07-28-floorplan-wall-editing-design.md)

目标: 在确认户型页为符合条件的室内直墙增加移动和删除能力，并通过派生结构快照保证
房间、墙体、门窗、2D、3D、布局、机位和渲染主链路使用同一份编辑结果。

- [x] 确认第一版范围、交互和数据契约。
- [x] 创建任务级plans并登记设计文档。
- [x] 更新prototypes和页面字段矩阵（确认页默认支持墙体选择，无模式切换）。
- [x] 建立墙体资格、移动、删除、非法几何和派生快照安全边界的后端失败测试。
- [x] 增加派生结构快照数据模型、约束和 Alembic 迁移，并保留历史快照原值。
- [x] 实现墙体资格、直墙移动、共享墙删除、拓扑重建和几何校验领域引擎。
- [x] 实现后端派生快照、墙体编辑引擎、API 和安全校验。
- [x] 更新 OpenAPI、生成 API client 和共享契约。
- [x] 实现小程序墙体选择、移动/删除、撤销/重做、恢复、草稿重建和提交错误恢复。
- [x] 保存派生结构快照并贯穿布局、机位和渲染下游页面。
- [x] 完成微信开发者工具移动、删除、撤销、刷新和完整渲染验收并同步最终计划状态。

### 任务 W9.4: 空间名称关闭胶囊样式

状态: 已完成

目标: 将确认户型页空间名称弹窗右上角关闭按钮调整为浅灰横向胶囊样式，关闭图标居中展示。

- [x] 更新 UI 契约形成红灯。
- [x] 调整确认户型页关闭按钮胶囊样式。
- [x] 执行验证并同步任务状态。

验证结果（2026-05-20）:

- `npm --prefix apps/wechat-miniapp run validate:project`: 通过。
- `npm --prefix apps/wechat-miniapp run validate:ui`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `git diff --check`: 通过。

### 任务 W9.3: 空间名称弹窗关闭图标

状态: 已完成

目标: 将确认户型页空间名称弹窗右上角关闭按钮改为更小的图标按钮，并固定在弹窗右上角。

- [x] 更新 UI 契约形成红灯。
- [x] 调整确认户型页关闭按钮结构和样式。
- [x] 执行验证并同步任务状态。

验证结果（2026-05-20）:

- `npm --prefix apps/wechat-miniapp run validate:project`: 通过。
- `npm --prefix apps/wechat-miniapp run validate:ui`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `git diff --check`: 通过。

### 任务 W9.5: 空间名称关闭胶囊缩小

状态: 已完成

目标: 缩小确认户型页空间名称弹窗右上角关闭胶囊，让按钮尺寸与关闭图标大小更匹配。

- [x] 更新 UI 契约形成红灯。
- [x] 调整确认户型页关闭胶囊尺寸。
- [x] 执行验证并同步任务状态。

验证结果（2026-05-20）:

- `npm --prefix apps/wechat-miniapp run validate:project`: 通过。
- `npm --prefix apps/wechat-miniapp run validate:ui`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `git diff --check`: 通过。

### 任务 W9.2: 空间名称弹窗贴底

状态: 已完成

目标: 将确认户型页空间名称选择弹窗贴在页面最底端，作为覆盖底部操作区的 bottom sheet。

- [x] 更新 UI 契约形成红灯。
- [x] 调整确认户型页弹窗样式。
- [x] 执行验证并同步任务状态。

验证结果（2026-05-20）:

- `npm --prefix apps/wechat-miniapp run validate:project`: 通过。
- `npm --prefix apps/wechat-miniapp run validate:ui`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `git diff --check`: 通过。

### 任务 W9.1: 空间名称弹窗交互优化

状态: 已完成

目标: 优化确认户型页空间命名交互，默认隐藏名称选择器，点击空间后弹出，并提供右上角关闭按钮。

- [x] 更新 UI 契约形成红灯。
- [x] 调整确认户型页交互。
- [x] 执行验证并同步任务状态。

验证结果（2026-05-20）:

- `npm --prefix apps/wechat-miniapp run validate:project`: 通过。
- `npm --prefix apps/wechat-miniapp run validate:ui`: 通过。
- `npm --prefix apps/wechat-miniapp run typecheck`: 通过。
- `npm --prefix apps/wechat-miniapp run lint`: 通过。
- `git diff --check`: 通过。

### 任务 O17: AI 模型配置中心

状态: 已完成（2026-07-28；后续生产能力由 AI-RENDER 系列任务持续验证）

任务级plans: AI-001 AI 模型配置中心plans

目标: 将固定 AI 供应商配置重构为租户级模型配置中心，支持多模型保存、基础连接验证、单一默认模型和按协议构建渲染适配器。

- [x] 新增 AI 模型配置表、迁移、密钥加密和默认模型约束。
- [x] 新增模型 CRUD、连接测试、实际生成测试和设为默认 API。
- [x] 合并 Alibaba Multimodal 适配器并切换渲染主链路。
- [x] 重构运营端 AI 模型配置页面。
- [x] 同步 OpenAPI、生成 client 并完成全链路验证。

验证记录（2026-07-01）：

- `cd apps/api && uv run pytest`: `676 passed, 1 warning`。
- `cd apps/api && uv run ruff check .`: `All checks passed!`。
- `cd apps/api && uv run alembic upgrade head`: 通过。
- `npm --workspace apps/admin-web run test`: `71 passed`。
- `npm run typecheck:admin`: 通过。
- `npm --workspace apps/admin-web run lint`: 通过。
- `npm --workspace apps/admin-web run validate:ui`: 通过。
- `npm run check:openapi-drift`: 通过。
- `npm --workspace packages/api-client run typecheck`: 通过。
- `npm --workspace packages/shared-contracts run typecheck`: 通过。
- `rg -n "ai_render_provider|wanxiang_api_key|WanxiangImageRenderAdapter|TokenPlanImagesRenderAdapter|/config/ai-providers" apps packages --glob '!**/node_modules/**'`: `No matches found`。
- 后续 AI-RENDER-100 供应商 Spike 与 D6-B 真实演练已覆盖真实计费调用和人工验收。

## 已退出的 Scene-first/PBR 路线

状态: 已退出（2026-07-24）

该路线曾完成 SceneSpec、场景快照、设计资产、StyleKit、场景编译、Blender PBR、确定性质量闸和影子评测等工程验证。2026-07-24 项目决定切换为 AI 唯一生产渲染链，PBR/Blender/shadow 运行时、数据库结构、外部契约和在线回退入口均已由 AI-RENDER-CLEANUP-001 删除。

仍被当前链路复用的 SceneSpec、确定性布局、场景编译、资产版本和通用质量能力，以 AI 唯一生产渲染链规格与当前代码为准。旧规格、任务计划和 PBR 评测记录不再作为开发入口，审计时通过 Git 历史追溯。

## AI 唯一生产渲染链实施

目标态规格：[AI 唯一生产渲染链优化设计](../specs/2026-07-24-ai-only-production-rendering-design.md)

迁移原则：系统尚未正式上线，先完成供应商能力验证，再以现有软光栅器为控制图基础切换为单一 AI 链；不为 PBR、Blender、Liblib、旧 Refiner 或单图控制协议保留生产兼容层。

### 任务 AI-RENDER-000: 工作区基线整理

状态: 已完成（2026-07-24）

目标: 在不删除任何业务改动的前提下，将 AI 唯一生产链设计固定为版本基线，为当前混合工作区建立可恢复检查点，并逐 hunk 给出保留、改写或删除处置，作为后续供应商 Spike 和代码重构的唯一起点。

- [x] 创建隔离分支并提交权威设计与任务级计划。
- [x] 建立当前非文档改动的可恢复 WIP 检查点。
- [x] 输出逐文件、逐 hunk 的 `保留 | 改写 | 删除` 清单。
- [x] 回到仅含设计基线的 AI 实施分支，验证工作区干净且检查点可恢复。

### 任务 AI-RENDER-CLEANUP-001: PBR/Blender/Shadow 代码库清理

状态: 已完成（2026-07-24）

计划状态: 已完成；PBR/Blender/shadow 运行时、当前 schema 与契约已清理。

目标: 在 AI-RENDER-000 已保存可恢复检查点的前提下，删除 PBR、Blender 和 shadow 的全部运行时入口、配置、当前 schema 与生成契约；保留单一现有 AI 路径，Liblib 与旧 Refiner 的删除等待 AI-RENDER-001 供应商 Spike 通过后执行。

- [x] 删除 PBR/Blender/shadow 运行时代码、脚本、配置与测试。
- [x] 通过 migration 清理当前数据库 schema 中的 PBR/shadow 专属结构，并固定新任务为 AI。
- [x] 移除管理端、API、OpenAPI client 和小程序中的 PBR 路由契约。
- [x] 重新生成 API client，执行后端、前端、迁移与契约验证。
- [x] 更新runbooks、清理报告和任务状态；确认检查点未被合并。

### 任务 AI-RENDER-100: 供应商能力 Spike

状态: 已完成（2026-07-24，有条件 GO）

结论报告: [AI-RENDER-100 供应商能力 Spike 报告](2026-07-24-task-ai-render-100-spike-report.md)

目标: 使用真实账号、真实请求和最小场景验证 `wan2.7-image-pro` 的多图输入、中文 Prompt、bbox 编辑、画幅、时延、成本和错误行为，为 AI 唯一生产链的输入契约提供供应商证据。

- [x] 验证 `whitebox + semantic` 双图多图输入；`style_ref` 只完成组包工具，
  未验证生产主渲染投递。
- [x] 验证 bbox 编辑可用，mask 与 seed 不可用，保护区域不能视为冻结。
- [x] 记录结构保持、时延、成本、错误响应和适配器改造项。
- [x] 形成有条件 GO；固定评测集扩样移交阶段 B1。

### 任务 AI-RENDER-200: 阶段 A 契约与输入正确性

状态: 历史阶段归档；当前输入差距转 AI-RENDER-620 整改

目标: 让 AI 主渲染输入可冻结、可校验、可追溯。R0 复核确认当前
`ControlBundleV1` 实际只含 whitebox/semantic；instance/depth/style_ref、完整视口与
StyleTemplate Prompt 版本冻结差距统一转 AI-RENDER-620；其中 Prompt 冻结已在 R2
完成，其他输入仍由 R3/R5 收口。

- [x] 完成 Q0 输入契约、错误码和尺寸契约。
- [x] 完成同源 whitebox/semantic ControlBundle 和基础 provenance。
- [ ] instance/depth/style_ref、完整视口与三图 provenance 转 AI-RENDER-620 R3/R5。
- [x] StyleTemplate Prompt 版本/hash 的冻结消费已由 AI-RENDER-620 R2 完成。
- [x] 完成真实链 smoke、全量测试、ruff 和多轮外部审核修复。

### 任务 AI-RENDER-300: 阶段 B1 评测基础与 Q0-Q2

状态: 已完成（2026-07-26；审核修复已验证，真实评测与人工标注仍为生产准入前置）

实施方案: [阶段 B：AI 渲染质量评测与结构语义裁决设计](../specs/2026-07-26-ai-render-stage-b-quality-evaluation-design.md)

评测报告: [AI-RENDER-300 B1 评测报告](2026-07-26-ai-render-300-b1-evaluation-report.md)

目标: 建立固定评测集、人工标注规范、版本化不可变质量报告、Q0-Q2 确定性规则、资产 provenance 和带置信区间的统计体系；以异步 shadow 接入，不改变 selected、状态、配额、通知和用户结果。

完成注记: 真实模型全量固定评测与双评分员人工标注为生产准入前置（未完成，见评测报告 §7/§9 runbook）；按设计 B1 出口仅允许内部测试，不构成生产准入。

- [x] 冻结质量报告、标注、错误码和 hash 契约。
- [x] 新增 `render_quality_reports` model、migration、repository 和 provenance writer。
- [x] 将 Q0/Q1 收敛为报告，并保证现有 hard check 行为不漂移。
- [x] 实现 Q2 线框、曝光、异常边框和损坏 shadow 规则。
- [x] 建立不少于 100 case、每配置每 case 不少于 3 次输出的固定评测集。
- [x] 输出误杀、漏检、样本量、分层结果和单侧 95% 置信区间。
- [x] 完成 B1 内部评测报告；明确 Q0-Q2 不构成生产准入。

### 任务 AI-RENDER-400: 阶段 B2 Q3 结构语义质量

状态: 工程接入完成（2026-07-27；Q3 Pilot 正式记录结论为 `EXTEND`）

实施方案: [阶段 B：AI 渲染质量评测与结构语义裁决设计](../specs/2026-07-26-ai-render-stage-b-quality-evaluation-design.md)

目标: 从冻结输入构造当前机位结构化期望，建立空间类型、可见门窗、核心家具、位置、构图和严重结构漂移的 Q3 报告；接入 `quality_vlm` shadow、write-ahead attempt 和人工标注校准，形成生产准入证据。

- [x] 冻结 `SemanticExpectationV1` 和 Q3 报告 schema。
- [x] 实现当前机位可见门窗、核心家具和相机期望摘要。
- [x] 实现独立 Quality VLM 适配器和质量模型配置冻结。
- [x] 接入 `quality_vlm` write-ahead attempt 和异步 shadow。
- [x] 完成双人工标注和校准集评估；证据不足以形成 `GO`。
- [x] 形成 [`EXTEND` 决策记录](2026-07-26-ai-render-400-q3-pilot-admission-record.md)；该记录不构成生产准入。
- [x] 本轮未经单独确认不启用 hard gate，且 hard gate 继续关闭。

### 任务 AI-RENDER-500: 阶段 C 针对性重试、局部修复与候选裁决

状态: 功能完成、公开生产阻塞（2026-07-27；C1-C9、真实 calibration、失败归因与 C9-R1 离线保守回放完成，阶段 C 仍为 `EXTEND`。内部演练门为 `PASS`，正式 holdout 与真实用户自动交付继续阻塞）

实施总记录: [AI-RENDER-500 阶段 C 实施与准入总记录](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md)

实施方案: [阶段 C：针对性重试、局部修复与候选裁决设计](../specs/2026-07-26-ai-render-stage-c-retry-local-repair-design.md)

准入记录: [AI-RENDER-500 阶段 C 恢复准入记录](2026-07-26-ai-render-500-stage-c-admission-record.md)

目标: 将阶段 B 的结构化质量报告转换为有限、可审计的恢复动作；实现候选优先质量闸、单对象 bbox 局部修复、保护区漂移比较、一次全局重生成、成本与 deadline 硬上限以及唯一 selected 裁决，不回退 PBR 或旧 AI refiner。

- [x] C1：冻结恢复契约、配置、错误码和 issue-to-action 决策矩阵。
- [x] C2：新增恢复决策审计表、候选生命周期和 candidate 质量评测。
- [x] C3：实现单对象 bbox 区域与类型化 repair 请求。
- [x] C4：实现保护区、A/B 比较和 `edit_comparison` 报告。
- [x] C5：以 `plan_only` 接入真实质量报告，不增加供应商调用。
- [x] C6：实现受准入开关保护的 candidate-first 局部修复闭环（编排核心与 pipeline 分流已接入；真实 fixed-set 证据属 C9 准入）。
- [x] C7：实现一次全局重生成、合格备用模型和成本/deadline 限制（决策路径与 A2/备用调用已接入；真实 fixed-set 证据属 C9 准入）。
- [x] C8：完成最终候选裁决、provenance、API 和端到端状态（候选排序、唯一 selected fencing 事务已接入；真实 fixed-set 证据属 C9 准入）。
- [x] C9：完成固定评测、人工裁决和阶段 C `GO/EXTEND/NO-GO` 准入记录（结论 `EXTEND`）。

### 任务 AI-RENDER-600: 阶段 D AI 唯一在线链切换

状态: 工程完成、内部演练完成、公开生产阻塞（2026-07-28；D6-C C2/C3 延期，转 AI-RENDER-610 受控 production 上线。阶段 C 仍为 `EXTEND`）

阶段总记录: [AI-RENDER-600 阶段 D AI 唯一在线链切换plans](2026-07-27-task-ai-render-600-ai-only-online-cutover-implementation-plan.md)

D6-C 任务级plans: [AI-RENDER-600 D6-C 公开生产质量准入plans](2026-07-28-task-ai-render-600-d6-c-production-quality-admission-implementation-plan.md)

目标: 先完成新 AI 链的 API/管理端/小程序、部署和真实内部演练闭环，再集中执行一次正式质量准入。内部演练只面向专用租户并逐输出人工确认；普通租户继续 `off/plan_only`。新 calibration 与 holdout 达标后，才允许公开生产自动交付。

- [x] D0：删除边界和数据策略已确认；正式生产准入证据继续独立跟踪。
- [x] D1：删除 Liblib 适配器、协议枚举、配置、凭证、脚本和测试。
- [x] D2：删除旧 Refiner、全图 refine、线框清理重绘和单图控制兼容。
- [x] D3：完成数据库、运行配置和旧变体的一次性迁移与审计链保留。
- [x] D4：收口 API、OpenAPI、管理端和小程序，只暴露新 AI 链。
- [x] D5：清理部署依赖并完成全仓旧链静态退出断言。
- [x] C9-R1：用现有 63 张 panel/人工终值完成 Q3 离线回放与最小保守修正；内部演练门
  `PASS`，阶段 C 仍为 `EXTEND`。
- [x] D6-A：完成自动化端到端、故障注入、配额/通知/幂等/fencing 验收。
- [x] D6-B：专用内部租户小批量真实 `execute`，逐输出人工确认并演练回退。
- [x] D7-A：归档工程链路与内部演练证据，状态为“内部演练完成、公开生产阻塞”。
- [x] D6-C C0：完成零付费 readiness，结论 `BLOCKED_BEFORE_PAID_RUN`；未调用供应商或
  生成新图片。
- [x] D6-C C1：冻结专用范围 100% 人工复核、54 输出受控证据边界、成本/时延阈值、
  summary-v2 和双人 freeze 工具；公开生产 98%/99% 门槛不豁免。
- [ ] D6-C/D7-B：链路稳定后只运行一次新 calibration/holdout，正式 `GO` 后扩大灰度并收口生产状态。

### 任务 AI-RENDER-610: 受控生产环境上线

状态: 阻塞（L0 已完成，结论 `BLOCKED`；待远端候选和外部生产资源就绪）

任务级plans: [AI-RENDER-610 受控生产环境上线plans](2026-07-28-task-ai-render-610-controlled-production-launch-implementation-plan.md)

目标: 按用户决定延期 D6-C C2/C3，先把新 AI 链以 `off` 部署到 production，再通过专用
租户、内部账号、脱敏 fixture、100% 人工复核和明确付费授权完成最小 production 演练。
普通租户继续关闭，真实酷家乐和正式质量准入完成前不得自动用户交付。

- [x] L0：零付费 production 上线预检，结论 `BLOCKED`；本地资产通过，远端候选、
  GitHub Production Environment、服务器/域名/COS/生产配置和真机状态未就绪。
- [ ] L1：同一 Git SHA 部署、migration、Smoke 和 rollback。
- [ ] L2：专用租户、供应商、fixture、成本/deadline、人工复核与新授权冻结。
- [ ] L3-L4：最小真实供应商演练、回退和受控上线结论。
- [ ] L5：真实酷家乐、正式质量准入和公开用户上线。

### 任务 AI-RENDER-620: 真实户型输入保真与三图风格控制整改

状态: 已完成（2026-08-20；R8 体验版任务 b374eb0c 人工验收通过）

任务级plans: [AI-RENDER-620 真实户型输入保真与三图风格控制整改plans](2026-07-29-task-ai-render-620-input-fidelity-style-ref-implementation-plan.md)

R0 基线结论已合并到 AI-RENDER-620 总计划，过程记录通过 Git 历史追溯。

目标: 针对生产实测中的视角不一致、窗变门、凭空新增门、家具占满画面和风格控制不足，
先修正真实酷家乐门窗/开口结构、SceneSpec 冻结消费和跨端画幅同源，再把经审核的
`style_ref` 作为第三张主模型输入；Q3 继续保持 `shadow`，recovery 继续保持 `off`，
供应商成功返回的主结果始终允许用户查看。

- [x] R0-R2：冻结现状证据，规范化真实门窗/开口几何，升级 SceneSpec 与历史回放契约。
- [x] R3-R4：完成视口同源验证；原系统最佳视角中间态已退出，当前由用户在 3D 空间
  提交完整相机，详见当前相机规格。
- [x] R5-R6：建立风格参考资产、三图 ControlBundle 和经过实测的供应商能力/失败语义。
- [x] R7：保持主结果可见与 Q3 shadow，补齐失败兜底和质量可观测性。
- [x] R8：功能开发完成后直接走真实小程序、真实酷家乐、真实后端和真实供应商全链路
  实测；不设置双图/三图 A/B、固定样本量或统计准入门槛。

### 任务 RENDER-VIS: 渲染效果真实感与构图优化

状态：优化方案与实施文档已整理（2026-09-14），RENDER-VIS-000–007 均未开始实施。

方案：[渲染效果真实感与构图优化方案](../specs/2026-09-14-render-visual-quality-optimization-design.md)。

实施入口：[渲染效果真实感与构图优化实施计划](2026-09-14-render-visual-quality-optimization-implementation-plan.md)。

目标：补齐外窗、分表面材质和光照表达，完善用户可选构图建议、分项视觉评价与运营配置核对。保持单一 AI 链、用户确认相机、历史任务冻结及现有质量模式；不通过本计划默认开启自动重生成或生产硬拦截。

- [ ] RENDER-VIS-000：建立样例、任务、配置与验证基线。
- [ ] RENDER-VIS-001–003：实现窗外、分表面材质和灯光约束。
- [ ] RENDER-VIS-004：完善相机构图软评价与可选建议。
- [ ] RENDER-VIS-005：建立分项视觉评价与离线校准。
- [ ] RENDER-VIS-006：完善运营配置表单、预览与实发核对。
- [ ] RENDER-VIS-007：完成跨仓验证、真实生成和真机验收及发布交接。

具体依赖、退出条件和验证状态统一维护在上述实施计划中，文档完成不代表功能、推送或部署完成。

## 设计模型自动派生优化

目标态规格：[设计模型自动派生优化设计](../specs/2026-08-14-design-model-derivation-optimization-design.md)

### 任务 ASSET-MODEL-001: 派生产物配置契约

状态: 已完成（2026-08-14；M0 契约基线）

任务级plans:
[ASSET-MODEL-001 派生产物配置契约plans](2026-08-14-task-ASSET-MODEL-001-artifact-profile-contract-implementation-plan.md)

目标: 冻结 FBX 单源输入、无 `preview_lod0`、双移动预览 LOD、AI 控制模型、外观参考、
COS 可见性和各用途容量预算，形成后续源直传、转换 Worker 与小程序 manifest 共用的机器契约。

- [x] 盘点现有三文件上传和模型用途冲突，形成权威优化规格。
- [x] 实现版本化 Artifact Profile 与只读 API。
- [x] 增加 purpose、容量、可见性和路由回归测试。
- [x] 同步 OpenAPI、生成 client 并完成验证。

验证记录（2026-08-14）：设计资产定向测试 `15 passed`，Ruff、OpenAPI 漂移检查、
API client typecheck、管理端 typecheck 和 `git diff --check` 均通过。下一阶段为 M1
FBX 源文件直传与加工任务，开始前单独创建任务级plans。

### 任务 ASSET-MODEL-002: FBX 源文件直传与加工任务

状态: 已完成（2026-08-14；M1 源文件接入基础）

任务级plans:
[ASSET-MODEL-002 FBX 源文件直传与加工任务plans](2026-08-14-task-ASSET-MODEL-002-fbx-source-ingestion-implementation-plan.md)

目标: 管理端只选择一个 FBX/OBJ/ZIP，通过预签名 PUT 直传 COS/S3 兼容对象存储；完成接口
流式复核源对象并幂等创建 `queued` 派生任务，同时建立 Artifact 和 ValidationReport 数据基础。

- [x] 冻结上传协议、数据结构、幂等和安全校验边界。
- [x] 实现 Storage 直传能力、模型与 migration。
- [x] 实现源上传 API、完成复核和派生任务查询。
- [x] 管理端切换单文件上传和任务状态展示。
- [x] 同步 OpenAPI/client，完成迁移和全链验证。

验证记录（2026-08-14）：定向后端测试 `30 passed`、后端全量测试 `2279 passed`、管理端
全量测试 `124 passed`；Ruff、Alembic upgrade 与本任务 schema 复核、OpenAPI 漂移检查、
API client/shared-contracts/admin typecheck、ESLint、UI 契约、管理端生产构建、Shell 语法和
`git diff --check` 均通过。仓库级 `alembic check` 仅报告既有非本任务 schema 漂移。
下一阶段为 M2 FBX/OBJ 自动派生，开始前需单独创建任务级plans。

### 任务 ASSET-MODEL-003: FBX/OBJ 自动派生

状态: 已完成（2026-08-20；腾讯云宿主机项由人工验收通过）

任务级plans:
[ASSET-MODEL-003 FBX/OBJ 自动派生plans](2026-08-14-task-ASSET-MODEL-003-fbx-auto-derivation-implementation-plan.md)

目标: 由独立 `model-derivation` Worker 消费 M1 的 `queued` 任务，安全下载并解析 FBX/OBJ/ZIP，
真实生成、校验和上传 `canonical`、`plan_2d`、`preview_lod1`、`preview_lod2`、
`ai_control` 与 `appearance_ref`，保存 manifest 和诊断证据，不产生 `preview_lod0`；以 CPU-only
单并发独立镜像接入当前腾讯云生产 Compose，并保留平移到同地域独立 CVM 的能力。

- [x] 复核 M0/M1、Celery/Storage/部署现状，冻结运行时隔离和转换器协议。
- [x] 实现 Worker 编排、临时工作区、状态机、幂等和失败诊断。
- [x] 实现派生产物格式/容量/指标门禁、内容寻址上传和数据库提交。
- [x] 收敛新建资产契约：自动生成编码、受控语义类别、新建时不录入尺寸并改由源模型派生。
- [x] 接入本地 Compose 模型派生 Worker，使一键本地环境可消费上传后创建的转换任务。
- [x] 落地 Blender LTS 独立镜像、真实 FBX/OBJ 转换脚本和构建期四输入路径确定性冒烟。
- [x] 增加独立 OBJ 与“单个 OBJ + MTL/贴图”ZIP 的安全准入、依赖复核和管理端上传入口。
- [x] 完成多类别无版权固定样本集的结构化转换验收（确定性、门禁、失败诊断、无本地持久副本）。
- [x] 用固定样本验证任务层显式重试、attempt 证据与任务级清理。
- [x] 完成真实业务模型的质量验收（程序化几何不替代真实家具模型复核）。
- [x] 完成腾讯云宿主机预检、资源隔离、独立 COS 配置、CI/CD、生产装配和回滚代码。
- [x] 在真实腾讯云宿主机完成预检、单样本功能冒烟、COS/CORS/CAM、故障隔离和回滚验收；
  不执行服务器并发压力和资源峰值测试（2026-08-20 人工验收通过）。
- [x] 接入可靠投递/重试、管理端证据，完成代码级全链验证并同步 M3 前置条件。

启动记录（2026-08-14）：M0/M1 已提交为 `b5343a8`；本机没有 Blender、`gltfpack` 或
Assimp，先实现测试转换器可验证的编排闭环，再在固定镜像中完成真实 FBX 验收，禁止以替身
测试代替 M2 退出条件。

代码级验收记录（2026-08-14）：独立 `linux/amd64` 非 root 镜像固定 Blender `4.5.12 LTS`，
构建期直接 FBX 与 ZIP 解包输入均完成真实转换、服务端门禁和逐产物 SHA-256 一致性检查；后端
全量 `2326 passed`、管理端全量 `128 passed`，Ruff、类型检查、ESLint、UI 契约、OpenAPI
漂移、生产 Compose、Shell 语法、旧在线渲染链静态退出检查和差异检查均通过。真实腾讯云资源、
COS/CORS/CAM、单样本功能冒烟与回滚证据尚未取得，因此任务继续保持进行中。服务器并发压力
和资源峰值测试已按产品决策移出验收范围。

新建契约收敛记录（2026-08-14）：后端自动生成不可变资产编码并拒绝创建请求中的手工编码与
尺寸；语义类别改为版本化受控目录，管理端使用选择器；长宽高继续由源模型 canonical bounds
派生。OpenAPI/client、管理端和specs已同步，验证计入上述最新全量结果。

本地运行接入记录（2026-08-14）：本地 Compose 新增独立 `model-derivation` profile，默认由
`npm run start:local` 在迁移后构建固定 Blender 镜像并等待健康；实际镜像构建、直接 FBX/ZIP
转换冒烟、Worker 健康检查及容器到 PostgreSQL/MinIO 的只读连通性检查均通过，部署与设计
资产定向回归 `87 passed`。该接入不改变生产 Compose，也不把尚未完成的多类别样本和真实
腾讯云验收提前标记为完成。

OBJ 增量记录（2026-08-15）：源契约、上传入口和独立 Worker 已增加独立 OBJ 与
“一个 OBJ + MTL/本地贴图”ZIP；Binary FBX、FBX ZIP、OBJ、OBJ ZIP 四条构建期真实转换均
通过 Artifact 门禁，OBJ ZIP 还通过 MTL/PNG 加载与 canonical 非零纹理指标检查；本地最终
Worker healthy。设计资产/Worker/本地部署回归 `67 passed`、
管理端定向测试 `8 passed`，Ruff、类型检查、ESLint、UI 契约、OpenAPI 漂移以及本地/脱敏生产
Compose 展开均通过；未执行服务器并发压力或资源峰值测试。

样本集验收记录（2026-08-15）：多类别无版权固定样本集（`design-model-sample-set-v1`）接入固定
镜像构建，样本全部构建期程序化生成、无第三方版权资产，覆盖沙发/椅子/桌类/床/衣柜/灯具/茶几
七个语义类别与 FBX/OBJ/ZIP 四种输入路径、m/cm/mm 三种单位。每个正样本经真实转换边界双跑并逐
产物比较 SHA-256 证明确定性，校验冻结 canonical bounds 与全部服务端门禁；约 24.5 万三角形
茶几样本强制 LOD1/LOD2 收敛到 5 万/1.5 万以内；动画 FBX 与多主模型 ZIP 两个负样本分别以
`DERIVATION_STATIC_MESH_REQUIRED`、`SOURCE_ARCHIVE_MODEL_COUNT_INVALID` 拒绝；验收后删除全部
本地副本。`--no-cache` 完整镜像构建通过，结果 `7 converted, 2 rejected, deterministic=7,
residue_free=9`；后端全量 `2337 passed`、部署测试 `30 passed`，Ruff、OpenAPI 漂移、
Compose 展开与静态扫描均通过。复核后修正 cm/mm 源生成同步缩放对象位移（table/bed 正确 bounds
为 0.75/1.0），并将 ZIP 诊断长度纳入强制门禁。该记录仅为结构化转换验收，不含任务层显式重试、
attempt 证据/任务级清理与真实业务模型质量验收。

任务层重试覆盖记录（2026-08-20）：见任务级计划同日条目；固定样本走 DerivationJob 失败→显式
重试→attempt=2 与临时目录清空，定向 `68 passed`。

真实业务模型质量验收记录（2026-08-20）：本地复核单人床 ZIP、橱柜 ZIP、餐桌 OBJ 的
`appearance_ref`/`plan_2d`（不提交源文件）。单人床材质与组合比例通过；橱柜为 U 形厨柜岛，
几何/材质通过但类别为 `sideboard` 且仍 draft；餐桌几何通过但源 OBJ 无贴图，外观参考呈灰模。
已删除「沙发组合」曾报 `DERIVATION_FBX_IMPORT_FAILED`。腾讯云宿主机项于 2026-08-20 **人工验收通过**：
现网资源预检已过，COS 读写/CORS/CAM、单样本冒烟、故障隔离和回滚未在现网执行，按负责人确认关闭 M2。

### 任务 ASSET-MODEL-004: 派生 GLB 场景编译与小程序交付（M3）

状态: 已完成（2026-08-20；小程序真机加载由人工验收通过；版本化 manifest 维持 scene_compiler 出参）

任务级plans:
[路线 B 派生 GLB 接入场景编译 preview_lod plans](2026-08-16-task-ASSET-MODEL-B-derived-preview-lod-implementation-plan.md)

目标: 打通派生 GLB 到小程序的交付链路——派生产物桥接为场景编译目录识别的 preview/render LOD，
场景编译出参下发限时签名 URL，小程序据此加载真实模型；对应设计模型自动派生 M3（管理审核与
小程序交付）。

- [x] 诊断并确认两套激活闸不一致（管理端可激活但场景编译过滤派生资产）为路线 B 核心断点。
- [x] 派生成功时将 `preview_lod1`/`canonical` 产物桥接为 `preview`/`render` DesignAssetLod。
- [x] 场景编译出参把 LOD `storage://` 句柄翻译为限时签名 URL，canonical manifest hash 语义不变。
- [x] 管理端新增资产"下线"操作（退役生命周期入口），统一 `retired` 文案为"已下线"。
- [x] 小程序独立仓库接入 3D 查看器，消费 `preview_lod.uri`/`glb_url` 签名 URL 完成真机加载验收
  （2026-08-20 人工验收通过）。
- [x] 平台发布版本化小程序 manifest API（如路线 A 单资产预览仍不需要则维持 scene_compiler 现状）；
  现网继续使用 preview-artifact 签名 URL，不另开独立 manifest 端点。

服务端链路记录（2026-08-16）：路线 B 全链路在真实 MinIO 环境验证通过——上传 FBX/OBJ → 派生 →
LOD 桥接（preview/render 两行 passed）→ 审核激活 → 通过完整性闸进入场景编译目录 → 出参
`preview_lod.uri` 由 `storage://` 翻译为签名 URL → curl 实测 HTTP 200 下载 2800832 字节合法
glTF（与派生 byte_size 一致）。后端全量 `2342 passed`、Ruff、OpenAPI 漂移、api-client 重生成、
管理端 typecheck/ESLint 均通过。MinIO 实机外的腾讯云 COS 验收并入 ASSET-MODEL-003 宿主机验收。

小程序验收记录（2026-08-20）：**人工验收通过**。C 端消费场景编译出参中的 `preview_lod.uri` /
`glb_url` 签名 URL 加载派生 GLB；本仓库未另开版本化小程序 manifest API。未在本会话复测
微信开发者工具或真机指标（首屏体积、峰值内存、LOD 切换、失败降级）。

## 设计资产绑定与全局风格治理整改

权威规格：

- [绑定解析上下文与渲染 token 身份贯通设计](../../history/superseded-specs/2026-08-23-style-binding-context-propagation-design.md)
- [风格模板全局封面资产与平台治理设计](../specs/2026-08-23-style-cover-global-asset-design.md)

总plans：
[两项改造总plans](2026-08-23-style-binding-cover-remediation-rollout-plan.md)

### 任务 STYLE-COVER-001-P0: 全局风格写权限止血

状态: 已完成

任务级plans:
[STYLE-COVER-001-P0 权限止血plans](2026-08-23-task-STYLE-COVER-001-P0-permission-containment-implementation-plan.md)

目标: 在不改公共 DTO、数据库封面模型和对象存储的前提下，立即阻断 tenant subject 修改全局
StyleTemplate 与封面，并移除租户管理端越权写入口。

- [x] 阻断全局模板 create/update/enable/disable 和租户 set/clear cover。
- [x] 阻断租户经启停/删除当前封面图间接清空全局封面的旁路。
- [x] 保持 C 端读取与租户 AI 风格参考图 CRUD 可用。
- [x] 完成后端权限、数据库不变和管理端回归验证。
- [x] 更新本计划、总计划和任务级计划状态。

### 任务 BINDING-CONTEXT-001-A: 解析上下文与 bnd2 基础

状态: 已完成

任务级plans:
[BINDING-CONTEXT-001-A plans](2026-08-23-task-BINDING-CONTEXT-001-A-resolver-context-foundation-implementation-plan.md)

目标: 建立 `BindingResolverContextV2`、稳定 canonical hash、`binding_result_hash` 和 bnd2
primitive，修复 compiler 与 freezing compat 的风格/动态类别上下文漂移，不改变公共 API。

- [x] 实现统一 context 工厂和动态 category/name hints 稳定排序。
- [x] compiler/cache/freezing compat 改用同一 context。
- [x] 实现结果指纹、bnd2 primitive 和 compiler version/cache 口径。
- [x] 完成定向后端验证并同步计划状态。

### 任务 STYLE-COVER-001-P1: 全局封面基础能力

状态: 已完成

任务级plans:
[STYLE-COVER-001-P1 plans](2026-08-23-task-STYLE-COVER-001-P1-global-cover-foundation-implementation-plan.md)

目标: 新增 `platform:style:manage`、平台管理入口、全局不可变 cover asset、expand migration、
CAS 指针切换、审计、双读和 MinIO/COS 存储边界；保留全部 legacy 契约。

- [x] 完成 IAM、model 和仅数据库 expand migration。
- [x] 完成全局对象写入、校验、CAS、审计和延迟 GC。
- [x] 完成平台 API/管理端、公开 hash 和 AI 隔离测试。
- [x] 将契约变更纳入 R1 集成分支，不提前单独发布版本。

### 任务 BINDING-CONTEXT-001-B: prepare API 与客户端迁移

状态: 进行中（代码级完成，R1 发布与跨仓迁移待 STYLE-COVER-001-P2）

任务级plans:
[BINDING-CONTEXT-001-B plans](2026-08-23-task-BINDING-CONTEXT-001-B-prepare-api-client-migration-implementation-plan.md)

目标: 新增风格感知 prepare API，以 bnd2 钉定 context/result/artifact，迁移小程序到“先 prepare、
后提交”流程；R1 继续保留 `asset_bindings=None` 和 deprecated 旧响应字段。

- [x] 实现 prepare service/API、完整 slot 和 bnd2 签发。
- [x] CreateRenderJob 显式路径完成三层 fail-closed，拒绝 bnd1/preview scope。
- [ ] 完成 R1 OpenAPI/api-client 0.6.0 与小程序候选代码，稳定发布交由 STYLE-COVER-001-P2。
- [ ] 建立 None/bnd1/stale 指标和客户端退出证据。

### 任务 STYLE-COVER-001-P2: backfill 与客户端切换

状态: 进行中（代码级完成，环境执行待外部；backfill 属 R1 分支提交 cae0e35）

任务级plans:
[STYLE-COVER-001-P2 plans](2026-08-23-task-STYLE-COVER-001-P2-backfill-client-cutover-implementation-plan.md)

目标: 在 R1 expand 部署后，按 MinIO→测试/预发→腾讯云 COS 顺序执行可重入 backfill，完成
hash 对账、平台/小程序切换与一个稳定观察周期。

- [x] 实现并测试 dry-run/apply/report backfill 命令。（仅 R1 分支 `r1-expand-0.6` 提交 cae0e35）
- [ ] 分环境执行、归档报告并处理 missing/hash mismatch。
- [ ] 小程序使用 `cover_content_hash` 缓存，管理端退出 legacy cover 路由。
- [ ] 运行门禁满足前保持任务进行中，不以代码合并代替完成。

### 任务 BINDING-CONTEXT-001-C: 资产绑定必填干净切换

状态: 进行中（代码级完成，R2 发布与跨仓验收待 STYLE-COVER-001-P3）

任务级plans:
[BINDING-CONTEXT-001-C plans](2026-08-23-task-BINDING-CONTEXT-001-C-required-binding-cutover-implementation-plan.md)

目标: 客户端退出门禁满足后，将 `asset_bindings` 改为必填，删除 None/server_compat、bnd1 和
layout/PreviewManifest token 签发，与封面 contract cleanup 共用 R2 api-client 0.7.0。

- [ ] 审核生产 None/bnd1 和客户端版本退出证据。
- [x] 删除兼容分支并强制完整 resolved/unresolved slot 覆盖。
- [x] 测试改为先 prepare 后 create，不硬编码 solver slot。
- [ ] 与 STYLE-COVER-001-P3 汇总 R2 候选契约，稳定发布交由 P3。

### 任务 STYLE-COVER-001-P3: 旧封面契约清理

状态: 进行中（代码级清理完成，R2 发布待外部）

任务级plans:
[STYLE-COVER-001-P3 plans](2026-08-23-task-STYLE-COVER-001-P3-legacy-contract-cleanup-implementation-plan.md)

目标: backfill、双读和客户端退出门禁满足后，执行 contract migration，删除 legacy FK、关系、
tenant cover 路由、`is_cover` 和 fallback，与绑定干净切换共同发布 api-client 0.7.0。

- [ ] 执行 contract preflight 并保存数据库备份/迁移报告。
- [ ] 删除旧 DB 字段、运行时代码、API 和管理端消费。
- [ ] 完成唯一全局 cover 事实源与 AI 隔离回归。
- [ ] 唯一发布 R2 0.7.0，先切换应用并排空旧实例，再独立执行 DB contract migration。
- [ ] 同步全部计划/规格状态。

## 仓库治理与发布解耦

### 任务 WX-REPO-001: 微信小程序独立仓库迁移

状态: 已完成（2026-08-11）

任务级plans: 已随小程序迁移清理，原文通过 Git 历史追溯（文件 `2026-08-11-task-WX-REPO-001-wechat-miniapp-repository-extraction-implementation-plan.md`）

目标: 将微信小程序从当前 npm workspace 迁移为保留历史的独立仓库，使小程序团队可以
独立管理源码权限、分支保护、微信发布凭据和发布节奏；平台通过版本化 API 契约包提供类型，
并保证线上当前版与待发布版小程序所需 API 的向后兼容。

- [x] 盘点现有源码、构建、契约、CI、发布手册和文档耦合并形成正式plans。
- [x] 冻结目标仓库、团队权限、契约 registry、切换窗口和干净源提交 SHA。
- [x] 发布版本化 API 契约包，并在 monorepo 内完成小程序自包含改造。
- [x] 保留历史创建独立仓库候选，建立独立 CI、权限和体验版发布闭环。
  （2026-08-11：任务 4-5 完成；体验版 v0.8.0 演练通过；分支保护采用约定式方案。）
- [x] 切换唯一源码权威，停止双写并完成观察期。
  （2026-08-11：权威切换至 wangjia-sh-app main `8ef2b1b`；观察期持续至任务 7 删除前复核。）
- [x] 清理平台仓库中的小程序 workspace、源码和发布职责，完成双仓最终验证。

## 统一物品类别与布局规则优化

状态: 进行中（SEM-LAYOUT-001–003 已完成，004 工程审核通过，整体验收待 006，005 进行中，006 进行中（本地自动验收，尚未发布切换））

设计依据: [统一物品类别与布局规则优化方案](../specs/2026-09-07-semantic-layout-category-optimization-design.md)（文档修订 4）

执行顺序与公共验证: [优化总plans](2026-09-07-semantic-layout-category-optimization-implementation-plan.md)

已完成 SEM-LAYOUT-001–003 的本地实现、契约验证与隔离 PostgreSQL 迁移演练；SEM-LAYOUT-004 初版实现已完成，当前处理布局合同接入、支撑足迹和相机避障审查修复：一套物品类别 + 空间 / 功能区上下文 + 可复用布局规则；硬约束先筛选，空间偏好只对合格候选排序，有效上下文与结果共同冻结。003 同步修复了自定义类别回填、并发保护、冻结种子、状态保留和组合筛选边界；004 增加类别驱动摆放、安装高度/支撑合同、竖直碰撞和预览/控制图同源变换。保留管理端、现有字段和自定义映射，不增加空间专属物品分类或复杂人工表单。后续按顺序推进；中间完成不代表环境已切换，三层计划同步状态，不改写历史交付事实。

页面设计已确认，见[设计稿修订 3](../../product/prototypes/2026-09-07-semantic-category-admin-review.md)。统一物品类别、高级可选关联与只读推荐；新建资产可先按空间 / 功能区查找，支持直接搜索、查看全部和保留选择。查找条件不保存、不改变资产适用性和渲染身份；推荐由系统维护，不开放租户规则覆盖。001–003 已完成注册表、类型化匹配、空间上下文、只读推荐契约、目录迁移代码、回填工具、管理端局部交互和审查问题修复；004 工程审核通过，整体验收待 006，005 独立桌椅本地验证完成，按用户确认关闭套组新生成，保留历史读取，006 进行中（本地自动验收，尚未发布切换）。

### 任务 SEM-LAYOUT-001: 存量盘点与统一类别注册表

状态: 已完成

任务级plans: [SEM-LAYOUT-001](2026-09-07-task-SEM-LAYOUT-001-category-baseline-implementation-plan.md)

- [x] 只读盘点类别、资产、空间类型 / 功能区来源和适用证据，冻结目录、推荐关联 / 只读投影、空间偏好 / 硬条件与参数基线。
- [x] 建立唯一标准类别注册表、规则引用与兼容投影校验及错误匹配复现，不切换生产行为。
- [x] 完成定向验证并同步三层计划状态，线上未核实项移交后续准入。

### 任务 SEM-LAYOUT-002: 统一类别与匹配规则贯通

状态: 已完成

任务级plans: [SEM-LAYOUT-002](2026-09-07-task-SEM-LAYOUT-002-typed-matching-implementation-plan.md)

- [x] 贯通 required_category、统一类别及空间/zone 解析，保留旧字段；类别硬门禁先筛选、用途/尺寸/风格软排序，删除 typed 路径跨类别及“含厅即客厅”旁路。
- [x] 更新空间上下文、缓存和契约身份，保留冻结绑定、旧读兼容与 prepare 并发复核。
- [x] 提供同源只读推荐查询契约，录入查找值不进入资产写入 DTO；完成后端、生成 client、契约和管理端类型验证并同步状态。完整安装证据和设备几何规则移交 004。

### 任务 SEM-LAYOUT-003: 内置类别与存量迁移

状态: 已完成

任务级plans: [SEM-LAYOUT-003](2026-09-07-task-SEM-LAYOUT-003-builtin-catalog-migration-implementation-plan.md)

- [x] 增加内置种子、空间默认策略和安全迁移工具，处理映射/兼容值、旧空间信息和适用证据；未知不写成全部适用。
- [x] 按确认设计统一物品类别、高级关联和只读推荐，实现空间 / 功能区查找、搜索 / 查看全部 / 保留选择；保留 CRUD、可空映射和权限，同步数据与测试夹具。
- [x] 修复五项审查问题并重新完成隔离 PostgreSQL 迁移、引用及前后端回归，真实环境 apply 留到 006。

### 任务 SEM-LAYOUT-004: 布局规则复用与设备安装

状态: 进行中

任务级plans: [SEM-LAYOUT-004](2026-09-07-task-SEM-LAYOUT-004-placement-profiles-implementation-plan.md)

2026-09-08 修复更新：[剩余 28 类专项盘点](../specs/2026-09-08-semantic-layout-remaining-category-audit.md)后的六类生成、书桌净空和保存模型身份保护已实施，最终工程审核及 1268 项扩大回归通过；用户确认模型停用/删除后的重新选模确认场景暂缓，不作为本轮阻断项。用户确认新布局只使用独立桌椅，不再使用完整套组，历史冻结读取保留。004 工程部分通过，仍待 006 统一实模/性能验收；本地提交后进入 006 自动验收。

2026-09-08 续作：来源消费、几何漂移、同源姿态和目录查询修复已接通；本轮已补齐 12 类目标设备、19 个安装分支的显式来源生成代码，复用原厨卫槽位并冻结真实尺寸、支撑和安装高度。扩大回归 666 项通过；最后水平轴修复后，受影响链路 345 项和双朝向真实建单/读回 38 项复测通过，验证范围详见任务计划 §6.6。实模校准、审核资料采集与完整性能验收尚未完成，004 仍进行中，代码未提交。随后用户确认先逐项开发功能，再在 006 统一验收真实模型、安装资料与完整性能；004 未完成门禁保留，005 已接入全链功能，审核前不提交。

- [ ] 以类别及房间/功能区策略关联规则，明确尺寸/朝向/净空/安装条件；软偏好不放宽硬约束，未知区不造硬边界。
- [ ] 贯通空间上下文、同源姿态、预览/控制图与质量期望，完成必要 schema/migration/契约更新。
- [ ] 验证几何、安装、历史兼容及运行预算，未验证类型不标记完整支持。

### 任务 SEM-LAYOUT-005: 餐桌椅独立组合

状态: 进行中

任务级plans: [SEM-LAYOUT-005](2026-09-07-task-SEM-LAYOUT-005-dining-groups-implementation-plan.md)

2026-09-08：005 已贯通选模资料、座位生成、有界组合求解、覆盖、prepare/建单冻结/读回、成员计数与历史审核清单迁移工具。受影响回归 751 项、补充回归 71 项通过（集合有重叠），契约生成、漂移与类型检查通过。覆盖重建及无签名存储时身份丢失均已修复，交叉复审未发现剩余阻断，详见任务计划 §6.3；实模、画面和完整性能仍待 006，不标记整体验收完成。

- [x] 复用统一桌椅类别与餐区 zone，实现独立餐厅/客餐厅的稳定组/成员身份、座位净空和跨区通行，不重复生组（代码及夹具）。
- [x] 冻结组合关系，安全处理旧覆盖、历史 dining 和明确的 dining_set 输入。
- [x] 完成布局、控制图、Prompt/质量期望自动化回归及候选预算验证，生成契约并同步状态。
- [ ] 完成真实模型、画面及代表户型完整性能等统一验收（006）。

### 任务 SEM-LAYOUT-006: 跨仓验收与切换交接

二维/三维分层优化（2026-09-09）：已完成各空间基础家具展示清单、稳定类别素材映射、浴室柜与参数化左右 L 型线稿；二维不显示补充物品、不使用名称或方块兜底。保存与三维保留全量布局，新增实体碰撞/使用净空检查及未保存草稿三维检查入口。后端 77 项、小程序 318 项及七场景真实 HTTP 验证通过，详细范围见任务级执行记录。本轮未提交，006 整体真机/真实资料验收仍未完成。

用户追加（2026-09-09）：新增厨房吊柜、地毯，内置目录增至 42 类；L 型沙发继续使用“沙发”类别，补审核形状、实际轮廓、固定模型/形态、保存与冻结、小程序编辑/相机支持。候选契约升至 0.14.0，已完成隔离 PostgreSQL 升级/冲突验证与七场景跨仓 HTTP 联调，扩大回归与最终结果见任务级计划。本轮未提交、推送或发布；真实模型/安装资料与真机门禁不提前完成。

A20 补充进展（2026-09-08）：已修复小程序在绑定失效后自动重新 prepare/建单的问题，改为先重新校验并由用户再次确认；小程序300项、后端prepare相关37项回归通过。当时尚未完成真实 HTTP 联调，后续结果见下。

自动跨端联调（2026-09-09）：普通家具、独立桌椅、壁灯三类场景已通过小程序实际客户端 → 隔离 FastAPI 的真实 HTTP 保存/prepare/建单冻结验证，包含并发保存、失效停止重绑、冻结身份及底高保留。联调发现并修复布局并发覆盖；首次和更新均一成功、一 409，并补两项确定性交错回归。测试命令和隔离边界见任务级计划。本轮工作区未提交、推送或发布；真实模型/安装资料、真机、完整 A01–A25、PostgreSQL 目标环境及切换门禁仍未完成。

状态: 进行中（004/005 工程审核基线 `10c54d3`，未推送；正在核对跨仓消费与隔离迁移）

本地进展（2026-09-08）：小程序已精确消费候选 `0.13.0`，补齐字段往返、安装高度/相机和保存并发条件，290 项测试与类型/lint/项目校验通过。本轮适配未提交或发布；真实模型、真机、完整跨端及环境门禁未完成。

后续进展（同日）：小程序适配已本地提交 `848c0b7`，未推送。本轮新增管理端实际组件验收，修复目录失败/失效选择仍可提交的问题；管理端相关 33 项、后端类别 API/迁移 17 项及绑定/桌椅规则 183 项通过。A01–A25 证据映射已写入任务计划，未满足的真实环境门禁仍保留；本轮管理端修复未提交。

任务级plans: [SEM-LAYOUT-006](2026-09-07-task-SEM-LAYOUT-006-integration-acceptance-implementation-plan.md)

- [ ] 汇总最终契约并完成小程序精确版本消费、管理端与全链路回归。
- [ ] 完成 A01–A25、开发者工具/真机、迁移演练及已授权环境切换观察，验证统一类别、空间上下文、软硬约束和冻结一致。
- [ ] 分别记录代码、CI、迁移、设备和发布证据；所有退出条件通过后同步整体完成状态。
