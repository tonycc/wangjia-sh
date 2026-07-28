# AI 装修渲染平台 MVP 实施计划

> **给 agentic workers 的要求:** 必需子技能: 使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans` 按任务逐项执行本计划。所有步骤使用复选框（`- [ ]`）语法追踪进度。

**目标:** 搭建微信小程序 + Vue 管理端 + FastAPI 后端的 MVP 基础，让用户可以选择酷家乐户型、选择固定风格、生成一组 AI 装修效果图，并提交装修咨询线索。

**架构:** 使用模块化 monorepo。FastAPI 作为权威 API 服务，PostgreSQL 保存持久业务状态，Redis/Celery 执行异步渲染任务，对象存储承载图片与快照，Vue 3 构建管理端，微信原生小程序承载 C 端体验。当前仅酷家乐真实 API 未接入前保留临时样本适配器，其他外部依赖均按真实路径运行。

**技术栈:** Python 3.12、FastAPI、Pydantic v2、SQLAlchemy 2.x、Alembic、PostgreSQL、Redis、Celery、Vue 3、Vite、TypeScript、Element Plus、微信原生小程序 TypeScript。

---

## 1. 范围与执行策略

这是一份平台级 MVP 总实施计划，覆盖多个可以独立验证的子系统:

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
  api/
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
apps/api/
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
    api/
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

### 里程碑 0: 产品原型与字段确认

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

### 任务 0: 产品原型与页面字段确认

状态: 已完成

进度说明: 低保真页面流程、字段矩阵、MVP 范围确认已完成；旧静态 HTML 原型已于 2026-05-14 删除以避免与最终 UI 设计稿混淆；C 端最终 UI 设计稿已沉淀到 `docs/product/prototypes/final-ui/`，并已通过任务 16 完成小程序落地验收。Web 管理端不再补做高保真原型，后续直接按技术架构要求使用 Vue 3 + Element Plus 实施，页面结构固定为左侧导航栏 + 右侧内容区域。

**文件:**

- 新增: `docs/product/prototypes/wechat-miniapp-prototype.md`
- 新增: `docs/product/prototypes/admin-web-prototype.md`
- 新增: `docs/product/prototypes/page-field-matrix.md`
- 新增: `docs/product/prototypes/final-ui/README.md`
- 新增: `docs/product/prototypes/final-ui/wechat-miniapp-final-ui.png`
- 修改: `docs/superpowers/specs/2026-05-02-ai-interior-platform-product-design.md`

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

创建 `docs/product/prototypes/page-field-matrix.md`，按页面列出:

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

将确认后的页面流程和关键字段同步回产品设计文档，确保产品设计、技术架构和实施计划一致。

- [x] **步骤 7: 处理旧静态 HTML 产品原型**

旧版可直接用浏览器打开的静态 HTML 原型曾用于产品评审，覆盖:

- 小程序主流程视图
- Web 管理端工作台视图
- LLM / AI 供应商、每日额度、渲染策略、酷家乐接入、运营开关独立配置页面
- 页面字段矩阵入口

最终 C 端 UI 设计稿确认后，旧静态 HTML 原型已删除，避免后续开发误以其作为视觉和交互基准。正式小程序高保真落地以 `docs/product/prototypes/final-ui/` 和任务 16 为准。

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

- `docs/product/prototypes/admin-web-prototype.md`
- `docs/product/prototypes/page-field-matrix.md`
- `docs/superpowers/specs/2026-05-02-ai-interior-platform-technical-architecture.md`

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

- 新增: `apps/api/pyproject.toml`
- 新增: `apps/api/app/main.py`
- 新增: `apps/api/app/core/config.py`
- 新增: `apps/api/tests/test_health.py`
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

创建 `apps/api/pyproject.toml`，包含 FastAPI、SQLAlchemy、Alembic、pytest、httpx、Celery、Redis、Pydantic settings 和 Ruff。

- [x] **步骤 2: 添加 API 配置**

创建 `apps/api/app/core/config.py`，定义 `Settings` 对象，包含 `database_url`、`redis_url`、`object_storage_bucket`、`kujiale_mode` 和 `ai_renderer_mode`。

- [x] **步骤 3: 添加健康检查接口**

创建 `apps/api/app/main.py`，初始化 FastAPI app，并添加 `GET /healthz`，返回:

```json
{"status":"ok","service":"ai-interior-api"}
```

- [x] **步骤 4: 编写后端健康检查测试**

创建 `apps/api/tests/test_health.py`，验证 `GET /healthz` 返回状态码 `200`，且响应体 `status == "ok"`。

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
- 新增: `apps/api/scripts/export_openapi.py`
- 新增: `apps/api/app/domains/rendering/schemas.py`
- 新增: `apps/api/app/domains/floorplans/schemas.py`
- 新增: `apps/api/app/domains/styles/schemas.py`
- 新增: `apps/api/app/domains/leads/schemas.py`
- 测试: `apps/api/tests/domains/test_render_status.py`
- 测试: `apps/api/tests/api/test_openapi_contract.py`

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

- `cd apps/api && uv run pytest tests/test_health.py tests/domains/test_render_status.py tests/api/test_openapi_contract.py -v`: 5 passed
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

创建 `apps/api/scripts/export_openapi.py`，从 FastAPI app 导出 `openapi.json`，并写入 `packages/api-client/openapi.json`。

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
uv run pytest tests/api/test_openapi_contract.py -v
cd ../../packages/api-client
npm run generate
npm run typecheck
```

预期: 枚举一致性测试通过，OpenAPI schema 可导出，TypeScript API 类型可生成且类型检查通过。

### 任务 3: 实现数据库模型与迁移

状态: 已完成

**文件:**

- 新增: `apps/api/app/db/base.py`
- 新增: `apps/api/app/db/session.py`
- 新增: `apps/api/app/db/models.py`
- 新增: `apps/api/alembic.ini`
- 新增: `apps/api/app/db/migrations/env.py`
- 新增: `apps/api/tests/db/test_models.py`

**任务级开发计划:**

- [x] 确认只执行 `任务 3`，不实现任务 4 及后续业务服务。
- [x] 先编写 SQLAlchemy metadata 测试，运行并确认因 `app.db` 缺失而失败。
- [x] 实现 `db/base.py`、`db/session.py` 和 `db/models.py`，定义核心表、关系、唯一约束和渲染状态约束。
- [x] 配置 `alembic.ini` 和 `app/db/migrations/env.py`，从模型 metadata 读取迁移目标。
- [x] 运行 Alembic autogenerate 生成初始迁移，并检查迁移包含所有核心表。
- [x] 运行模型元数据测试和现有后端契约测试，验证通过后更新本任务状态。
- [x] 记录验证结果并提交本任务变更。

验证记录:

- `cd apps/api && uv run pytest tests/test_health.py tests/domains/test_render_status.py tests/api/test_openapi_contract.py tests/db/test_models.py -v`: 9 passed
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

配置 Alembic，从 `apps/api/app/db/models.py` 导入 model metadata。

- [x] **步骤 4: 生成初始迁移**

运行:

```bash
cd apps/api
uv run alembic revision --autogenerate -m "create core tables"
```

预期: migration 中包含所有核心表。

- [x] **步骤 5: 测试模型元数据**

添加 `apps/api/tests/db/test_models.py`，验证 SQLAlchemy metadata 中存在所有核心表名。

### 任务 4: 实现酷家乐临时样本适配器与快照流程

状态: 已完成

**文件:**

- 新增: `apps/api/app/integrations/kujiale/base.py`
- 新增: `apps/api/app/integrations/kujiale/mock.py`
- 新增: `apps/api/app/integrations/kujiale/schemas.py`
- 新增: `apps/api/app/domains/floorplans/service.py`
- 修改: `apps/api/app/domains/floorplans/router.py`
- 新增: `apps/api/tests/integrations/test_kujiale_mock.py`
- 新增: `apps/api/tests/domains/test_floorplan_service.py`
- 新增: `apps/api/tests/api/test_floorplan_routes.py`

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

- `GET /api/v1/floorplans/search`
- `POST /api/v1/floorplans/{plan_id}/snapshots`

- [x] **步骤 5: 测试酷家乐临时样本适配器**

验证样本搜索返回稳定的 plan ID，且 mesh 响应包含 `roomInfoList`、`wallProfile`、`holeInfoList` 和 `elementMeshInfoList`。

### 任务 5: 实现用户身份与每日额度

状态: 已完成

**文件:**

- 修改: `apps/api/app/core/config.py`
- 修改: `.env.example`
- 修改: `apps/api/app/domains/users/router.py`
- 新增: `apps/api/app/domains/users/service.py`
- 新增: `apps/api/app/domains/quotas/router.py`
- 新增: `apps/api/app/domains/quotas/service.py`
- 新增: `apps/api/app/domains/quotas/schemas.py`
- 修改: `apps/api/app/main.py`
- 修改: `apps/api/tests/api/test_openapi_contract.py`
- 生成: `packages/api-client/openapi.json`
- 生成: `packages/api-client/src/generated/schema.d.ts`
- 测试: `apps/api/tests/domains/test_user_service.py`
- 测试: `apps/api/tests/domains/test_quota_service.py`
- 测试: `apps/api/tests/api/test_user_quota_routes.py`

- [x] **步骤 1: 实现微信登录接口**

本地和真实环境统一使用:

- `POST /api/v1/auth/wechat-login`
- 请求: `{"code":"wx-login-code"}`
- 响应: 用户 ID 和 session token

- [x] **步骤 2: 实现手机号绑定接口**

创建:

- `POST /api/v1/users/me/phone/wechat`
- 请求: `{"code":"wx-phone-code"}`

- [x] **步骤 3: 实现额度读取接口**

创建:

- `GET /api/v1/quotas/me/today`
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

- 修改: `apps/api/app/domains/styles/router.py`
- 新增: `apps/api/app/domains/styles/service.py`
- 新增: `apps/api/app/domains/styles/seed.py`
- 测试: `apps/api/tests/domains/test_style_templates.py`

- [x] **步骤 1: 定义初始模板**

初始化三个模板:

- `modern_minimal`
- `warm_wood`
- `light_luxury`

- [x] **步骤 2: 添加公开列表接口**

创建:

- `GET /api/v1/style-templates`

只返回启用状态的模板。

- [x] **步骤 3: 添加管理端更新接口**

创建:

- `PATCH /api/v1/admin/style-templates/{template_id}`

允许更新名称、描述、启用状态和 prompt/config JSON。

- [x] **步骤 4: 测试启用状态过滤**

验证停用模板不会从小程序侧接口返回。

### 任务 7: 实现渲染任务状态机

状态: 已完成

**文件:**

- 新增: `apps/api/app/domains/rendering/state_machine.py`
- 新增: `apps/api/app/domains/rendering/service.py`
- 修改: `apps/api/app/domains/rendering/router.py`
- 测试: `apps/api/tests/domains/test_render_state_machine.py`
- 测试: `apps/api/tests/domains/test_render_job_creation.py`
- 测试: `apps/api/tests/api/test_render_job_routes.py`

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

- `POST /api/v1/render-jobs`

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

- `GET /api/v1/render-jobs/{job_id}`

响应包含:

- job 状态
- 场景状态
- render asset URL
- 失败摘要

### 任务 8: 实现 Celery Worker 与 AI 渲染

状态: 已完成

**文件:**

- 新增: `apps/api/app/workers/celery_app.py`
- 新增: `apps/api/app/workers/tasks.py`
- 新增: `apps/api/app/domains/rendering/pipeline.py`
- 新增: `apps/api/app/integrations/ai_render/__init__.py`
- 新增: `apps/api/app/integrations/ai_render/base.py`
- 新增: `apps/api/app/integrations/ai_render/openai_images.py`
- 新增: `apps/api/app/workers/__init__.py`
- 测试: `apps/api/tests/workers/test_render_pipeline.py`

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

- 修改: `apps/api/app/domains/leads/router.py`
- 新增: `apps/api/app/domains/leads/service.py`
- 测试: `apps/api/tests/domains/test_leads.py`
- 测试: `apps/api/tests/api/test_lead_routes.py`

- [x] **步骤 1: 添加线索提交接口**

创建:

- `POST /api/v1/render-jobs/{job_id}/leads`

请求包含:

- phone
- contact name
- city
- note

- [x] **步骤 2: 将线索关联到渲染任务**

持久化 `ConsultLead`，包含用户 ID、渲染任务 ID、plan snapshot ID、style template ID 和联系方式字段。

- [x] **步骤 3: 添加管理端线索列表接口**

创建:

- `GET /api/v1/admin/leads`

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

调用 `GET /api/v1/floorplans/search`，展示酷家乐临时样本户型卡片，并跳转到风格选择。

- [x] **步骤 4: 实现风格选择页面**

调用 `GET /api/v1/style-templates`，展示 3 个风格模板，并创建渲染任务。

- [x] **步骤 5: 实现等待页**

每 `3` 秒轮询 `GET /api/v1/render-jobs/{job_id}`，直到状态变为 `PARTIAL_READY`、`SUCCEEDED`、`FAILED` 或 `EXPIRED`。

- [x] **步骤 6: 实现结果页和线索页**

展示 render assets，并通过 `POST /api/v1/render-jobs/{job_id}/leads` 提交线索。

### 任务 11: 构建 Vue 管理端 MVP

状态: 已完成

**文件:**

- 新增: `apps/admin-web/src/api/client.ts`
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

调用 `GET /api/v1/admin/render-jobs`，展示状态、用户、风格、场景数量、创建时间和失败摘要。

- [x] **步骤 3: 实现渲染任务详情**

展示 job 元数据、场景、assets、失败信息，以及失败场景的重试按钮。

- [x] **步骤 4: 实现风格模板管理**

展示模板列表，允许更新启用状态和 prompt/config。

- [x] **步骤 5: 实现线索列表**

展示已提交线索，包括用户、手机号、渲染任务、风格和跟进状态。

### 任务 12: 添加管理端重试与人工恢复能力

状态: 已完成

**文件:**

- 修改: `apps/api/app/domains/rendering/router.py`
- 修改: `apps/api/app/domains/rendering/service.py`
- 修改: `apps/admin-web/src/views/render-jobs/detail.vue`
- 测试: `apps/api/tests/domains/test_scene_retry.py`

- [x] **步骤 1: 添加场景重试接口**

创建:

- `POST /api/v1/admin/render-scenes/{scene_id}/retry`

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

- 新增: `apps/api/app/core/storage.py`
- 新增: `apps/api/app/core/storage_local.py`
- 新增: `apps/api/app/core/storage_s3.py`
- 测试: `apps/api/tests/core/test_storage.py`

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

- 新增: `apps/api/app/core/logging.py`
- 新增: `apps/api/app/core/metrics.py`
- 修改: `apps/api/app/main.py`
- 修改: `apps/api/app/workers/tasks.py`
- 测试: `apps/api/tests/core/test_trace_id.py`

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

- 新增: `docs/runbooks/local-development.md`
- 新增: `docs/runbooks/mvp-demo-script.md`
- 新增: `docs/api/openapi-notes.md`
- 修改: `README.md`

- [x] **步骤 1: 编写本地开发运行手册**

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

- 修改: `docs/product/prototypes/wechat-miniapp-prototype.md`
- 修改: `docs/product/prototypes/page-field-matrix.md`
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

将产品原型文档和页面字段矩阵同步为最终 7 页流程:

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

- 当前后端已能读取 `apps/api/.env` 中的 `AI_INTERIOR_OPENAI_API_KEY`。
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

目标: 明确主计划、优化总计划和 `docs/project-progress.md` 的职责，降低文档失同步风险。

- [x] `docs/project-progress.md` 已明确为阶段性盘点 / 历史归档，不作为实时任务状态源。
- [x] 主实施计划已明确作为当前开发任务状态主索引。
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

- `uv run pytest tests/api/test_render_job_routes.py tests/workers/test_render_pipeline.py -v`: 通过。
- `uv run ruff check app/core/config.py app/domains/rendering/router.py app/domains/rendering/service.py app/workers/tasks.py tests/api/test_render_job_routes.py tests/workers/test_render_pipeline.py`: 通过。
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

- `uv run pytest tests/api/test_render_job_routes.py::test_create_render_job_route_returns_409_when_quota_exceeded -v`: 先失败后通过。
- `uv run pytest tests/api/test_render_job_routes.py -v`: 通过，`10 passed`。
- `npm run validate:ui`: 通过。
- `npm run typecheck`: 通过。
- `npm run lint`: 通过。
- `uv run ruff check app/domains/rendering/router.py tests/api/test_render_job_routes.py`: 通过。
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

状态: 未开始

任务级实施计划: AI-001 AI 模型配置中心实施计划

目标: 将固定 AI 供应商配置重构为租户级模型配置中心，支持多模型保存、基础连接验证、单一默认模型和按协议构建渲染适配器。

- [x] 新增 AI 模型配置表、迁移、密钥加密和默认模型约束。
- [x] 新增模型 CRUD、连接测试、实际生成测试和设为默认 API。
- [x] 合并 Alibaba Multimodal 适配器并切换渲染主链路。
- [x] 重构运营端 AI 模型配置页面。
- [ ] 同步 OpenAPI、生成 client 并完成全链路验证。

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
- 真实计费 smoke 仍待用户在可用密钥环境中确认费用后手动执行；完成前本任务保持 `进行中`。

## Scene-first 确定性渲染架构迁移

目标态规格：[Scene-first 确定性效果图渲染架构](../specs/2026-07-18-scene-first-rendering-architecture.md)

总体实施计划：[Scene-first 确定性渲染架构迁移实施计划](2026-07-18-scene-first-rendering-migration-implementation-plan.md)

迁移原则：保留现有逐空间、逐视角产品流程，以及鉴权、配额、幂等、任务状态、场景租约、调用留痕和候选资产能力；通过 SceneSpec 旁路、影子渲染和灰度开关逐步迁移，不做大爆炸重写。

### 任务 SCENE-001: SceneSpecV1 契约与影子 Builder

状态: 已完成

任务级实施计划: [SCENE-001 SceneSpecV1 契约与影子 Builder 实施计划](2026-07-18-task-scene-001-scenespec-v1-shadow-builder-implementation-plan.md)

目标: 在不修改数据库、外部 API、小程序和正式渲染行为的前提下，建立版本化 SceneSpecV1 领域契约、纯函数 Builder、canonical JSON、content hash、来源/默认值语义和金标准测试。

- [x] 定义 SceneSpecV1 结构层、设计层、展示层和 assumptions 契约。
- [x] 实现从现有结构、家具布局、风格和机位到 SceneSpec 的纯函数 Builder。
- [x] 实现 canonical JSON、SHA-256 content hash 和确定性验证。
- [x] 补齐坐标、家具变换、相机、默认值来源和异常输入测试。
- [x] 完成受影响 pytest、ruff 和 `git diff --check`。

验证记录（2026-07-18）：

- `cd apps/api && uv run pytest -q tests/domains/scenes tests/domains/test_control_maps.py tests/domains/test_furniture_layout.py tests/domains/test_perspective.py`: `110 passed`。
- `cd apps/api && uv run ruff check app/domains/scenes tests/domains/scenes`: `All checks passed!`。
- `git diff --check`: 通过。
- 未修改数据库、外部 API、小程序和正式渲染行为。

### 任务 SCENE-002: SceneSpecSnapshot 持久化与渲染场景冻结绑定

状态: 已完成

任务级实施计划: [SCENE-002 SceneSpecSnapshot 持久化与渲染场景冻结绑定实施计划](2026-07-18-task-scene-002-scenespec-snapshot-binding-implementation-plan.md)

目标: 在 SCENE-001 完成后新增不可变 SceneSpecSnapshot；每个 RenderScene 绑定一个目标空间快照，RenderJob 通过场景快照集合冻结布局、风格与机位，当前未解析资产保持 unresolved；本任务不改变外部 API 和正式渲染主链。

- [x] 新增 SceneSpecSnapshot model / migration 与 RenderScene 可空唯一外键。
- [x] 实现快照服务 create/get/load（读取重验 content hash）。
- [x] 创建渲染任务时逐场景冻结布局、风格、机位（扣配额前）。
- [x] 保持外部 API / OpenAPI / worker 主链不变；历史 NULL 绑定兼容。
- [x] 受影响 pytest、ruff、alembic、OpenAPI drift、`git diff --check` 通过。

验证记录（2026-07-18）：

- pytest：`153 passed`（含审核修复：房间严格匹配、旧槽位兼容、冻结回滚、冻结错误分流）。
- alembic：`260713_scene_camera -> 260718_scene_spec`。
- OpenAPI drift / ruff / `git diff --check`：通过。

### 任务 ASSET-001: 设计资产与 PBR 材质领域骨架

状态: 已完成

任务级实施计划: [ASSET-001 设计资产与 PBR 材质领域骨架实施计划](2026-07-18-task-asset-001-design-asset-pbr-material-domain-implementation-plan.md)

目标: 新增 DesignAsset、DesignAssetLod、PbrMaterialAsset 与 MaterialAssetBinding；建立许可证、质量、版本和租户隔离闸；将当前小程序 11 个 COS 家具 GLB 仅以 draft/unverified/pending 种子元数据导入。本任务不下载文件、不新增外部 API、不修改小程序、SceneSpec 或正式 worker。

- [x] 四表 model + Alembic；一次性 DB downgrade/upgrade 验证。
- [x] 激活闸：禁止 blocked/retired；SHA-256 hash 与非空 URI。
- [x] resolver 校验当前 preview/render LOD 有效性。
- [x] 多租户 seed ID；软删除仅恢复 draft/unverified/pending。
- [x] 激活闸与 resolver 共用 integrity 校验。
- [x] 设计资产域 pytest / ruff 通过；一次性 DB downgrade/upgrade 已验证。

验证记录（2026-07-18，含三次审核修复）：

- pytest：`62 passed`（design_assets + material models + db models）。
- 一次性 DB：`upgrade head → downgrade 260718_scene_spec → upgrade head` 通过后销毁。


### 任务 STYLE-001: StyleTemplate 向 StyleKit 演进

状态: 已完成

任务级实施计划: [STYLE-001 StyleTemplate 向 StyleKit 演进实施计划](2026-07-18-task-style-001-stylekit-evolution-implementation-plan.md)

目标: 建立结构化材质槽位、家具集合、灯光 rig、装饰规则和可选增强配置；迁移当前风格模板且保持旧字段读取兼容。详见 Scene-first 迁移计划。

- [x] 创建并关联 STYLE-001 独立任务级实施计划。
- [x] 按任务级实施计划完成实现与验证（pytest 171 passed；OpenAPI/小程序无漂移；实库 Alembic roundtrip 通过）。

### 任务 COMPILER-001: SceneCompiler 契约与 preview 场景

状态: 已完成

任务级实施计划: [COMPILER-001 SceneCompiler 契约与 preview 场景实施计划](2026-07-18-task-compiler-001-scene-compiler-preview-implementation-plan.md)

目标: 从已冻结 SceneSpec 编译可替换结构/占位 preview GLB 与版本化资产 manifest；在不切换现有 Three.js 可见预览和 AI 出图主链的前提下，由小程序影子下载并对账墙、门窗、家具、资产绑定和相机。

- [x] 创建并关联 COMPILER-001 独立任务级实施计划。
- [x] 按步骤完成后端 compiler、不可变 artifact、API、feature flag 和小程序影子对账（pytest 185 passed；OpenAPI/admin/wechat 自动化校验、`validate:project` 与实库 Alembic roundtrip 通过）。
- [x] 完成开发者工具及真机影子检查，确认结构化审计日志、feature flag 回退、UI、轮询和正式出图行为符合预期；指定 RENDER-001 为下一项。

### 任务 RENDER-001: 确定性渲染器能力 spike

状态: 已完成（GO；Blender 4.5.11 LTS EEVEE 为 RENDER-002 唯一首选）

任务级实施计划: [RENDER-001 确定性渲染器能力 spike 实施计划](2026-07-19-task-render-001-deterministic-renderer-spike-implementation-plan.md)

目标: 使用同一批冻结 SceneSpec、COMPILER-001 manifest、production-ready 资产和 StyleKit 输入，对 Blender 4.5 LTS EEVEE headless 与 Three.js + pinned Chromium 两种可替换实现做隔离评测；验证 PBR、G-buffer、结构忠实度、确定性、P95、并发、成本、许可与部署复杂度，只形成 `GO/EXTEND/NO_GO` 选型证据，不接正式流量。

- [x] 创建并关联 RENDER-001 独立任务级实施计划。
- [x] 完成首轮两个候选实现、固定夹具跑批与 EXTEND 选型报告；后续审查发现的 RSS、重复性、公平比较、证据追踪、离线护栏和范围漂移问题已完成代码修复。
- [x] 在已安装 Playwright Chromium 的环境重跑 Three preflight/smoke，并以默认 `repeats=20` 重跑双候选 full benchmark，核销 RSS 与重复性 hard gate 的实测证据。（248/248 ok；RSS 无缺失；重复性全绿）
- [x] 完成修复版 PBR 盲评与最终 `GO/EXTEND/NO_GO` 评审。（结论：EXTEND；Blender 结构观感 2.0＜3.0，Three 总分 1.4；不允许创建并开始 RENDER-002）
- [x] 用户/架构确认继续下一轮 EXTEND，仅聚焦 Blender 结构观感。
- [x] 完成 spike-only ceiling、机位、结构法线和灯光修复；四夹具通过旧机械闸。后续用户验收发现衣柜缺失、床组错位和沙发朝向错误，盲评包已作废。
- [x] 完成家具权威语义与变换重设计草案：canonical 资产、关系布局、冻结世界矩阵、renderer 禁止二次布局。
- [x] 确认家具权威语义与变换重设计。
- [x] 在 RENDER-001 spike 私有边界重建 canonical 资产、关系夹具、冻结矩阵和家具机械闸；双候选 smoke 8/8、fresh 完整基准 formal 160/160 通过，8 个组合重复性全绿，并生成全新盲评包。
- [x] 完成家具权威全新盲评包评分、揭盲与选型结论更新。（Blender 4.40 PASS；Three.js 2.20 FAIL）
- [x] 根据评审结论决定是否允许创建并开始 RENDER-002。（最终结论：GO；Blender 综合 93.6/100，可创建 RENDER-002 任务级实施计划）

### 任务 RENDER-002: PBR 基础图生产管线

状态: 已完成（2026-07-21，真实 Blender production smoke 与用户人工验收通过）

任务级实施计划: [RENDER-002 PBR 基础图生产管线实施计划](2026-07-20-task-render-002-pbr-base-production-pipeline-implementation-plan.md)

目标: 将 RENDER-001 选定的 Blender 4.5.11 LTS EEVEE 能力迁入正式后端边界，从冻结 SceneSpec 生成 render artifact、`pbr_base`、depth、normal、semantic、instance ID、protect mask 和 provenance；以默认关闭开关、candidate 资产、write-ahead attempt、幂等/fencing 和对象存储 hash 留痕接入 worker，不在本任务切换 selected 资产或改变配额、通知和现有 AI 主链。

- [x] 创建并关联 RENDER-002 独立任务级实施计划。
- [x] 用户/架构确认 RENDER-002 实施计划。
- [x] 按任务级实施计划逐步实现、完成第三至十九轮审核整改代码修复并通过受影响测试。
- [x] 重跑真实 Blender production smoke、全量验收与计划完成检查。（卧室/客厅固定样例六类输出、hash/provenance、required 家具可见性与残留进程检查通过；用户人工验收通过）

### 任务 QUALITY-001: 确定性结构与基础图质量闸

状态: 已完成（2026-07-22，真实 Blender 与用户人工验收、全量回归均通过）

任务级实施计划: [QUALITY-001 确定性结构与基础图质量闸实施计划](2026-07-21-task-quality-001-deterministic-quality-gate-implementation-plan.md)

目标: 在 RENDER-002 PBR candidate 创建前建立确定性 pre-render/post-render 质量闸，完成 SceneSpec/package/hash、PNG/曝光、G-buffer、结构采样、开口投影、家具可见性和 protect mask 对账；输出内容寻址质量报告与 `quality_check` attempt。失败不创建候选资产，不切换 selected 资产，不影响旧 AI 主链、配额和通知。

- [x] 创建并关联 QUALITY-001 独立任务级实施计划。
- [x] 用户/架构确认 QUALITY-001 实施计划。
- [x] 按任务级实施计划逐步实现与验证。（production pre/post hard gate、质量报告、`quality_check` attempt、candidate 准入与四个固定夹具闭环）
- [x] 完成真实 Blender 固定样例和人工独立交付验收；全量 1335 passed, 2 skipped；指定 SHADOW-001 为下一项。

### 任务 SHADOW-001: 新旧链双轨影子评测

状态: 已完成（Shadow 工程储备范围；正式路由验收移交 ROLLOUT-001）

任务级实施计划: [SHADOW-001 新旧链双轨影子评测实施计划](2026-07-22-task-shadow-001-dual-pipeline-evaluation-implementation-plan.md)

目标: 实现默认关闭的新 PBR 影子能力，不重复调用旧 AI、不重复扣额、不改变 selected 资产、任务状态和通知。统计型影子评测和准入结论均移出本次范围；用户已另行确认由 ROLLOUT-001 的运营平台单开关方案承接正式 `ai | pbr` 路由与验收。

- [x] 创建独立分支/worktree、任务级实施计划，并关联总体迁移计划、MVP 主计划和规格索引。
- [x] 用户/架构确认 SHADOW-001 实施计划，冻结绝对 SLA、价格快照和准入门槛。
- [x] 按任务级实施计划完成工程实现与自动化验证：run/case、影子开关/独立队列、证据归集、管理端契约和失败隔离均已落地；全量 pytest 1472 passed、9 skipped，10 项既有环境失败已记录。
- [x] 原上线前单租户回归烟测移入 ROLLOUT-001 的正式 `ai | pbr` 路由验收，避免重复验收。
- [x] 统计型影子评测与最终准入结论移出本次范围；不以 Shadow 结论自动解锁 ROLLOUT-001。用户已另行确认由 ROLLOUT-001 的运营平台单开关方案承接正式链路切换。

### 任务 ROLLOUT-001: 运营平台正式渲染链路开关

状态: 已终止（2026-07-24；AI 唯一生产渲染链已确认，PBR 在线链不再作为目标态）

任务级实施计划: [ROLLOUT-001 运营平台正式渲染链路开关实施计划](2026-07-22-task-rollout-001-operator-toggle-implementation-plan.md)

目标: 让运营端以单个租户级开关选择新建任务的 `ai | pbr` 正式结果链路；任务创建后冻结路由，PBR 成功产出唯一 selected 资产，可恢复失败只回退一次 AI。

- [x] 完成配置、冻结路由、正式 PBR 编排、一次性 AI 回退、完成通知幂等、数据库迁移与管理端开关。
- [x] 完成完整后端 pytest、Ruff、OpenAPI/API client、管理端/小程序 typecheck、管理端 lint 与本地 Alembic upgrade head。
- [ ] 已终止，不再执行 `AI → PBR → AI` 真实流程验收；PBR 在线实现由 AI-RENDER 系列任务按干净切换策略退出。

## AI 唯一生产渲染链实施

目标态规格：[AI 唯一生产渲染链优化设计](../specs/2026-07-24-ai-only-production-rendering-design.md)

迁移原则：系统尚未正式上线，先完成供应商能力验证，再以现有软光栅器为控制图基础切换为单一 AI 链；不为 PBR、Blender、Liblib、旧 Refiner 或单图控制协议保留生产兼容层。

### 任务 AI-RENDER-000: 工作区基线整理

状态: 已完成（2026-07-24）

任务级实施计划: [AI-RENDER-000 工作区基线整理实施计划](2026-07-24-task-ai-render-000-workspace-baseline-implementation-plan.md)

处置清单: [AI-RENDER-000 工作区改动处置清单](2026-07-24-task-ai-render-000-workspace-disposition.md)

目标: 在不删除任何业务改动的前提下，将 AI 唯一生产链设计固定为版本基线，为当前混合工作区建立可恢复检查点，并逐 hunk 给出保留、改写或删除处置，作为后续供应商 Spike 和代码重构的唯一起点。

- [x] 创建隔离分支并提交权威设计与任务级计划。
- [x] 建立当前非文档改动的可恢复 WIP 检查点。
- [x] 输出逐文件、逐 hunk 的 `保留 | 改写 | 删除` 清单。
- [x] 回到仅含设计基线的 AI 实施分支，验证工作区干净且检查点可恢复。

### 任务 AI-RENDER-CLEANUP-001: PBR/Blender/Shadow 代码库清理

状态: 已完成（2026-07-24）

任务级实施计划: [AI-RENDER-CLEANUP-001 PBR/Blender/Shadow 代码库清理实施计划](2026-07-24-task-ai-render-cleanup-001-pbr-blender-shadow-cleanup-implementation-plan.md)

计划状态: 已完成；PBR/Blender/shadow 运行时、当前 schema 与契约已清理。

目标: 在 AI-RENDER-000 已保存可恢复检查点的前提下，删除 PBR、Blender 和 shadow 的全部运行时入口、配置、当前 schema 与生成契约；保留单一现有 AI 路径，Liblib 与旧 Refiner 的删除等待 AI-RENDER-001 供应商 Spike 通过后执行。

- [x] 删除 PBR/Blender/shadow 运行时代码、脚本、配置与测试。
- [x] 通过 migration 清理当前数据库 schema 中的 PBR/shadow 专属结构，并固定新任务为 AI。
- [x] 移除管理端、API、OpenAPI client 和小程序中的 PBR 路由契约。
- [x] 重新生成 API client，执行后端、前端、迁移与契约验证。
- [x] 更新运行手册、清理报告和任务状态；确认检查点未被合并。

### 任务 AI-RENDER-100: 供应商能力 Spike

状态: 已完成（2026-07-24，有条件 GO）

任务级实施计划: [AI-RENDER-100 供应商能力 Spike 实施计划](2026-07-24-task-ai-render-100-provider-capability-spike-implementation-plan.md)

结论报告: [AI-RENDER-100 供应商能力 Spike 报告](2026-07-24-task-ai-render-100-spike-report.md)

目标: 使用真实账号、真实请求和最小场景验证 `wan2.7-image-pro` 的多图输入、中文 Prompt、bbox 编辑、画幅、时延、成本和错误行为，为 AI 唯一生产链的输入契约提供供应商证据。

- [x] 验证 `whitebox + semantic + style_ref` 多图输入。
- [x] 验证 bbox 编辑可用，mask 与 seed 不可用，保护区域不能视为冻结。
- [x] 记录结构保持、时延、成本、错误响应和适配器改造项。
- [x] 形成有条件 GO；固定评测集扩样移交阶段 B1。

### 任务 AI-RENDER-200: 阶段 A 契约与输入正确性

状态: 已完成（2026-07-25）

任务级实施计划: [AI-RENDER-200 契约与输入正确性实施计划](2026-07-24-task-ai-render-200-contract-input-correctness-implementation-plan.md)

目标: 让 AI 主渲染输入可冻结、可校验、可追溯；完成同源白模图、Semantic 图和家具实例图，建立 ControlBundle、尺寸契约、模型能力 preflight、稳定 input hash 和冻结配置消费。

- [x] 完成 Q0 输入契约、错误码和尺寸契约。
- [x] 完成同源 ControlBundle、家具实例图和 provenance。
- [x] pipeline 与 worker 消费冻结 SceneSpec、布局、机位、模型和质量配置。
- [x] 完成真实链 smoke、全量测试、ruff 和多轮外部审核修复。

### 任务 AI-RENDER-300: 阶段 B1 评测基础与 Q0-Q2

状态: 已完成（2026-07-26；审核修复已验证，真实评测与人工标注仍为生产准入前置）

任务级实施计划: [AI-RENDER-300 评测基础与 Q0-Q2 实施计划](2026-07-26-task-ai-render-300-evaluation-q0-q2-implementation-plan.md)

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

状态: 已完成（2026-07-27，正式人工准入 `GO`）

任务级实施计划: [AI-RENDER-400 Q3 结构语义质量实施计划](2026-07-26-task-ai-render-400-q3-semantic-quality-implementation-plan.md)

实施方案: [阶段 B：AI 渲染质量评测与结构语义裁决设计](../specs/2026-07-26-ai-render-stage-b-quality-evaluation-design.md)

目标: 从冻结输入构造当前机位结构化期望，建立空间类型、可见门窗、核心家具、位置、构图和严重结构漂移的 Q3 报告；接入 `quality_vlm` shadow、write-ahead attempt 和人工标注校准，形成生产准入证据。

- [x] 冻结 `SemanticExpectationV1` 和 Q3 报告 schema。
- [x] 实现当前机位可见门窗、核心家具和相机期望摘要。
- [x] 实现独立 Quality VLM 适配器和质量模型配置冻结。
- [x] 接入 `quality_vlm` write-ahead attempt 和异步 shadow。
- [ ] 完成双人工标注、校准集/holdout 评估和置信度校准。
- [x] 形成 [`EXTEND` 决策记录](2026-07-26-ai-render-400-q3-pilot-admission-record.md)；该记录不构成生产准入。
- [x] 本轮未经单独确认不启用 hard gate，且 hard gate 继续关闭。

### 任务 AI-RENDER-500: 阶段 C 针对性重试、局部修复与候选裁决

状态: 功能完成、公开生产阻塞（2026-07-27；C1-C9、真实 calibration、失败归因与 C9-R1 离线保守回放完成，阶段 C 仍为 `EXTEND`。内部演练门为 `PASS`，正式 holdout 与真实用户自动交付继续阻塞）

任务级实施计划: [AI-RENDER-500 阶段 C 实施计划](2026-07-26-task-ai-render-500-targeted-retry-local-repair-implementation-plan.md)

C9-R1 任务级实施计划: [AI-RENDER-500 C9-R1 Q3 离线保守回放实施计划](2026-07-27-task-ai-render-500-c9-r1-offline-q3-conservative-replay-implementation-plan.md)

C1 任务级实施计划: [AI-RENDER-500 C1 恢复契约、配置与决策矩阵实施计划](2026-07-26-task-ai-render-500-c1-recovery-contracts-implementation-plan.md)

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

任务级实施计划: [AI-RENDER-600 阶段 D AI 唯一在线链切换实施计划](2026-07-27-task-ai-render-600-ai-only-online-cutover-implementation-plan.md)

D6-A 任务级实施计划: [AI-RENDER-600 D6-A 自动化工程验收实施计划](2026-07-28-task-ai-render-600-d6-a-automated-engineering-acceptance-implementation-plan.md)

D6-B 任务级实施计划: [AI-RENDER-600 D6-B 专用内部租户受控演练实施计划](2026-07-28-task-ai-render-600-d6-b-internal-controlled-drill-implementation-plan.md)

D6-C 任务级实施计划: [AI-RENDER-600 D6-C 公开生产质量准入实施计划](2026-07-28-task-ai-render-600-d6-c-production-quality-admission-implementation-plan.md)

D6-C1 任务级实施计划: [AI-RENDER-600 D6-C1 受控准入口径冻结实施计划](2026-07-28-task-ai-render-600-d6-c1-controlled-admission-freeze-implementation-plan.md)

D7-A 任务级实施计划: [AI-RENDER-600 D7-A 工程链路与内部演练归档实施计划](2026-07-28-task-ai-render-600-d7-a-engineering-internal-archive-implementation-plan.md)

清理清单: [AI-RENDER-600 阶段 D 清理清单](2026-07-27-task-ai-render-600-cleanup-checklist.md)

路线调整: [AI-RENDER-600 尽快上线受控演练路线调整实施计划](2026-07-27-task-ai-render-600-fast-track-controlled-drill-plan-adjustment-implementation-plan.md)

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

任务级实施计划: [AI-RENDER-610 受控生产环境上线实施计划](2026-07-28-task-ai-render-610-controlled-production-launch-implementation-plan.md)

L0 任务级实施计划: [AI-RENDER-610 L0 零付费生产上线预检实施计划](2026-07-28-task-ai-render-610-l0-production-preflight-implementation-plan.md)

目标: 按用户决定延期 D6-C C2/C3，先把新 AI 链以 `off` 部署到 production，再通过专用
租户、内部账号、脱敏 fixture、100% 人工复核和明确付费授权完成最小 production 演练。
普通租户继续关闭，真实酷家乐和正式质量准入完成前不得自动用户交付。

- [x] L0：零付费 production 上线预检，结论 `BLOCKED`；本地资产通过，远端候选、
  GitHub Production Environment、服务器/域名/COS/生产配置和真机状态未就绪。
- [ ] L1：同一 Git SHA 部署、migration、Smoke 和 rollback。
- [ ] L2：专用租户、供应商、fixture、成本/deadline、人工复核与新授权冻结。
- [ ] L3-L4：最小真实供应商演练、回退和受控上线结论。
- [ ] L5：真实酷家乐、正式质量准入和公开用户上线。
