# 项目进度报告

- 更新时间: 2026-05-03
- 当前分支: `main`
- 进度基线提交: `0239ab6 Add database models and initial migration`
- 进度口径: 以 `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md` 为准。

## 总体状态

当前项目已完成 `任务 0` 到 `任务 3`，共完成 4 / 16 个计划任务。项目已从产品原型阶段进入后端基础设施与领域核心建设阶段。

已完成内容主要包括:

- 产品原型、页面字段矩阵和 MVP 范围确认。
- Monorepo 基础结构、FastAPI 健康检查、本地 Docker compose、前端 workspace package。
- 后端 API schema、OpenAPI 契约、TypeScript API client 生成流程和共享业务常量。
- SQLAlchemy 核心数据模型、Alembic 配置和初始迁移。

当前尚未跑通业务闭环。任务 2 中的 API 路由目前用于 OpenAPI 契约声明，实际业务行为仍返回 `501 Not Implemented`，将在后续任务中逐步实现。

## 已完成任务

### 任务 0: 产品原型与页面字段确认

状态: 已完成。

产出:

- 小程序主流程原型。
- Web 管理端原型。
- 页面字段矩阵。
- 静态 HTML 产品原型。
- 产品设计文档同步更新。

### 任务 1: 初始化 Monorepo 与开发工具

状态: 已完成。

产出:

- `apps/api` FastAPI package 骨架。
- `GET /healthz` 健康检查接口。
- 后端配置对象 `Settings`。
- 根 `package.json` workspace。
- 管理端和小程序 package 骨架。
- `infra/docker/docker-compose.local.yml`。
- `.env.example` 和 `README.md`。

验证:

```sh
cd apps/api
uv run pytest tests/test_health.py -v
```

结果: 通过，`1 passed`。

### 任务 2: 定义 API Schema 与生成式客户端

状态: 已完成。

产出:

- 渲染任务状态枚举。
- 核心 Pydantic schema。
- 小程序和管理端核心 API 契约路由。
- OpenAPI 导出脚本。
- `packages/api-client` 类型生成包。
- `packages/shared-contracts` 非 DTO 业务常量。
- OpenAPI 契约测试和枚举一致性测试。

验证:

```sh
cd apps/api
uv run pytest tests/test_health.py tests/domains/test_render_status.py tests/api/test_openapi_contract.py -v
uv run python scripts/export_openapi.py

cd ../../packages/api-client
npm run generate
npm run typecheck

cd ../shared-contracts
npm run typecheck
```

结果: 后端测试通过，TypeScript 生成和类型检查通过。

### 任务 3: 实现数据库模型与迁移

状态: 已完成。

产出:

- `User`
- `DailyQuotaLedger`
- `FloorPlanSnapshot`
- `StructureSnapshot`
- `StyleTemplate`
- `RenderJob`
- `RenderScene`
- `RenderAsset`
- `ConsultLead`

同时完成:

- `User.openid` 唯一约束。
- `StyleTemplate.code` 唯一约束。
- `RenderJob.status` 状态约束。
- 核心外键关系。
- Alembic 初始迁移。
- 模型 metadata 测试。

验证:

```sh
cd apps/api
uv run pytest tests/test_health.py tests/domains/test_render_status.py tests/api/test_openapi_contract.py tests/db/test_models.py -v
AI_INTERIOR_DATABASE_URL=sqlite:////private/tmp/wangjia-sh-task3-merged-upgrade.db uv run alembic upgrade head
```

结果: 后端测试通过，`9 passed`；Alembic 临时库迁移验证通过。

## 当前环境问题

- Docker daemon 未运行，暂时无法启动 `infra/docker/docker-compose.local.yml` 中的 PostgreSQL、Redis 和 MinIO。
- 本机 `localhost:5432` 存在 PostgreSQL 服务，但 `ai_interior` 用户凭据与 `.env.example` 不匹配。
- 因上述原因，任务 3 的 Alembic autogenerate 和 upgrade 使用临时 SQLite 数据库完成验证。

## 下一步

下一项任务是 `任务 4: 实现模拟酷家乐适配器与快照流程`。

按 `agent.md` 要求，开始任务 4 前必须先制定任务级开发计划，并继续按以下顺序执行:

1. 定义 `KujialeAdapter` 协议。
2. 实现确定性的 mock 酷家乐适配器。
3. 实现户型搜索与快照服务。
4. 接入户型相关 API 路由。
5. 添加并运行 mock 适配器测试。

任务 4 不应提前实现用户登录、额度扣减、渲染状态机或 worker 流水线。
