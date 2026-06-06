# AI 装修渲染平台

本仓库用于构建微信小程序、Vue 管理端和 FastAPI 后端组成的 AI 装修渲染平台，并已在 MVP 基础上建立供应链能力扩展的规格与 Phase 0 实施基线。当前 MVP 主链路包含微信登录、手机号授权、渲染队列、AI 渲染、对象存储和管理端认证；供应链扩展当前处于文档基线已提交、P0 待实施阶段。

## 文档入口

- [本地开发运行手册](docs/runbooks/local-development.md)
- [MVP 演示脚本](docs/runbooks/mvp-demo-script.md)
- [MVP 验收指导文档](docs/runbooks/mvp-acceptance-guide.md)
- [OpenAPI 与 API Client 说明](docs/api/openapi-notes.md)
- [MVP 主实施计划](docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md)
- [Superpowers 规格文档索引](docs/superpowers/specs/README.md)
- [供应链能力扩展设计文档](docs/superpowers/specs/2026-06-05-supply-chain-extension-design.md)
- [供应链能力扩展 L3 Reference](docs/superpowers/specs/2026-06-05-supply-chain-extension-l3-reference.md)
- [供应链 P0-01 身份基础实施计划](docs/superpowers/plans/2026-06-05-p0-01-identity-foundation.md)
- [供应链 P0-02 认证 Token 与权限实施计划](docs/superpowers/plans/2026-06-05-p0-02-auth-token-permission.md)
- [供应链 P0-03 供应链认证 UI 外壳实施计划](docs/superpowers/plans/2026-06-05-p0-03-supply-auth-ui-shell.md)
- [供应链 P0-04 租户角色管理 UI 实施计划](docs/superpowers/plans/2026-06-05-p0-04-tenant-role-management-ui.md)

## 目录结构

```text
apps/
  api/              FastAPI 后端服务
  admin-web/        Vue 3 管理端
  wechat-miniapp/   微信原生小程序
packages/
  api-client/       OpenAPI 导出与生成的 TypeScript 类型
  shared-contracts/ 前后端共享契约与漂移检查
infra/docker/       本地开发依赖服务
docs/               产品、架构、计划和原型文档
```

## 本地开发

首次安装前端依赖：

```sh
npm install
```

一键启动本地 Docker 依赖、MinIO、数据库迁移、API、worker 和管理端：

```sh
npm run start:local
```

微信小程序开发请用微信开发者工具打开 `apps/wechat-miniapp`。

只检查启动脚本环境，不启动服务：

```sh
npm run start:local -- --check
```

运行后端测试：

```sh
cd apps/api
uv run pytest tests
uv run ruff check app tests
```

常用前端与契约检查：

```sh
npm run typecheck:admin
npm run typecheck:wechat
npm run lint:admin
npm run lint:wechat
npm run check:openapi-drift
```

API 契约变更后导出 OpenAPI 并重新生成 API client：

```sh
cd apps/api && uv run python scripts/export_openapi.py
npm --workspace packages/api-client run generate
npm --workspace packages/api-client run typecheck
```

## 项目进度

当前 MVP 进度以 [MVP 主实施计划](docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md) 为准。

供应链扩展当前以 [供应链能力扩展设计文档](docs/superpowers/specs/2026-06-05-supply-chain-extension-design.md)、[L3 Reference](docs/superpowers/specs/2026-06-05-supply-chain-extension-l3-reference.md) 和 P0-01 至 P0-04 四份计划为执行基线。Phase 0 必须按 P0-01 → P0-02 → P0-03 → P0-04 顺序推进；P0-04 是 Phase 1 启动前置。供应链 IAM 采用干净切换策略，不为旧 `admin_users/admin_sessions` 保留兼容桥接。

常用验证：

```sh
cd apps/api && uv run pytest tests && uv run ruff check app tests
npm --workspace apps/admin-web run typecheck
npm --workspace apps/wechat-miniapp run typecheck
git diff --check
```

## 执行约束

开发任务必须遵循 [AGENTS.md](AGENTS.md)。中大型任务、里程碑任务或用户明确要求规划时，以对应实施计划为准逐项推进；小范围功能、样式、文案或缺陷修复可直接实现并验证。
